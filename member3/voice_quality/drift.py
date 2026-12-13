"""Opt-in, local chapter voice profiles. Diagnostic only, never a B review."""
from hashlib import sha256
import json
import math
from pathlib import Path
import re
from statistics import median
from tempfile import TemporaryDirectory

import numpy as np

from .content import normalize_text
from .report_store import AUDIO_DIR, encode
from .scoring import Thresholds, cosine_similarity, normalize

MIN_LINES = 2
DROP = .15
CENTROID_MIN = .65
MODEL_FIELDS = ("model_sha256", "architecture_sha256", "layers_sha256", "frontend",
                "frontend_version", "preprocessing", "embedding_size")


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _id(value):
    _require(isinstance(value, str) and value.strip(), "Expected a non-empty identifier")
    return value


def _version(value):
    if isinstance(value, str) and value.isdecimal():
        value = int(value)
    _require(type(value) is int and value > 0, "Expected a positive integer version or chapter number")
    return value


def _model_key(metadata):
    return sha256(encode({k: metadata[k] for k in MODEL_FIELDS}).encode()).hexdigest()


def _selected(db, job_id):
    job = db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
    _require(job is not None, "Unknown job")
    offline = job["mode"] == "offline"
    _require(job["state"] == ("archived" if offline else "completed"), "Job is not finalized")
    rows = db.execute("""SELECT s.position,s.attempt,s.state,a.details FROM segments s
        LEFT JOIN attempts a USING(job_id,position,attempt)
        WHERE s.job_id=? ORDER BY s.position""", (job_id,)).fetchall()
    _require(rows and all(r["details"] and r["state"] == ("archived" if offline else "accepted")
                          and r["position"] == i for i, r in enumerate(rows)), "Incomplete selected candidates")
    return dict(job), [json.loads(r["details"]) for r in rows]


def _vector(row, digest, model, folder, audio_dir, client, job_id):
    _require(re.fullmatch("[a-f0-9]{64}", digest), "Invalid WAV hash")
    cached = Path(audio_dir) / (digest + ".wav")
    if cached.is_file() and not cached.is_symlink():
        data = cached.read_bytes()
    else:
        _require(client is not None, f"Missing {digest}.wav. Supply --audio-dir or the original --base-url")
        from .b_review import _audio_route, _download
        data = _download(client, _audio_route(job_id, row["position"], row["attempt"]))
    _require(sha256(data).hexdigest() == digest, "Candidate WAV hash mismatch")
    path = folder / "probe.wav"
    path.write_bytes(data)
    vector, info, _ = model.embed(path)
    _require(info.has_enough_audio and "possible_clipping" not in info.warnings, "Unusable anchor audio")
    return normalize(vector).tolist()


def _evidence(job_id, rows, model, folder, audio_dir, client, project_id, chapter_id):
    roles = {}
    model_key = _model_key(model.metadata)
    version = None
    for row in rows:
        c, q = row["candidate"], row["quality"]
        for field, expected in (("project_id", project_id), ("chapter_id", chapter_id), ("job_id", job_id)):
            _require(c.get(field) in (expected, None) and row.get(field) in (expected, None),
                     f"Candidate does not belong to {field}")
        v = _version(c["script_version"])
        _require(version in (None, v), "Mixed script versions")
        version = v
        _require(_model_key(q["model"]) == model_key, "Speaker model differs from archived assessment")
        role = _id(c["character_id"])
        voice = [_id(c["voice_id"]), c["voice_profile_version"], _id(c["reference_sha256"])]
        group = roles.setdefault(role, dict(voice=voice, model_key=model_key, limits=None, lines=[]))
        _require(group["voice"] == voice, "Inconsistent voice binding in chapter")
        digest = row["audio_sha256"]
        text = normalize_text(c["text"])
        item = dict(position=row["position"], attempt=row["attempt"], segment_id=_id(c["segment_id"]),
                    audio_sha256=digest, text_hash=sha256(text.encode()).hexdigest())
        group["lines"].append(item)
        identity = q["identity"]
        if not q["audio"]["has_enough_audio"] or identity["status"] == "insufficient_audio":
            item["excluded"] = "insufficient_audio"
        elif "possible_clipping" in q["audio"]["warnings"] or identity["status"] == "needs_review":
            item["excluded"] = "audio_quality"
        elif not text or digest == voice[2] or q.get("script_changed"):
            item["excluded"] = "invalid_source"
        elif identity["status"] not in ("identity_pass", "identity_flagged") or not identity.get("thresholds"):
            item["excluded"] = "uncalibrated"
        else:
            limits = identity["thresholds"]
            Thresholds(**limits)
            _require(group["limits"] in (None, limits), "Inconsistent speaker limits")
            group["limits"] = limits
            score, margin = identity["self_similarity"], identity.get("margin")
            _require(math.isfinite(score) and -1 <= score <= 1 and
                     (margin is None or math.isfinite(margin) and -2 <= margin <= 2), "Invalid identity scores")
            _require(identity.get("target_character_id", role) == role, "Mismatched score target")
            item.update(score=score, margin=margin, passed=identity["status"] == "identity_pass",
                        rival=identity.get("strongest_other_character_id"),
                        vector=_vector(row, digest, model, folder, audio_dir, client, job_id))
    return version, roles


def index_chapter(store, job_id, ordinal, model, *, project_id=None, chapter_id=None,
                  audio_dir=AUDIO_DIR, client=None):
    """Bind an explicit book order to an immutable set of current candidates."""
    ordinal = _version(ordinal)
    with store.connect() as db:
        job, rows = _selected(db, job_id)
    if client is not None:
        _require(job["mode"] == "live" and job["base_url"] == str(client.base_url).rstrip("/"),
                 "Use the original live B service only")
    project_id = _id(project_id or rows[0]["candidate"].get("project_id"))
    chapter_id = _id(chapter_id or rows[0]["candidate"].get("chapter_id"))
    with TemporaryDirectory() as tmp:
        version, roles = _evidence(job_id, rows, model, Path(tmp), audio_dir, client, project_id, chapter_id)
    record = (job_id, project_id, chapter_id, ordinal, version, encode(roles))
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        _require(_selected(db, job_id) == (job, rows), "Job changed while indexing, refresh the archive")
        for other in db.execute("""SELECT p.*,j.base_url FROM chapter_profiles p JOIN jobs j USING(job_id)
                                   WHERE project_id=?""", (project_id,)):
            _require(other["base_url"] == job["base_url"], "Keep services in separate project archives")
            _require((other["chapter_id"] == chapter_id) == (other["ordinal"] == ordinal),
                     "Chapter ID and book order conflict")
            if other["chapter_id"] == chapter_id and other["script_version"] == version:
                _require(other["job_id"] == job_id, "A different job already represents this chapter version")
        old = db.execute("SELECT * FROM chapter_profiles WHERE job_id=?", (job_id,)).fetchone()
        if old:
            _require(tuple(old)[:5] == record[:5], "Cannot reassign an indexed job")
        db.execute("""INSERT INTO chapter_profiles VALUES (?,?,?,?,?,?) ON CONFLICT(job_id)
                      DO UPDATE SET evidence=excluded.evidence""", record)
    return dict(job_id=job_id, project_id=project_id, chapter_id=chapter_id, ordinal=ordinal,
                script_version=version, characters=sorted(roles), changed=not old or old["evidence"] != record[-1])


def _assess(group, entry, seen, baseline):
    usable, conflicts, flagged = [], [], []
    entry["lines"] = []
    for line in group["lines"]:
        summary = {key: line[key] for key in ("position", "attempt", "segment_id")}
        entry["lines"].append(summary)
        if "excluded" in line:
            summary["status"] = line["excluded"]
            continue
        keys = {(k, line[k]) for k in ("audio_sha256", "segment_id", "text_hash")}
        if seen.intersection(keys):
            summary["status"] = "duplicate"
            continue
        seen.update(keys)
        summary.update(reference_similarity=line["score"], margin=line["margin"])
        if line["margin"] is not None and line["margin"] <= 0:
            summary.update(status="role_conflict", rival_character_id=line["rival"])
            conflicts.append(line["position"])
            continue
        usable.append(line)
        if baseline is None:
            summary["status"] = "eligible" if line["passed"] else "flagged"
            if not line["passed"]:
                flagged.append(line["position"])
            continue
        sim = cosine_similarity(line["vector"], baseline["vector"])
        drop = baseline["score"] - line["score"]
        suspect = (sim < CENTROID_MIN and (drop >= DROP or line["score"] < group["limits"]["self_min"]))
        summary.update(baseline_similarity=sim, reference_drop=drop,
                       status="shift" if suspect else ("consistent" if line["passed"] else "flagged"))
        if suspect or not line["passed"]:
            flagged.append(line["position"])
    entry.update(usable=len(usable), conflicts=conflicts, flagged=flagged,
                 median_reference=median(r["score"] for r in usable) if usable else None)
    if baseline is None:
        good = [line for line in usable if line["passed"]]
        if len(good) >= MIN_LINES:
            baseline = dict(chapter_id=entry["chapter_id"], score=median(r["score"] for r in good),
                            vector=normalize(np.mean([r["vector"] for r in good], axis=0)))
    entry["baseline_chapter_id"] = baseline["chapter_id"] if baseline else None
    entry["baseline_reference"] = baseline["score"] if baseline else None
    count = sum(s["status"] == "shift" for s in entry["lines"])
    entry["shift_count"] = count
    if count >= MIN_LINES and count * 2 > len(usable):
        status = "watch"
    elif conflicts:
        status = "role_conflict"
    elif flagged:
        status = "isolated_anomaly" if len(flagged) == 1 else "review"
    elif len(usable) < MIN_LINES or not baseline:
        status = "insufficient"
    elif baseline["chapter_id"] == entry["chapter_id"]:
        status = "baseline"
    else:
        status = "stable"
    entry["status"] = status
    return baseline


def timeline(store, project_id, character_id):
    """Rebuild in book order, never ingest order. Expose no embeddings or text."""
    with store.connect() as db:
        rows = db.execute("""SELECT p.*,j.mode FROM chapter_profiles p JOIN jobs j USING(job_id)
           WHERE p.project_id=? AND p.script_version=(
               SELECT max(v.script_version) FROM chapter_profiles v
               WHERE v.project_id=p.project_id AND v.chapter_id=p.chapter_id)
           ORDER BY p.ordinal""", (project_id,)).fetchall()
    chapters, seen = [], set()
    prior, baseline, limits = None, None, None
    for row in rows:
        group = json.loads(row["evidence"]).get(character_id)
        if not group:
            continue
        entry = {k: row[k] for k in ("job_id", "ordinal", "chapter_id", "script_version", "mode")}
        entry.update(voice_id=group["voice"][0], voice_profile_version=group["voice"][1], reset_reason=None)
        if prior:
            if prior["voice"] != group["voice"]:
                entry["reset_reason"] = "voice_changed"
            elif prior["model_key"] != group["model_key"] or (group["limits"] and limits and group["limits"] != limits):
                entry["reset_reason"] = "scoring_changed"
            if entry["reset_reason"]:
                baseline, limits, seen = None, None, set()
        if group["limits"]:
            limits = group["limits"]
        baseline = _assess(group, entry, seen, baseline)
        if chapters and not entry["reset_reason"] and chapters[-1]["ordinal"] + 1 == row["ordinal"]:
            if chapters[-1]["status"] in ("watch", "persistent_drift"):
                if entry["status"] == "watch":
                    entry["status"] = "persistent_drift"
                elif entry["status"] == "stable":
                    entry["status"] = "recovered"
        entry["review_positions"] = sorted(entry["conflicts"] + entry["flagged"])
        chapters.append(entry)
        prior = group
    return dict(project_id=project_id, character_id=character_id, diagnostic_only=True,
                rules=dict(min_lines=MIN_LINES, drop=DROP, centroid_min=CENTROID_MIN, consecutive=2),
                chapters=chapters)
