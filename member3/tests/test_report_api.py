"""Read-only report endpoints, transactions, historical selections and replay audio."""
import json
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from voice_quality.report_store import ReportStore
from voice_quality.report_api import PREFIX, create_app

REPORTS = Path(__file__).resolve().parents[1] / "reports"


@pytest.fixture
def archive(tmp_path):
    audit = json.loads((REPORTS / "auto_review.json").read_text(encoding="utf-8"))
    db_path = tmp_path / "quality.db"
    store = ReportStore(db_path)
    assert store.ingest(audit)["imported"]
    return store, audit


def test_api_and_reopen_idempotent(archive):
    store, audit = archive
    assert not ReportStore(store.path).ingest(audit)["imported"]
    with TestClient(create_app(store.path)) as client:
        assert client.get("/health").json() == {"status": "ok", "jobs": 1}
        r = client.get(PREFIX).json()["items"][0]
        assert r["segment_count"] == 4 and r["attempt_count"] == 7 and r["retry_count"] == 3
        assert r["accepted_count"] == r["manual_count"] == 2
        path = PREFIX + "/" + audit["job_id"]
        assert client.get(path).json() == r
        pending = client.get(path + "/segments?state=manual&limit=1&offset=1").json()
        assert pending["total"] == 2 and pending["items"][0]["issue"] == "role_confusion"
        items = client.get(path + "/segments?character_id=char_001&issue=pass").json()
        assert items["total"] == 1 and items["items"][0]["attempt"] == 1
        detail = client.get(path + "/segments/1").json()
        assert [a["attempt"] for a in detail["attempts"]] == [0, 1, 2]
        assert [r["payload"]["action"] for r in detail["reviews"]] == ["retry", "retry", "manual"]
        comparison = client.get(path + "/segments/0/compare").json()
        assert comparison["before"]["cer"] == pytest.approx(4/14)
        assert comparison["after"]["cer"] == 0
        assert comparison["delta"]["cer"] == pytest.approx(-4/14)
        assert comparison["reviews"][0]["payload"]["action"] == "retry"
        assert client.get(path + "/segments/1/compare?before=1&after=2").json()["delta"]["cer"] == 0
        assert client.get(path + "/segments/0/compare?before=1&after=0").status_code == 422
        assert client.get(path + "/segments/0/compare?after=2").status_code == 404
        assert client.get(path + "/segments/9").status_code == 404
        assert client.get(path + "/segments?limit=-1").status_code == 422
        assert client.get(PREFIX + "/missing/segments").status_code == 404
        assert client.post(path + "/segments/0").status_code == 405


def test_scan_suggestion_is_not_a_receipt_and_stale_import_is_safe(archive):
    store, audit = archive
    scan = audit["rounds"][0]
    store.ingest(scan)
    assert store.history(audit["job_id"], 0)["segment"]["attempt"] == 1
    other = ReportStore(store.path.parent / "fresh.db")
    other.ingest(scan)
    assert other.jobs()[0]["retry_count"] == 0
    assert other.jobs()[0]["accepted_count"] == 0
    retry = audit["receipts"][0]
    other.ingest({**retry, "status": "preview"})
    assert other.history(audit["job_id"], 0)["reviews"] == []
    other.ingest({**retry, "status": "conflict"})
    assert other.jobs()[0]["retry_count"] == 0
    other.ingest(retry)
    assert other.jobs()[0]["retry_count"] == 1
    other.ingest(audit)
    assert other.jobs()[0]["retry_count"] == 3
    assert other.history(audit["job_id"], 0)["segment"]["state"] == "accepted"


def test_history_selection_is_not_latest_attempt(archive):
    store, audit = archive
    job = audit["job_id"]
    receipt = {"job_id": job, "position": 1, "attempt": 2, "status": "submitted",
               "source": "operator", "payload": {"action": "accept", "selected_attempt": 0}}
    store.ingest(receipt)
    selected = store.history(job, 1)
    assert selected["segment"]["attempt"] == 0 and selected["segment"]["state"] == "accepted"
    assert len(selected["attempts"]) == 3 and len(selected["reviews"]) == 4
    assert store.jobs()[0]["accepted_count"] == 3


@pytest.mark.parametrize("change", ["job", "position", "attempt", "metadata", "audio", "receipt"])
def test_rollback_rejects_mixed_snapshots(archive, change):
    store, audit = archive
    bad = deepcopy(audit)
    row = bad["rounds"][-1]["results"][-1]
    if change == "job":
        bad["rounds"][-1]["job_id"] = "other"
    elif change == "position":
        row["position"] = -1
    elif change == "attempt":
        row["attempt"] = 3
    elif change == "metadata":
        row["candidate"]["script_version"] = "wrong"
    elif change == "audio":
        row["audio_sha256"] = "a" * 64
    else:
        bad["receipts"][-1]["job_id"] = "other"
    before = store.jobs()
    with pytest.raises(ValueError):
        store.ingest(bad)
    assert store.jobs() == before


def test_null_metrics_and_missing_audio(archive, tmp_path):
    store, audit = archive
    scan = deepcopy(audit["rounds"][0])
    sample = scan["results"][0]
    sample["quality"]["content_check"] = {"status": "not_run", "cer": None}
    sample["quality"]["generated_at"] = "2099-01-01T12:00:00+00:00"
    data = b"test audio"
    sample["audio_sha256"] = digest = sha256(data).hexdigest()
    fresh = ReportStore(tmp_path / "audio.db")
    fresh.ingest(scan)
    path = PREFIX + "/" + scan["job_id"] + "/segments/0"
    with TestClient(create_app(fresh.path, audio_dir=tmp_path)) as client:
        assert client.get(path).json()["attempts"][0]["audio_url"] is None
        audio = tmp_path / (digest + ".wav")
        audio.write_bytes(data)
        url = client.get(path).json()["attempts"][0]["audio_url"]
        assert client.get(url).content == data
        audio.write_bytes(b"changed")
        assert client.get(url).status_code == 409
        assert client.get(path).json()["segment"]["cer"] is None


def test_live_link_and_explicit_cors(tmp_path):
    scan = json.loads((REPORTS / "b_replay_scan.json").read_text(encoding="utf-8"))
    scan["base_url"] = "http://localhost:8001"
    store = ReportStore(tmp_path / "reports.db")
    store.ingest(scan)
    path = PREFIX + "/" + scan["job_id"] + "/segments/0"
    origin = "http://localhost:5173"
    with TestClient(create_app(store.path, origins=[origin])) as client:
        response = client.get(path, headers={"Origin": origin})
        assert response.headers["access-control-allow-origin"] == origin
        assert "access-control-allow-origin" not in client.get(path, headers={"Origin": "http://other"}).headers
        assert response.json()["attempts"][0]["audio_url"] == (
            scan["base_url"] + "/jobs/" + scan["job_id"] + "/segments/0/candidates/0")
        assert client.get(path + "/candidates/0/audio").status_code == 404
