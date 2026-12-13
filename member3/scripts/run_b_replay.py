"""Exercise B's real Windows API and queue with prerecorded audio instead of GPU inference."""

import argparse
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

from fastapi.testclient import TestClient
import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from voice_quality.b_review import review_one, scan_job
from voice_quality.automation import run_reviews
from voice_quality.scoring import Thresholds
from voice_quality.cli import write_json
from voice_quality.embedder import CampPlusEmbedder, file_sha256
from voice_quality.sensevoice import SenseVoice
from voice_quality.report_store import AUDIO_DIR, ReportStore


def replay_patch(service, playback):
    """Keep WAV fixtures in process, including on B versions using Windows spawn."""
    if not hasattr(service, "InferenceProcess"):
        return patch.object(service, "SegmentSynthesizer", playback)

    class LocalPlayback(playback):
        pid = None
        idle_seconds = 0

        def __init__(self, profiles, model_dir, factory):
            super().__init__(profiles, model_dir)

        def reap(self):
            pass

        def close(self):
            pass

    return patch.object(service, "InferenceProcess", LocalPlayback)


def wait_for_review(client, job_id):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        job = client.get(f"/jobs/{job_id}").raise_for_status().json()
        if job["state"] == "awaiting_review":
            return job
        if job["state"] == "failed":
            raise RuntimeError(job["error"])
        time.sleep(0.1)
    raise TimeoutError("Local replay worker did not finish")


def auto_experiment(client, job_id, model, recognizer, db=None):
    # Experimental thresholds are confined to this in-process replay.
    settings = Thresholds(.40, .10)
    preview = run_reviews(client, job_id, model, recognizer, settings)
    assert preview["status"] == "preview" and not preview["receipts"]
    assert [s["attempt"] for s in preview["segments"]] == [0, 0, 0, 0]
    result = run_reviews(client, job_id, model, recognizer, settings, submit=True,
                         poll_seconds=.10, timeout_seconds=120)
    result["experiment"] = {
        "mode": "isolated_replay", "self_min": settings.self_min, "margin_min": settings.margin_min,
        "note": "只用 B 导出样音模拟重试前后。真实 CAM++、SenseVoice、B 队列和审核接口。未运行 CosyVoice，阈值仅用于演练。",
        "scenarios": ["截短后恢复完整", "整句重复持续存在", "故意换成角色四的录音", "原始正常样音"],
    }
    final = client.get(f"/jobs/{job_id}").raise_for_status().json()
    assert result["status"] == "manual_review", result["status"]
    assert result["retry_count"] == 3, result["receipts"]
    assert [s["state"] for s in final["segments"]] == ["accepted", "manual", "manual", "accepted"]
    assert [len(s["candidates"]) for s in final["segments"]] == [2, 3, 1, 1]
    assert all(s["input"]["text"] == c["text"] == c["synthesis_text"]
               for s in final["segments"] for c in s["candidates"])
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    for segment in final["segments"]:
        for candidate in segment["candidates"]:
            audio = client.get(candidate["url"]).raise_for_status().content
            (AUDIO_DIR / (hashlib.sha256(audio).hexdigest() + ".wav")).write_bytes(audio)
    write_json(ROOT / "reports/auto_review.json", result)
    if db:
        ReportStore(db).ingest(result)
    for i in range(4):
        rows = [r for scan in result["rounds"] for r in scan["results"] if r["position"] == i]
        print(i, [(r["attempt"], r["decision"]["issue"], r["suggestion"]["action"],
                   r["quality"]["content_check"]["cer"]) for r in rows])
    print("Isolated automatic review verified. Candidates: 2, 3, 1, 1.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--member2", type=Path, default=ROOT.parent / "member2")
    parser.add_argument("--auto", action="store_true", help="Exercise bounded C decisions using injected errors")
    parser.add_argument("--db", type=Path, help="Store automatic replay in a separate demo archive.")
    args = parser.parse_args()
    source = args.member2.resolve()
    if not (source / "voice_backend/service.py").exists():
        parser.error("Provide --member2 pointing to B's source and demo directory")
    sys.path.insert(0, str(source))
    from voice_backend import service

    demo = source / "demo"
    baseline = json.loads((demo / "baseline-results.json").read_text(encoding="utf-8-sig"))
    mp3 = demo / "four-voice-baseline.mp3"
    waveform, rate = sf.read(mp3, dtype="float32")
    assert rate == 24000 and waveform.ndim == 1
    clips, segments, cursor = {}, [], 0
    for segment in baseline["segments"]:
        item = segment["input"]
        length = round(segment["candidates"][0]["duration_seconds"] * rate)
        clips[item["segment_id"]] = waveform[cursor:cursor + length]
        cursor += length + rate // 4  # B's export inserts 250 ms between clips.
        segments.append({key: item[key] for key in ("segment_id", "character_id", "text")})
    assert len(segments) == 4 and cursor - rate // 4 == len(waveform)
    positions = {s["segment_id"]: i for i, s in enumerate(segments)}
    calls = [0] * len(segments)

    class ReplaySynthesizer:
        def __init__(self, profiles, model_dir):
            self.profiles = profiles

        def synthesize_segment(self, segment, output_dir, *, speed):
            profile = self.profiles[segment["character_id"]]
            samples = clips[segment["segment_id"]]
            if args.auto:
                pos = positions[segment["segment_id"]]
                n = calls[pos]
                calls[pos] += 1
                if pos == 0 and n == 0:
                    samples = samples[:round(len(samples) * .68)]
                elif pos == 1:
                    gap = np.zeros(round(rate * (.25 + .10 * n)), dtype="float32")
                    samples = np.concatenate([samples, gap, samples])
                elif pos == 2:
                    samples = clips[segments[3]["segment_id"]]
            output_dir.mkdir(parents=True)
            path = output_dir / (segment["segment_id"] + ".wav")
            sf.write(path, samples, rate, subtype="PCM_16")
            return {**segment, "instruction": (segment.get("delivery") or {}).get("instruction"),
                    "voice_profile_version": profile.version,
                    "reference_sha256": profile.reference_sha256, "audio_path": str(path),
                    "duration_seconds": len(samples) / rate, "elapsed_seconds": 0,
                    "peak_cuda_mib": None, "requested_speed": speed}

    model = CampPlusEmbedder()
    recognizer = SenseVoice()
    with (
        TemporaryDirectory() as tmp,
        patch.object(service, "DATA", Path(tmp) / "jobs"),
        patch.object(service, "MODEL", Path(tmp) / "no-model"),
        patch.object(service, "PROFILES", source / "voice_backend/profiles.example.json"),
        replay_patch(service, ReplaySynthesizer),
        TestClient(service.app) as client,
    ):
        for segment in baseline["segments"]:
            item = segment["input"]
            profile = service.app.state.profiles[item["voice_id"]]
            assert profile.reference_sha256 == item["voice_snapshot"][1]
            client.put("/projects/replay/bindings/" + item["character_id"],
                       json={"voice_id": item["voice_id"]}).raise_for_status()
        job_id = client.post("/jobs", json={"project_id": "replay", "script_version": 1,
                                            "require_review": True, "segments": segments}
                             ).raise_for_status().json()["job_id"]
        wait_for_review(client, job_id)
        if args.auto:
            return auto_experiment(client, job_id, model, recognizer, args.db)
        scan = scan_job(client, job_id, model, recognizer=recognizer)
        scan["data_source"] = "B MP3 分段回放，隔离测试任务，非原始候选 WAV"
        assert len(scan["results"]) == 4 and all("quality" in r for r in scan["results"]), scan
        checks = [r["quality"]["content_check"] for r in scan["results"]]
        assert all(c["cer"] is not None for c in checks), checks
        assert all(r["suggestion"]["action"] == "manual" for r in scan["results"])
        write_json(ROOT / "reports/b_replay_scan.json", scan)
        receipts = []

        def send(report, pos, attempt, action, reason, **kw):
            receipt = review_one(client, report, pos, attempt, action, "接口演练：" + reason,
                                 submit=True, **kw)
            assert receipt["status"] == "submitted"
            receipts.append(receipt)

        send(scan, 0, 0, "accept", "模拟人工通过")
        send(scan, 1, 0, "retry", "模拟试听发现语速过快", speed=0.9)
        send(scan, 2, 0, "manual", "待人工复核")
        send(scan, 3, 0, "accept", "模拟人工通过")
        job = wait_for_review(client, job_id)
        assert [s["state"] for s in job["segments"]] == ["accepted", "review", "manual", "accepted"]
        assert [len(s["candidates"]) for s in job["segments"]] == [1, 2, 1, 1]
        candidates = job["segments"][1]["candidates"]
        assert [c["requested_speed"] for c in candidates] == [1.0, 0.9]
        hashes = [hashlib.sha256(client.get(c["url"]).raise_for_status().content).hexdigest()
                  for c in candidates]
        assert hashes[0] == hashes[1] == scan["results"][1]["audio_sha256"]
        second = scan_job(client, job_id, model, recognizer=recognizer)
        assert [(r["position"], r["attempt"]) for r in second["results"]] == [(1, 1)]
        send(second, 1, 1, "accept", "模拟新候选通过")
        send(scan, 2, 0, "accept", "模拟人工复核后通过")
        final = client.get(f"/jobs/{job_id}").raise_for_status().json()
        assert final["state"] == "completed"
        summary = {
            "source": "member2/demo/four-voice-baseline.mp3",
            "mp3_sha256": file_sha256(mp3),
            "service_sha256": file_sha256(Path(service.__file__)),
            "note": "B 实际 FastAPI 和队列，CAM++ 和 SenseVoice 实测。合成器回放已有 MP3，动作均为测试输入，未执行新合成或自动放行。",
            "total_reference_characters": sum(c["reference_length"] for c in checks),
            "total_edits": sum(c["edit_distance"] for c in checks),
            "corpus_cer": sum(c["edit_distance"] for c in checks) / sum(c["reference_length"] for c in checks),
            "segments": [{"character_id": row["candidate"]["character_id"],
                          "voice_id": row["candidate"]["voice_id"],
                          "identity": row["quality"]["identity"],
                          "content_check": row["quality"]["content_check"],
                          "suggestion": row["suggestion"]} for row in scan["results"]],
            "receipts": receipts, "retry_audio_sha256": hashes,
            "candidate_counts": [len(s["candidates"]) for s in final["segments"]],
            "final_state": final["state"],
        }
        write_json(ROOT / "reports/b_replay_summary.json", summary)
        for row in summary["segments"]:
            identity = row["identity"]
            print(row["character_id"], identity["self_similarity"], identity["margin"],
                  "CER:", row["content_check"]["cer"])
        print("Isolated replay:", final["state"], summary["candidate_counts"])


if __name__ == "__main__":
    main()
