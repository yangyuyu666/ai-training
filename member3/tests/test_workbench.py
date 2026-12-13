"""C10 interface contracts. The HTML exporter and server use the same view models."""
from base64 import b64decode
from hashlib import sha256
import json
from pathlib import Path
import re

from fastapi.testclient import TestClient
import pytest

from voice_quality.report_api import create_app
from voice_quality.report_store import ReportStore
from voice_quality.workbench import catalog, detail, page, snapshot

API = "/api/quality/workbench"
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def sample(tmp_path):
    db = ReportStore(tmp_path / "reports.db")
    data = json.loads((ROOT / "reports/auto_review.json").read_text(encoding="utf-8"))
    db.ingest(data)
    return db, data["job_id"]


def test_read_only_page_and_history(sample):
    db, job = sample
    with TestClient(create_app(db.path)) as client:
        for url in ("/", "/workbench"):
            html = client.get(url).raise_for_status()
            assert "text/html" in html.headers["content-type"]
            assert "韵诵千言" in html.text and "/*DATA*/" not in html.text
        jobs = client.get(API).json()["jobs"]
        assert jobs == catalog(db)
        assert jobs[0]["segment_count"] == 4 and jobs[0]["candidate_count"] == 7
        assert jobs[0]["attention_count"] == 2 and jobs[0]["retry_count"] == 3
        url = API + "/jobs/" + job
        report = client.get(url).raise_for_status().json()
        assert report == detail(db, job)
        assert client.post(url, json={}).status_code == 405
        assert client.get(API + "/jobs/no-such-job").status_code == 404
    first, repeated, conflict, clean = report["segments"]
    assert first["attempt"] == 1 and len(first["takes"]) == 2
    assert first["takes"][0]["content"]["differences"]
    assert repeated["state"] == "manual" and len(repeated["reviews"]) == 3
    assert repeated["reviews"][0]["action"] == "retry"
    assert conflict["takes"][0]["issue"] == "role_confusion"
    assert len(clean["takes"][0]["identity"]["reference_scores"]) == 4


def test_offline_does_not_emit_internal_fields_or_external_links(sample, tmp_path):
    db, job = sample
    data = snapshot(db, audio_dir=tmp_path)
    assert not data["audio"]
    serialized = json.dumps(data)
    for key in ("base_url", "http://testserver", "model_sha256", "reference_audio",
                "voice_snapshot", "audio_path", "vector", "reference_transcript"):
        assert key not in serialized
    assert all("url" not in t for s in data["data"][job]["segments"] for t in s["takes"])


def test_snapshot_checks_hashes_deduplicates_and_escapes_text(tmp_path):
    db = ReportStore(tmp_path / "checks.db")
    digest = sha256(b"test").hexdigest()
    value = '</script><script>alert(42)</script><b>&'
    rows = [dict(position=p, attempt=0, audio_sha256=digest,
                 candidate=dict(character_id="role", segment_id=str(p), attempt=0, text=value,
                                project_id="p", chapter_id="c", script_version=1),
                 quality=dict(character_id="role", segment_id=str(p))) for p in range(2)]
    db.ingest(dict(job_id="archive", base_url="offline://bundle", offline_snapshot=True, results=rows))
    path = tmp_path / (digest + ".wav")
    path.write_bytes(b"test")
    result = snapshot(db, audio_dir=tmp_path)
    assert list(result["audio"]) == [digest] and b64decode(result["audio"][digest]) == b"test"
    assert result["jobs"][0]["project_id"] == "p"
    html = page(result)
    assert value not in html
    encoded = re.search(r'<script id="snapshot" type="application/json">(.*?)</script>', html, re.S)[1]
    assert json.loads(encoded) == result
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="hash mismatch"):
        snapshot(db, audio_dir=tmp_path)


def test_new_archive_offers_empty_catalog(tmp_path):
    with TestClient(create_app(tmp_path / "new.db")) as client:
        assert client.get(API).json() == {"jobs": []}
        assert client.get("/workbench").status_code == 200


def test_history_selection_does_not_default_to_latest(sample):
    store, job = sample
    store.ingest({"job_id": job, "position": 1, "attempt": 2, "status": "submitted",
                  "source": "operator", "payload": {"action": "accept", "selected_attempt": 0}})
    record = detail(store, job)["segments"][1]
    assert record["attempt"] == 0 and record["takes"][-1]["attempt"] == 2
    assert record["reviews"][-1]["selected_attempt"] == 0
