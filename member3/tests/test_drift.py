"""Cross-chapter evidence selection, versioning and read-only diagnostics."""
from hashlib import sha256
import json
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from voice_quality.drift import index_chapter, timeline
from voice_quality.report_api import create_app
from voice_quality.report_store import ReportStore


class Model:
    metadata = dict(model_sha256="m", architecture_sha256="a", layers_sha256="l", frontend="f",
                    frontend_version="1", preprocessing="p", embedding_size=2)

    def embed(self, path):
        shifted = path.read_bytes().startswith(b"off")
        return np.array([0, 1] if shifted else [1, 0]), SimpleNamespace(has_enough_audio=True, warnings=[]), False


@pytest.fixture
def archive(tmp_path):
    store = ReportStore(tmp_path / "drift.db")

    def add(n, kinds=("ok", "ok"), *, version=1, voice="v", chapter=None, name=None,
            project="book", actual=None, copy=None, index=True, model=None, limits=.56):
        model = model or Model()
        chapter = chapter or f"chapter-{n}"
        job = name or f"{project}-{chapter}-v{version}"
        report = dict(job_id=job, base_url="offline://bundle", offline_snapshot=True, state="archived",
                      results=[], segment_states=[])
        for pos, kind in enumerate(kinds):
            sid = f"{copy or chapter}-{pos}"
            content = (kind + sid).encode()
            digest = sha256(content).hexdigest()
            (tmp_path / (digest + ".wav")).write_bytes(content)
            candidate = dict(character_id="lead", segment_id=sid, voice_id=voice, text=sid, reference_sha256=voice,
                             voice_profile_version=1, project_id=project, chapter_id=chapter,
                             script_version=version, attempt=0)
            identity = dict(status="identity_pass" if kind == "ok" else "identity_flagged",
                            self_similarity=.8 if kind == "ok" else .35,
                            margin=-.4 if kind == "wrong" else .3,
                            thresholds=dict(self_min=limits, margin_min=.1))
            q = dict(character_id="lead", segment_id=sid, model=model.metadata, identity=identity,
                     audio=dict(has_enough_audio=kind != "short", warnings=["possible_clipping"] if kind == "clip" else []))
            report["results"].append(dict(position=pos, attempt=0, audio_sha256=digest, candidate=candidate, quality=q))
            report["segment_states"].append(dict(position=pos, attempt=0, state="archived"))
        store.ingest(report)
        if index:
            index_chapter(store, job, actual or n, model, audio_dir=tmp_path)
        return report

    return store, add


def chapters(store):
    return timeline(store, "book", "lead")["chapters"]


def test_order_versions_recalculation_and_persistence(archive, tmp_path):
    db, add = archive
    add(3, ["off", "off"])
    add(2, ["off", "off"])
    first = add(1)
    assert not index_chapter(db, first["job_id"], 1, Model(), audio_dir=tmp_path)["changed"]
    assert [x["status"] for x in chapters(ReportStore(db.path))] == ["baseline", "watch", "persistent_drift"]
    add(4)
    assert chapters(db)[-1]["status"] == "recovered"
    add(2, version=2)
    assert [x["status"] for x in chapters(db)] == ["baseline", "stable", "watch", "recovered"]
    assert chapters(db)[1]["script_version"] == 2
    add(1, project="another")
    assert len(chapters(db)) == 4


def test_single_bad_clip_role_conflict_and_low_quality(archive):
    db, add = archive
    add(1)
    add(2, ["off", "ok", "ok"])
    add(3, ["wrong", "short", "clip"])
    add(4, ["ok", "short"])
    output = chapters(db)
    assert output[1]["status"] == "isolated_anomaly" and output[1]["review_positions"] == [0]
    assert output[2]["status"] == "role_conflict" and output[2]["conflicts"] == [0]
    assert output[2]["usable"] == 0 and output[2]["median_reference"] is None
    assert output[3]["status"] == "insufficient"


def test_skipped_chapters_and_cached_material_do_not_extend_streak(archive):
    db, add = archive
    add(1)
    add(2, ["off", "off"])
    add(4, ["off", "off"])
    add(5, ["off", "off"], copy="chapter-4")
    add(6, ["off", "off"])
    assert [r["status"] for r in chapters(db)] == ["baseline", "watch", "watch", "insufficient", "watch"]
    assert all(r["status"] == "duplicate" for r in chapters(db)[3]["lines"])


def test_new_binding_and_new_scoring_start_over(archive):
    db, add = archive
    add(1)
    add(2, ["off", "off"])
    add(3, voice="new")
    add(4, voice="new", limits=.61)
    model = Model()
    model.metadata = {**model.metadata, "model_sha256": "changed"}
    add(5, voice="new", limits=.61, model=model)
    output = chapters(db)
    assert [r["reset_reason"] for r in output[2:]] == ["voice_changed", "scoring_changed", "scoring_changed"]
    assert all(r["baseline_chapter_id"] == r["chapter_id"] for r in output[2:])


def test_conflicting_indexes_or_ids_are_rejected(archive, tmp_path):
    db, add = archive
    job = add(1)["job_id"]
    for kwargs in (dict(project_id="other"), dict(chapter_id="other")):
        with pytest.raises(ValueError, match="belong"):
            index_chapter(db, job, 1, Model(), audio_dir=tmp_path, **kwargs)
    with pytest.raises(ValueError, match="order"):
        add(2, actual=1)
    with pytest.raises(ValueError, match="different job"):
        add(1, name="second-job")
    with pytest.raises(ValueError, match="integer"):
        index_chapter(db, job, 0, Model(), audio_dir=tmp_path)
    with pytest.raises(ValueError, match="original live"):
        index_chapter(db, job, 1, Model(), client=SimpleNamespace(base_url="http://unrelated"))
    assert len(chapters(db)) == 1


def test_audio_corruption_never_creates_partial_profiles(archive, tmp_path):
    db, add = archive
    report = add(2, index=False)
    path = tmp_path / (report["results"][1]["audio_sha256"] + ".wav")
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="hash mismatch"):
        index_chapter(db, report["job_id"], 2, Model(), audio_dir=tmp_path)
    assert not chapters(db)


def test_only_current_attempt_can_be_enrolled(archive, tmp_path):
    db, add = archive
    first = add(1, index=False)
    older = first["results"][0]
    selected = dict(older, attempt=1, candidate=dict(older["candidate"], attempt=1),
                    audio_sha256=sha256(b"new").hexdigest())
    (tmp_path / (selected["audio_sha256"] + ".wav")).write_bytes(b"new")
    db.ingest(dict(first, results=[selected], segment_states=[dict(position=0, attempt=1, state="archived")]))
    index_chapter(db, first["job_id"], 1, Model(), audio_dir=tmp_path)
    assert [line["attempt"] for line in chapters(db)[0]["lines"]] == [1, 0]


def test_api_hides_vectors_and_returns_only_current_roles(archive):
    db, add = archive
    add(1)
    add(2, ["off", "off"])
    with TestClient(create_app(db.path)) as client:
        url = "/api/quality/projects/book/characters/lead/drift"
        response = client.get(url).raise_for_status().json()
        assert response["diagnostic_only"] and response["chapters"][1]["status"] == "watch"
        for key in ("vector", "text_hash", "audio_sha256"):
            assert key not in json.dumps(response)
        assert client.get(url.replace("lead", "missing")).status_code == 404
        assert client.post(url).status_code == 405


def test_gradual_shift_can_be_visible_before_single_line_threshold_fails(archive, tmp_path):
    # Deterministic vector geometry to isolate the rule, independent of the corpus demo.
    db, add = archive
    add(1)
    for n, score, similarity in [(2, .72, .8), (3, .63, .62), (4, .60, .58)]:
        report = add(n, index=False)
        for row in report["results"]:
            row["quality"]["identity"]["self_similarity"] = score
            row["quality"]["generated_at"] = "2026-12-12"
        db.ingest(report)

        class Gradual(Model):
            def embed(self, path):
                _, info, cached = super().embed(path)
                return np.array([similarity, np.sqrt(1 - similarity ** 2)]), info, cached

        index_chapter(db, report["job_id"], n, Gradual(), audio_dir=tmp_path)
    assert [r["status"] for r in chapters(db)] == ["baseline", "stable", "watch", "persistent_drift"]
    assert all(line["reference_similarity"] > .56 for line in chapters(db)[-1]["lines"])


def test_missing_or_unfinished_job_is_not_indexed(archive, tmp_path):
    db, add = archive
    with pytest.raises(ValueError, match="Unknown"):
        index_chapter(db, "missing", 1, Model(), audio_dir=tmp_path)
    report = add(1, index=False)
    db.ingest(dict(report, job_id="unsettled", state="awaiting_review", offline_snapshot=False,
                   base_url="http://testserver", segment_states=[]))
    with pytest.raises(ValueError, match="finalized"):
        index_chapter(db, "unsettled", 1, Model(), audio_dir=tmp_path)
    assert not chapters(db)
