"""C9 replay. Chapters are controlled assignments of independently recorded AISHELL-3 lines."""
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.run_short_context import checked
from voice_quality.calibration import check_split, load_preview
from voice_quality.cli import write_json
from voice_quality.drift import index_chapter, timeline
from voice_quality.embedder import CampPlusEmbedder
from voice_quality.evaluator import evaluate_segment
from voice_quality.report_store import AUDIO_DIR, ReportStore

OUT = ROOT / "reports/chapter_drift"
PROJECT = "aishell3-c9-demo"
ROLE = "lead"
NOTE = "受控章节，真实 CAM++ 推理。第 2 章混入已登记角色，第 3、4 章用未登记说话人模拟明显偏移，第 6 章变更声音绑定。没有运行 TTS 或 ASR。"


def make_job(store, model, limits, project, ordinal, probes, target, refs, files):
    chapter = f"chapter-{ordinal}"
    job_id = f"{project}-{chapter}"
    reference = refs[target]
    report = dict(job_id=job_id, base_url="offline://bundle", offline_snapshot=True, state="archived",
                  project_id=project, chapter_id=chapter, script_version=1, results=[], segment_states=[])
    profiles = {ROLE if k == target else k: [checked(v)] for k, v in refs.items()}
    for pos, probe in enumerate(probes):
        sid = Path(probe["path"]).stem
        path = checked(probe)
        key = probe["sha256"]
        cached = files / (key + ".wav")
        if not cached.exists():
            cached.write_bytes(path.read_bytes())
        # Use the corpus transcript identifier for deduplication. Never pretend to have an ASR result.
        candidate = dict(project_id=project, chapter_id=chapter, segment_id=sid, character_id=ROLE,
                         text=probe["text_hash"], script_version=1, voice_id=target,
                         voice_profile_version=1, reference_sha256=reference["sha256"], attempt=0)
        quality = evaluate_segment(audio_path=path, character_id=ROLE, references=profiles, embedder=model,
                                   segment_id=sid, voice_profile_version=1, thresholds=limits)
        quality["audio"]["path"] = probe["path"]
        for role, details in quality["reference_audio"].items():
            details[0]["path"] = refs[target if role == ROLE else role]["path"]
        report["results"].append(dict(position=pos, attempt=0, audio_sha256=key,
                                      candidate=candidate, quality=quality))
        report["segment_states"].append(dict(position=pos, attempt=0, state="archived"))
    store.ingest(report)
    index_chapter(store, job_id, ordinal, model, audio_dir=files)


def benchmark(model, limits, refs, probes):
    # First two probes enroll each speaker. Evaluate the other three in a different chapter.
    output = {}
    with TemporaryDirectory() as folder:
        files = Path(folder)
        store = ReportStore(files / "controls.sqlite3")
        for speaker in refs:
            for n, lines in enumerate((probes[speaker][:2], probes[speaker][2:]), 1):
                make_job(store, model, limits, speaker, n, lines, speaker, refs, files)
            result = timeline(store, speaker, ROLE)["chapters"]
            output[speaker] = dict(status=result[-1]["status"], review_positions=result[-1]["review_positions"])
    return output


def main():
    records = json.loads((ROOT / "data/aishell3_calibration.json").read_text(encoding="utf-8-sig"))["records"]
    check_split(records)
    refs, probes = {}, defaultdict(list)
    for r in records:
        if r["split"] == "test":
            if r["role"] == "reference":
                refs[r["speaker"]] = r
            else:
                probes[r["speaker"]].append(r)
    model = CampPlusEmbedder()
    cfg = json.loads((ROOT / "reports/calibration/thresholds.json").read_text(encoding="utf-8"))
    limits = load_preview(cfg, model.metadata)
    controls = benchmark(model, limits, refs, probes)
    main_role, rival, guest = "SSB0193", "SSB0080", "SSB0631"
    a, b, x = probes[main_role], probes[rival], probes[guest]
    assignments = [a[:2], [a[2], b[0]], x[:2], x[2:4], a[3:], b[1:3]]
    profiles = {s: refs[s] for s in (main_role, rival)}
    store = ReportStore(ROOT / ".quality/drift-demo.sqlite3")
    AUDIO_DIR.mkdir(exist_ok=True, parents=True)
    for n, lines in enumerate(assignments, 1):
        make_job(store, model, limits, PROJECT, n, lines, main_role if n < 6 else rival, profiles, AUDIO_DIR)
    result = timeline(store, PROJECT, ROLE)
    result.update(note=NOTE, controls=controls)
    OUT.mkdir(parents=True, exist_ok=True)
    write_json(OUT / "timeline.json", result)
    print([c["status"] for c in result["chapters"]])
    print("Stable controls:", sum(c["status"] == "stable" for c in controls.values()), "/", len(controls))


if __name__ == "__main__":
    main()
