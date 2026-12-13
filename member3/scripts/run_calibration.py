"""Run CAM++ calibration, independent validation and a separate B replay check."""
import argparse
import csv
from dataclasses import asdict
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from voice_quality.audio import read_audio
from voice_quality.calibration import check_split, claims, curve, fit, summarize, trials, verdict
from voice_quality.cli import write_json
from voice_quality.embedder import CampPlusEmbedder, file_sha256


def replay(path, model):
    snapshot = json.loads(path.read_text(encoding="utf8"))
    rows = []
    for entry in snapshot["results"]:
        report = entry["quality"]
        for field in ("model_sha256", "preprocessing", "frontend", "architecture_sha256", "layers_sha256"):
            if report["model"][field] != model.metadata[field]:
                raise ValueError("B replay used different model settings: " + field)
        rows.extend(claims("b_replay", entry["audio_sha256"], report["character_id"],
                           report["identity"]["reference_scores"]))
    return rows


def save_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        output = csv.DictWriter(f, fieldnames=list(rows[0]))
        output.writeheader()
        output.writerows(rows)


def noisy_versions(records, vectors, model, root, snr_db):
    """Perturb probes only. Use the same seeded noise realization at every SNR."""
    variant = dict(vectors)
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "probe.wav"
        for r in records:
            if r["split"] != "test" or r["role"] == "reference" or r["path"] not in vectors:
                continue
            clean, _ = read_audio(root / r["path"])
            rng = np.random.default_rng(int(r["sha256"][:16], 16))
            noise = rng.standard_normal(len(clean))
            noisy = clean + noise * (np.linalg.norm(clean) / np.linalg.norm(noise)) * 10 ** (-snr_db / 20)
            noisy /= max(1., np.max(np.abs(noisy)) / .98)
            sf.write(path, noisy, 16000, subtype="FLOAT")
            variant[r["path"]] = model.embed(path)[0]
    rows = trials(records, variant, "test")
    for r in rows:
        r["split"] = f"noise_{snr_db}dB"
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=ROOT / "data/aishell3_calibration.json")
    parser.add_argument("--audio-root", type=Path, default=ROOT / "data/raw/aishell3")
    parser.add_argument("--output", type=Path, default=ROOT / "reports/calibration")
    parser.add_argument("--skip-replay", action="store_true")
    parser.add_argument("--stress", action="store_true", help="Also test held-out probes with added white noise")
    parser.add_argument("--threads", type=int, default=2)
    args = parser.parse_args()
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    records = json.loads(args.manifest.read_text(encoding="utf-8-sig"))["records"]
    check_split(records)
    model = CampPlusEmbedder(threads=args.threads)
    vectors, diagnostics = {}, []
    for i, row in enumerate(records, 1):
        path = (args.audio_root / row["path"]).resolve()
        if not path.is_relative_to(args.audio_root.resolve()) or file_sha256(path) != row["sha256"]:
            raise ValueError("Unknown or changed audio: " + row["path"])
        _, info = read_audio(path)
        ready = info.has_enough_audio and "possible_clipping" not in info.warnings
        if ready and row["split"] != "short":
            vectors[row["path"]] = model.embed(path)[0]
        diagnostics.append({"path": row["path"], "split": row["split"], "role": row["role"],
                            "speaker": row["speaker"], "duration": info.duration_seconds,
                            "active": info.energy_active_seconds, "audio_gate_pass": ready,
                            "warnings": "|".join(info.warnings)})
        if i % 40 == 0:
            print(f"Inspected {i}/{len(records)} recordings", flush=True)
    save_csv(out / "audio_checks.csv", diagnostics)
    calibration = trials(records, vectors, "calibration")
    thresholds = fit(calibration)
    config = {"status": "experimental_only", "auto_submit": False,
              "thresholds": asdict(thresholds), "rule": "separate_min_balanced_error_v1",
              "model": model.metadata, "manifest_sha256": file_sha256(args.manifest)}
    write_json(out / "thresholds.json", config)
    groups = {"calibration": calibration, "test": trials(records, vectors, "test")}
    if not args.skip_replay:
        groups["b_replay"] = replay(ROOT / "reports/b_replay_scan.json", model)
    if args.stress:
        for snr in (20, 10, 5, 0):
            print(f"Testing {snr} dB", flush=True)
            groups[f"noise_{snr}dB"] = noisy_versions(records, vectors, model, args.audio_root, snr)
    short = [r for r in diagnostics if r["split"] == "short"]
    summary = {"thresholds": asdict(thresholds), "audio_count": len(records),
               "short": {"total": len(short), "referred": sum(not r["audio_gate_pass"] for r in short)},
               "excluded_main": sum(not r["audio_gate_pass"] and r["split"] != "short" for r in diagnostics),
               "speakers": {s: len({r["speaker"] for r in records if r["split"] == s})
                            for s in ("calibration", "test")},
               "sets": {name: summarize(rows, thresholds) for name, rows in groups.items()}}
    write_json(out / "metrics.json", summary)
    roc_rows, results = [], []
    for name, rows in groups.items():
        for r in rows:
            passed = verdict(r, thresholds)
            results.append({**r, "passed": passed, "error": "" if passed == (r["kind"] == "same")
                            else ("false_accept" if passed else "false_reject")})
        for subset, pairs in [("all", rows), ("hard", [r for r in rows if r["kind"] == "same" or r["hard_negative"]])]:
            data = curve(pairs)
            roc_rows.extend({"split": name, "subset": subset, "threshold": t, "fpr": x, "tpr": y}
                            for t, x, y in zip(data["thresholds"], data["fpr"], data["tpr"]))
    save_csv(out / "trials.csv", results)
    save_csv(out / "roc.csv", roc_rows)
    write_json(out / "errors.json", {"records": [r for r in results if r["error"]]})
    print(config["thresholds"])
    for name, values in summary["sets"].items():
        print(name, values["combined"], values["roc_auc"])


if __name__ == "__main__":
    main()
