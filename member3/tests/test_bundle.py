"""In-memory A/B exports, no external recordings or speech weights required."""
from hashlib import sha256
from io import BytesIO
import json
from zipfile import ZipFile

from fastapi.testclient import TestClient
import numpy as np
import pytest
import soundfile as sf

from voice_quality.audio import read_audio
from voice_quality.b_review import review_one
from voice_quality.bundle import review_bundle, summarize
from voice_quality.report_api import create_app, PREFIX
from voice_quality.report_store import ReportStore
from voice_quality.scoring import Thresholds


def wav(seconds):
    out = BytesIO()
    sf.write(out, .18 * np.sin(np.arange(seconds * 24000) * .12), 24000, format="WAV", subtype="PCM_16")
    return out.getvalue()


def zipped(files):
    out = BytesIO()
    with ZipFile(out, "w") as archive:
        for path, data in files.items():
            archive.writestr(path, data if isinstance(data, bytes) else json.dumps(data))
    out.seek(0)
    return out


def fixture():
    scene = dict(since_version=1, script_version=2, project_id="p", chapter_id="c",
                 roles=[dict(character_id="r", name="张三", voice_id="v")],
                 changed_segment_ids=[], invalidated_segment_ids=[])
    a = {"demo/scene.json": scene}
    b = {"scene.json": scene, "manifest.json": [], "reference.wav": wav(3), "clip.wav": wav(2),
         "short.wav": wav(1)}
    ref = sha256(b["reference.wav"]).hexdigest()
    source = dict(character_id="r", segment_id="s", text="才来", delivery={"instruction": "读"})
    for version in (1, 2):
        job = f"job-{version}"
        a[f"demo/job-v{version}.json"] = dict(project_id="p", script_version=version,
                                              require_review=True, segments=[source])
        item = dict(source, voice_id="v", voice_snapshot=[1, ref, sha256(b'"ref"').hexdigest()])
        candidates = []
        for n, audio in enumerate(["short.wav", "clip.wav"] if version == 1 else ["clip.wav"]):
            candidate = dict(character_id="r", segment_id="s", text="才来", voice_id="v", attempt=n,
                             script_version=version, voice_profile_version=1, project_id="p",
                             instruction="读", synthesis_text="才来", speed=1, model="tts",
                             sample_rate=24000, duration_seconds=1 if audio == "short.wav" else 2,
                             reference_sha256=ref, cache_hit=version == 2)
            candidates.append(dict(candidate, review={"action": "retry"}, review_history=[{"action": "retry"}]))
            b["manifest.json"].append(dict(candidate, position=0, role="张三", job_id=job, chapter_id="c",
                                            audio_file=audio, sha256=sha256(b[audio]).hexdigest(),
                                            reference_file="reference.wav", reference_transcript="ref"))
        segment = dict(input=item, position=0, candidates=candidates, attempt=len(candidates)-1)
        b[f"snapshots/job-v{version}.json"] = dict(job_id=job, state="completed", project_id="p",
            script_version=version, chapter_id=None, segments=[segment],
            metrics=dict(cache_hits=int(version == 2), generated_candidates=2 if version == 1 else 0))
    return a, b


class Models:
    metadata = {"test": True}

    def __init__(self):
        self.calls = 0

    def embed(self, path):
        return np.array([1., 0.]), read_audio(path)[1], False

    def transcribe(self, waveform):
        self.calls += 1
        return "才来"


def test_offline_review_and_archive(tmp_path):
    a, b = fixture()
    model = Models()
    scene, scans, audio, refs = review_bundle(zipped(a), zipped(b), model, model, Thresholds(.5, .1))
    assert model.calls == 2 and refs["r"] == b["reference.wav"]
    rows = [r for s in scans for r in s["results"]]
    assert summarize(rows) == dict(records=3, unique_audio=2, cache_hits=1,
        suggestions=dict(accept=2, manual=1, retry=0), unique_suggestions=dict(accept=1, manual=1, retry=0))
    short = rows[0]["quality"]
    assert short["identity"]["self_similarity"] is None
    assert short["content_check"]["diagnostic_only"] and short["content_check"]["cer"] == 0
    assert rows[0]["suggestion"]["action"] == "manual"
    assert len(rows[0]["decision"]["comparison"]["candidates"]) == 1
    assert len(rows[1]["decision"]["comparison"]["candidates"]) == 2
    assert len(rows[2]["decision"]["comparison"]["candidates"]) == 1
    assert "review_history" not in json.dumps(scans)
    assert scans[0]["chapter_id"] == scene["chapter_id"]
    with pytest.raises(ValueError, match="Offline"):
        review_one(None, scans[0], 0, 0, "accept", "ok", submit=True)

    store = ReportStore(tmp_path / "archive.db")
    for scan in scans:
        assert store.ingest(scan)["imported"]
        assert not store.ingest(scan)["imported"]
    with pytest.raises(ValueError, match="Offline"):
        store.ingest({"job_id": "job-1", "payload": {"action": "retry"}})
    for digest, data in audio.items():
        (tmp_path / (digest + ".wav")).write_bytes(data)
    client = TestClient(create_app(store.path, audio_dir=tmp_path))
    base = PREFIX + "/job-1/segments/0"
    result = client.get(base + "/compare").raise_for_status().json()
    assert result["before"]["diagnostic_only"] and result["reviews"] == []
    assert result["delta"]["self_similarity"] is None
    assert client.get(result["after"]["audio_url"]).content == b["clip.wav"]
    assert all(j["mode"] == "offline" and not j["retry_count"] for j in store.jobs())


@pytest.mark.parametrize("problem", ["audio", "reference", "transcript", "script", "role", "missing",
                                     "duplicate", "version", "cache", "binding"])
def test_reject_tampering_before_inference(problem):
    a, b = fixture()
    records = b["manifest.json"]
    if problem in ("audio", "reference"):
        b[records[0][problem + "_file"]] += b"error"
    elif problem == "transcript":
        records[0]["reference_transcript"] = "wrong"
    elif problem == "script":
        a["demo/job-v1.json"]["segments"][0]["text"] = "wrong"
    elif problem == "role":
        records[0]["role"] = "李四"
    elif problem == "missing":
        records.pop()
    elif problem == "duplicate":
        records.append(records[0])
    elif problem == "version":
        b["snapshots/job-v1.json"]["script_version"] = 2
    elif problem == "cache":
        records[2]["speed"] = 1.1
        b["snapshots/job-v2.json"]["segments"][0]["candidates"][0]["speed"] = 1.1
    else:
        b["snapshots/job-v1.json"]["segments"][0]["input"]["voice_id"] = "wrong"
    with pytest.raises(ValueError):
        review_bundle(zipped(a), zipped(b), None, None, None)
