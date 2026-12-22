"""Persistent synthesis queue and HTTP endpoints for B."""

import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import threading
from tempfile import TemporaryDirectory
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError

from .inference import InferenceProcess
from .pacing import PACING_RULE_VERSION, PaceMode, build_export_plan, render_srt, to_timeline_dict
from .sfx import SFX_RULE_VERSION, SfxMode, load_sfx_catalog, overlay_sfx_on_wav, plan_sfx_events, to_sfx_dict
from .synthesis import ROOT, SegmentSynthesizer, publish, read_profiles

DATA = Path(os.getenv("VOICE_BACKEND_DATA", ROOT / "voice-data")).resolve()
MODEL = Path(os.getenv("VOICE_BACKEND_MODEL", ROOT / "CosyVoice/pretrained_models/Fun-CosyVoice3-0.5B")).resolve()
PROFILES = Path(os.getenv("VOICE_BACKEND_PROFILES", Path(__file__).with_name("profiles.example.json")))
log = logging.getLogger(__name__)


class Delivery(BaseModel):
    instruction: str = ""


class Segment(BaseModel):
    segment_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$", max_length=100)
    character_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    emotion: str | None = None
    intensity: float | None = Field(default=None, ge=0, le=1)
    delivery: Delivery | None = None
    pause_before_ms: int | None = Field(default=None, ge=0, le=1500)
    scene_break: bool | None = None
    suspense_reveal: bool | None = None
    role: str | None = None
    sfx_events: list[dict] | None = None


class Submission(BaseModel):
    project_id: str = Field(min_length=1)
    script_version: int | str
    segments: list[Segment] = Field(min_length=1)
    require_review: bool = True


class Binding(BaseModel):
    voice_id: str


class Review(BaseModel):
    action: Literal["accept", "retry", "manual"]
    reason: str = ""
    instruction: str | None = None
    synthesis_text: str | None = Field(default=None, min_length=1)
    speed: float | None = Field(default=None, ge=0.5, le=2.0)
    selected_attempt: int | None = Field(default=None, ge=0, le=2)


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def fingerprint(value):
    return hashlib.sha256(encode(value).encode("utf-8")).hexdigest()


@contextmanager
def db():
    connection = sqlite3.connect(DATA / "queue.db", timeout=30)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys=ON")
        with connection:
            yield connection
    finally:
        connection.close()


def init_db():
    DATA.mkdir(parents=True, exist_ok=True)
    with db() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS voice_profiles (
                voice_id TEXT, version INTEGER, reference_wav TEXT NOT NULL,
                reference_sha256 TEXT NOT NULL, transcript TEXT NOT NULL,
                PRIMARY KEY(voice_id, version)
            );
            CREATE TABLE IF NOT EXISTS bindings (
                project_id TEXT, character_id TEXT, voice_id TEXT NOT NULL,
                PRIMARY KEY(project_id, character_id)
            );
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, request TEXT NOT NULL, state TEXT NOT NULL,
                cancel_requested INTEGER NOT NULL DEFAULT 0, error TEXT
            );
            CREATE TABLE IF NOT EXISTS segments (
                job_id TEXT REFERENCES jobs(id), position INTEGER, input TEXT NOT NULL,
                state TEXT NOT NULL, attempt INTEGER NOT NULL DEFAULT 0,
                options TEXT NOT NULL DEFAULT '{}',
                PRIMARY KEY(job_id, position)
            );
            CREATE TABLE IF NOT EXISTS candidates (
                job_id TEXT, position INTEGER, attempt INTEGER, audio_key TEXT NOT NULL,
                metadata TEXT NOT NULL, review TEXT,
                PRIMARY KEY(job_id, position, attempt),
                FOREIGN KEY(job_id, position) REFERENCES segments(job_id, position)
            );
        """)
        conn.execute("""
            UPDATE jobs SET state=CASE WHEN cancel_requested THEN 'cancelled' ELSE 'queued' END
            WHERE state='running'
        """)


def _store_voice_profiles(profiles):
    with db() as conn:
        for voice_id, profile in profiles.items():
            previous = conn.execute(
                "SELECT reference_sha256,transcript FROM voice_profiles WHERE voice_id=? AND version=?",
                (voice_id, profile.version),
            ).fetchone()
            if previous and tuple(previous) != (profile.reference_sha256, profile.transcript):
                raise ValueError(f"{voice_id}: reference or transcript changed. Increment the profile version.")
            conn.execute("INSERT OR IGNORE INTO voice_profiles VALUES (?,?,?,?,?)",
                         (voice_id, profile.version, str(profile.reference_wav), profile.reference_sha256, profile.transcript))


def _refresh_job(conn, job_id):
    states = {row["state"] for row in conn.execute("SELECT state FROM segments WHERE job_id=?", (job_id,))}
    job = conn.execute("SELECT cancel_requested FROM jobs WHERE id=?", (job_id,)).fetchone()
    if job["cancel_requested"]:
        state = "cancelled"
    elif "pending" in states:
        state = "queued"
    elif "review" in states:
        state = "awaiting_review"
    elif "manual" in states:
        state = "manual_review"
    else:
        state = "completed"
    conn.execute("UPDATE jobs SET state=? WHERE id=?", (state, job_id))


def _audio_file(key, segment_id):
    return DATA / "audio" / key / f"{segment_id}.wav"


def _run_one(synth, engine=None):
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("""
            SELECT s.*, j.request FROM segments s JOIN jobs j ON j.id=s.job_id
            WHERE j.state='queued' AND s.state='pending' ORDER BY j.rowid, s.position LIMIT 1
        """).fetchone()
        if row is None:
            return False
        job_id, position, attempt = row["job_id"], row["position"], row["attempt"]
        conn.execute("UPDATE jobs SET state='running' WHERE id=?", (job_id,))

    try:
        request = json.loads(row["request"])
        # Older jobs predate loader metadata. Resume them against the same model files.
        recorded_engine = request["engine"]
        if engine is not None and any(engine.get(k) != v for k, v in recorded_engine.items()):
            raise ValueError("Model files changed since submission. Submit the script again.")
        segment = json.loads(row["input"])
        voice_id = segment.pop("voice_id")
        expected_voice = segment.pop("voice_snapshot")
        profile = synth.profiles[voice_id]
        if expected_voice != _voice_snapshot(profile):
            raise ValueError("Voice profile changed since submission. Submit the script again.")
        options = json.loads(row["options"])
        key = fingerprint([segment, voice_id, expected_voice, engine or recorded_engine, attempt, options])
        audio_file = _audio_file(key, segment["segment_id"])
        manifest = audio_file.parent / "metadata.json"
        cache_hit = manifest.is_file() and audio_file.is_file()
        if cache_hit:
            metadata = json.loads(manifest.read_text(encoding="utf-8"))
        else:
            input_segment = {**segment, "character_id": voice_id}
            if "instruction" in options:
                input_segment["delivery"] = {"instruction": options["instruction"]}
            if "synthesis_text" in options:
                input_segment["text"] = options["synthesis_text"]
            audio_file.parent.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=audio_file.parent.parent) as temporary:
                staged = Path(temporary) / "candidate"
                metadata = synth.synthesize_segment(input_segment, staged, speed=options.get("speed", 1.0))
                if audio_file.parent.exists():
                    raise RuntimeError(f"Existing cache entry is incomplete: {audio_file.parent}")
                metadata["audio_path"] = str(audio_file)
                (staged / "metadata.json").write_text(encode(metadata), encoding="utf-8")
                publish(staged, audio_file.parent)
        result = {
            **metadata,
            "project_id": request["project_id"],
            "intensity": segment.get("intensity"),
            "speed": options.get("speed", 1.0),
            "model_load_seconds": None if cache_hit else metadata.get("model_load_seconds"),
            "peak_cuda_mib": None if cache_hit else metadata.get("peak_cuda_mib"),
            "text": segment["text"],
            "synthesis_text": metadata["text"],
            "character_id": segment["character_id"],
            "voice_id": voice_id,
            "script_version": request["script_version"],
            "cache_hit": cache_hit,
            "elapsed_seconds": 0 if cache_hit else metadata["elapsed_seconds"],
        }
        with db() as conn:
            conn.execute("INSERT INTO candidates VALUES (?,?,?,?,?,NULL)", (job_id, position, attempt, key, encode(result)))
            conn.execute(
                "UPDATE segments SET state=? WHERE job_id=? AND position=?",
                ("review" if request["require_review"] else "accepted", job_id, position),
            )
            _refresh_job(conn, job_id)
    except Exception as error:
        log.exception("Synthesis failed for job %s, segment %s", job_id, position)
        with db() as conn:
            conn.execute("""
                UPDATE jobs SET state=CASE WHEN cancel_requested THEN 'cancelled' ELSE 'failed' END, error=?
                WHERE id=?
            """, (str(error), job_id))
    return True


def _worker(stop, synth, engine):
    try:
        while not stop.is_set():
            synth.reap()
            if not _run_one(synth, engine):
                stop.wait(0.5)
    finally:
        synth.close()


@asynccontextmanager
async def lifespan(app):
    # Windows file locks are released when the owning process exits.
    import msvcrt

    DATA.mkdir(parents=True, exist_ok=True)
    with (DATA / "worker.lock").open("a+b") as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        init_db()
        app.state.profiles = read_profiles(PROFILES)
        _store_voice_profiles(app.state.profiles)
        app.state.engine = {
            "path": str(MODEL),
            "low_memory": os.getenv("COSYVOICE_LOW_MEMORY") == "1",
            "loader": "cosyvoice3-v2",
            "files": [[str(path.relative_to(MODEL)), path.stat().st_size, path.stat().st_mtime_ns]
                      for path in sorted(MODEL.rglob("*")) if path.is_file()],
        }
        stop = threading.Event()
        app.state.inference = InferenceProcess(app.state.profiles, MODEL, SegmentSynthesizer)
        worker = threading.Thread(target=_worker, args=(stop, app.state.inference, app.state.engine))
        app.state.worker = worker
        worker.start()
        try:
            yield
        finally:
            stop.set()
            worker.join()


app = FastAPI(lifespan=lifespan, title="Novel voice backend")


def _voice_snapshot(profile):
    return [profile.version, profile.reference_sha256, fingerprint(profile.transcript)]


def _review_history(record):
    if not record:
        return []
    value = json.loads(record)
    return value if isinstance(value, list) else [value]


def _job(conn, job_id):
    row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Job not found")
    return row


@app.get("/health")
def health():
    with db() as conn:
        conn.execute("SELECT 1 FROM jobs LIMIT 1")
    required = ("cosyvoice3.yaml", "llm.pt", "flow.pt", "hift.pt", "campplus.onnx",
                "speech_tokenizer_v3.onnx", "CosyVoice-BlankEN/config.json")
    return {
        "database": "ready",
        "worker": app.state.worker.is_alive(),
        "inference_pid": app.state.inference.pid,
        "idle_seconds": app.state.inference.idle_seconds,
        "model_files": all((MODEL / name).is_file() for name in required),
        "ffmpeg": shutil.which("ffmpeg") is not None,
    }


@app.get("/voices")
def voices():
    items = []
    for key, profile in app.state.profiles.items():
        entry = {"voice_id": key, "version": profile.version, "gender": profile.gender}
        if profile.label:
            entry["label"] = profile.label
        items.append(entry)
    return items


@app.get("/voices/{voice_id}/preview")
def preview(voice_id: str):
    profile = app.state.profiles.get(voice_id)
    if profile is None:
        raise HTTPException(404, "Voice not found")
    return FileResponse(profile.reference_wav, media_type="audio/wav")


@app.get("/projects/{project_id}/bindings")
def bindings(project_id: str):
    with db() as conn:
        return dict(conn.execute("SELECT character_id, voice_id FROM bindings WHERE project_id=?", (project_id,)))


@app.put("/projects/{project_id}/bindings/{character_id}")
def bind(project_id: str, character_id: str, binding: Binding):
    if binding.voice_id not in app.state.profiles:
        raise HTTPException(404, "Voice not found")
    with db() as conn:
        conn.execute("INSERT OR REPLACE INTO bindings VALUES (?,?,?)", (project_id, character_id, binding.voice_id))
    return binding


def _read_script(chapter_id, expected_version):
    if not re.fullmatch("[a-f0-9]{32}", chapter_id):
        raise HTTPException(422, "Invalid chapter ID")
    base = os.getenv("VOICE_BACKEND_A_URL", "http://127.0.0.1:8000").rstrip("/")
    try:
        response = httpx.get(f"{base}/chapters/{chapter_id}/script", timeout=15, trust_env=False)
        if response.status_code == 404:
            raise HTTPException(404, "Chapter not found")
        script = response.raise_for_status().json()
        if not isinstance(script, dict) or script.get("chapter_id") != chapter_id:
            raise ValueError("Wrong chapter")
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(502, "Cannot read chapter from A") from exc
    if script.get("status") != "ready" or script.get("script_version") != expected_version:
        raise HTTPException(409, "Script is not ready or version changed. Refresh the chapter.")
    return script


@app.post("/chapters/{chapter_id}/jobs", status_code=202)
def submit_chapter(chapter_id: str, expected_version: int):
    """Fetch a versioned snapshot. Do not start synthesis for unreviewed text."""
    script = _read_script(chapter_id, expected_version)
    try:
        segments = []
        for row in sorted(script["segments"], key=lambda item: item["ordinal"]):
            if not row["speakable"] or not row["text"].strip():
                continue
            if row["needs_review"]:
                raise HTTPException(409, f"Review segment {row['id']} in A first")
            segments.append(Segment(
                segment_id=row["id"], character_id=row["character_id"], text=row["text"],
                emotion=row["emotion"], intensity=row["intensity"],
                delivery=Delivery(instruction=row["instruction"]) if row["instruction"].strip() else None,
            ))
        if not segments:
            raise HTTPException(422, "No speakable segments")
        submission = Submission(project_id=script["project_id"], script_version=expected_version, segments=segments)
    except (KeyError, TypeError, AttributeError, ValidationError) as exc:
        raise HTTPException(502, "Invalid script from A") from exc
    return _submit(submission, chapter_id)


@app.get("/jobs")
def list_jobs(limit: int = 50):
    clamped = max(1, min(200, int(limit)))
    with db() as conn:
        rows = conn.execute("""
            SELECT j.id, j.state, j.request,
                   COUNT(s.position) AS segment_count,
                   SUM(CASE WHEN s.state='accepted' THEN 1 ELSE 0 END) AS accepted_count
            FROM jobs j
            LEFT JOIN segments s ON s.job_id=j.id
            GROUP BY j.id
            ORDER BY j.rowid DESC
            LIMIT ?
        """, (clamped,)).fetchall()
    items = []
    for row in rows:
        req = json.loads(row["request"])
        segs = req.get("segments") or []
        first_text = str(segs[0].get("text") or "").strip() if segs else ""
        preview_text = first_text[:28] + ("…" if len(first_text) > 28 else "")
        items.append({
            "job_id": row["id"],
            "state": row["state"],
            "project_id": req.get("project_id", ""),
            "chapter_id": req.get("chapter_id"),
            "script_version": req.get("script_version", 1),
            "segment_count": int(row["segment_count"] or 0),
            "accepted_count": int(row["accepted_count"] or 0),
            "preview_text": preview_text,
        })
    return {"items": items}


@app.post("/jobs", status_code=202)
def submit(submission: Submission):
    return _submit(submission)


def _submit(submission, chapter_id=None):
    ids = [segment.segment_id.casefold() for segment in submission.segments]
    if len(ids) != len(set(ids)):
        raise HTTPException(422, "Segment IDs must be unique")
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        assigned = dict(conn.execute("SELECT character_id, voice_id FROM bindings WHERE project_id=?", (submission.project_id,)))
        segments = []
        for segment in submission.segments:
            voice_id = assigned.get(segment.character_id)
            if voice_id not in app.state.profiles:
                raise HTTPException(422, f"Bind a voice for {segment.character_id} first")
            if not segment.text.strip():
                raise HTTPException(422, f"Empty text in {segment.segment_id}")
            profile = app.state.profiles[voice_id]
            dumped = segment.model_dump()
            for opt_key in ("pause_before_ms", "scene_break", "suspense_reveal", "role", "sfx_events"):
                if dumped.get(opt_key) is None:
                    dumped.pop(opt_key, None)
            segments.append({**dumped, "voice_id": voice_id, "voice_snapshot": _voice_snapshot(profile)})
        request = {**submission.model_dump(exclude={"segments"}), "segments": segments, "engine": app.state.engine}
        if chapter_id:
            request["chapter_id"] = chapter_id
        job_id = fingerprint(request)
        if conn.execute("SELECT 1 FROM jobs WHERE id=?", (job_id,)).fetchone() is None:
            conn.execute("INSERT INTO jobs (id,request,state) VALUES (?,?,'queued')", (job_id, encode(request)))
            conn.executemany(
                "INSERT INTO segments (job_id,position,input,state) VALUES (?,?,?,'pending')",
                ((job_id, position, encode(segment)) for position, segment in enumerate(segments)),
            )
    return {"job_id": job_id}


@app.get("/jobs/{job_id}")
def status(job_id: str):
    with db() as conn:
        job = _job(conn, job_id)
        request = json.loads(job["request"])
        segments = []
        for segment in conn.execute("SELECT * FROM segments WHERE job_id=? ORDER BY position", (job_id,)):
            position = segment["position"]
            candidates = []
            for candidate in conn.execute("SELECT * FROM candidates WHERE job_id=? AND position=? ORDER BY attempt", (job_id, position)):
                metadata = json.loads(candidate["metadata"])
                metadata.pop("audio_path", None)
                history = _review_history(candidate["review"])
                candidates.append({
                    **metadata,
                    "attempt": candidate["attempt"],
                    "review": history[-1] if history else None,
                    "review_history": history,
                    "url": f"/jobs/{job_id}/segments/{position}/candidates/{candidate['attempt']}",
                })
            segments.append({
                "position": position, "state": segment["state"], "attempt": segment["attempt"],
                "input": json.loads(segment["input"]), "candidates": candidates,
            })
    candidates = [candidate for segment in segments for candidate in segment["candidates"]]
    generated = [candidate for candidate in candidates if not candidate["cache_hit"]]
    seconds = sum(candidate["elapsed_seconds"] for candidate in generated)
    audio_seconds = sum(candidate["duration_seconds"] for candidate in generated)
    metrics = {
        "generated_candidates": len(generated),
        "cache_hits": len(candidates) - len(generated),
        "synthesis_seconds": round(seconds, 2),
        "generated_audio_seconds": round(audio_seconds, 2),
        "rtf": round(seconds / audio_seconds, 2) if audio_seconds else None,
        "retry_synthesis_seconds": round(sum(c["elapsed_seconds"] for c in generated if c["attempt"] > 0), 2),
        "peak_cuda_mib": max((c["peak_cuda_mib"] for c in generated if c["peak_cuda_mib"] is not None), default=None),
    }
    return {"job_id": job_id, "state": job["state"], "cancel_requested": bool(job["cancel_requested"]),
            "project_id": request["project_id"], "chapter_id": request.get("chapter_id"),
            "script_version": request["script_version"],
            "error": job["error"], "segments": segments, "metrics": metrics}


@app.post("/jobs/{job_id}/cancel")
def cancel(job_id: str):
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        job = _job(conn, job_id)
        if job["state"] not in {"queued", "running", "awaiting_review", "cancelled"}:
            raise HTTPException(409, "Job cannot be cancelled in its current state")
        conn.execute("""
            UPDATE jobs SET cancel_requested=1, state=CASE WHEN state='running' THEN state ELSE 'cancelled' END
            WHERE id=?
        """, (job_id,))
    return {"job_id": job_id, "cancel_requested": True}


@app.post("/jobs/{job_id}/resume")
def resume(job_id: str):
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        job = _job(conn, job_id)
        if job["state"] not in {"cancelled", "failed"}:
            raise HTTPException(409, "Only cancelled or failed jobs can be resumed")
        conn.execute("UPDATE jobs SET cancel_requested=0,error=NULL WHERE id=?", (job_id,))
        _refresh_job(conn, job_id)
    return {"job_id": job_id}


@app.post("/jobs/{job_id}/segments/{position}/review/{attempt}")
def review(job_id: str, position: int, attempt: int, decision: Review):
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        job = _job(conn, job_id)
        segment = conn.execute("SELECT * FROM segments WHERE job_id=? AND position=?", (job_id, position)).fetchone()
        if segment is None:
            raise HTTPException(404, "Segment not found")
        previous = conn.execute("SELECT review FROM candidates WHERE job_id=? AND position=? AND attempt=?",
                                (job_id, position, attempt)).fetchone()
        recorded = decision.model_dump()
        history = _review_history(previous["review"]) if previous else []
        manual_resolution = segment["state"] == "manual" and decision.action == "accept"
        if recorded in history:
            return {"job_id": job_id}
        if job["cancel_requested"] or (segment["state"] != "review" and not manual_resolution) or segment["attempt"] != attempt:
            raise HTTPException(409, "This candidate is not awaiting review")
        if decision.selected_attempt is not None and decision.action != "accept":
            raise HTTPException(422, "Only an acceptance can select a candidate")
        tweaks = decision.model_dump(exclude={"action", "reason", "selected_attempt"}, exclude_none=True)
        if decision.action == "retry" and attempt < 2:
            if len(tweaks) != 1 or any(isinstance(value, str) and not value.strip() for value in tweaks.values()):
                raise HTTPException(422, "Provide one nonempty retry adjustment")
            options = json.loads(segment["options"])
            original = json.loads(segment["input"])
            current = {"speed": 1.0, "instruction": (original.get("delivery") or {}).get("instruction"),
                       "synthesis_text": original["text"], **options}
            if all(current.get(key) == value for key, value in tweaks.items()):
                raise HTTPException(422, "Retry adjustment must change a setting")
            options.update(tweaks)
            conn.execute(
                "UPDATE segments SET state='pending',attempt=attempt+1,options=? WHERE job_id=? AND position=?",
                (encode(options), job_id, position),
            )
        else:
            selected = decision.selected_attempt if decision.selected_attempt is not None else attempt
            if conn.execute("SELECT 1 FROM candidates WHERE job_id=? AND position=? AND attempt=?",
                            (job_id, position, selected)).fetchone() is None:
                raise HTTPException(404, "Selected candidate not found")
            conn.execute(
                "UPDATE segments SET state=?,attempt=? WHERE job_id=? AND position=?",
                ("accepted" if decision.action == "accept" else "manual", selected, job_id, position),
            )
        conn.execute("UPDATE candidates SET review=? WHERE job_id=? AND position=? AND attempt=?",
                     (encode([*history, recorded]), job_id, position, attempt))
        if job["state"] not in {"running", "failed"}:
            _refresh_job(conn, job_id)
    return {"job_id": job_id}


@app.get("/jobs/{job_id}/segments/{position}/candidates/{attempt}")
def candidate_audio(job_id: str, position: int, attempt: int):
    with db() as conn:
        row = conn.execute("SELECT metadata FROM candidates WHERE job_id=? AND position=? AND attempt=?",
                           (job_id, position, attempt)).fetchone()
    if row is None:
        raise HTTPException(404, "Candidate not found")
    return FileResponse(json.loads(row["metadata"])["audio_path"], media_type="audio/wav")


@app.get("/jobs/{job_id}/export/{format}")
def export(
    job_id: str,
    format: Literal["wav", "mp3", "srt", "timeline"],
    pace: PaceMode = "fixed",
    sfx: SfxMode = "off",
):
    with db() as conn:
        job = _job(conn, job_id)
        if job["state"] != "completed":
            raise HTTPException(409, "Job has not completed")
        request = json.loads(job["request"])
        rows = conn.execute("""
            SELECT s.position, s.attempt, s.input, c.audio_key, c.metadata
            FROM segments s JOIN candidates c
            ON s.job_id=c.job_id AND s.position=c.position AND s.attempt=c.attempt
            WHERE s.job_id=? ORDER BY s.position
        """, (job_id,)).fetchall()
    if request.get("chapter_id"):
        current = _read_script(request["chapter_id"], request["script_version"])
        if current.get("project_id") != request["project_id"]:
            raise HTTPException(409, "Chapter project changed")

    catalog = load_sfx_catalog() if sfx == "on" else None
    sfx_key_part = [sfx, SFX_RULE_VERSION, catalog.digest if catalog else ""] if sfx == "on" else ["off"]
    selection_key = [(row["position"], row["attempt"], row["audio_key"]) for row in rows]
    export_key = fingerprint([job_id, selection_key, pace, PACING_RULE_VERSION, format, sfx_key_part])
    sfx_suffix = "-sfx" if sfx == "on" else ""
    filenames = {
        "wav": f"audiobook-{pace}{sfx_suffix}.wav",
        "mp3": f"audiobook-{pace}{sfx_suffix}.mp3",
        "srt": f"audiobook-{pace}{sfx_suffix}.srt",
        "timeline": f"timeline-{pace}{sfx_suffix}.json",
    }
    media_types = {
        "wav": "audio/wav",
        "mp3": "audio/mpeg",
        "srt": "text/plain; charset=utf-8",
        "timeline": "application/json; charset=utf-8",
    }
    destination = DATA / "exports" / job_id / export_key[:16] / filenames[format]
    destination.parent.mkdir(exist_ok=True, parents=True)
    if not destination.is_file():
        entries = []
        explicit_sfx_by_pos: dict[int, list[dict]] = {}
        for row in rows:
            input_seg = json.loads(row["input"])
            cand_meta = json.loads(row["metadata"])
            if isinstance(input_seg.get("sfx_events"), list) and input_seg["sfx_events"]:
                explicit_sfx_by_pos[row["position"]] = input_seg["sfx_events"]
            entries.append((row["position"], row["attempt"], input_seg, cand_meta, Path(cand_meta["audio_path"])))
        try:
            plan = build_export_plan(
                job_id=job_id,
                project_id=request["project_id"],
                chapter_id=request.get("chapter_id"),
                script_version=request["script_version"],
                entries=entries,
                pace=pace,
            )
            sfx_catalog = catalog if catalog is not None else load_sfx_catalog()
            sfx_plan = plan_sfx_events(
                plan,
                sfx_catalog,
                enabled=(sfx == "on"),
                explicit_events_by_pos=explicit_sfx_by_pos or None,
            )
        except (OSError, ValueError) as error:
            raise HTTPException(500, f"Export plan failed: {error}") from error

        if format == "timeline":
            payload = to_timeline_dict(plan)
            payload["sfx"] = to_sfx_dict(sfx_plan)
            _write_text_atomic(json.dumps(payload, ensure_ascii=False, indent=2), destination)
        elif format == "srt":
            _write_text_atomic(render_srt(plan), destination)
        else:
            _assemble(plan, destination, sfx_plan=sfx_plan if sfx == "on" else None, sfx_catalog=sfx_catalog if sfx == "on" else None)
    return FileResponse(destination, filename=destination.name, media_type=media_types[format])


def _write_text_atomic(text: str, destination: Path):
    with NamedTemporaryFile(dir=destination.parent, suffix=".part", delete=False, mode="w", encoding="utf-8", newline="\n") as tmp:
        tmp.write(text)
        temp_path = Path(tmp.name)
    try:
        publish(temp_path, destination)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise


def _assemble(plan, destination, *, sfx_plan=None, sfx_catalog=None):
    # Feed ordered mono PCM through one FFmpeg process using the unified ExportPlan frame gaps.
    import wave

    with NamedTemporaryFile(dir=destination.parent, suffix=".wav", delete=False) as raw:
        joined = Path(raw.name)
    with NamedTemporaryFile(dir=destination.parent, suffix=".wav", delete=False) as raw:
        mixed = Path(raw.name)
    with NamedTemporaryFile(dir=destination.parent, suffix=destination.suffix, delete=False) as raw:
        encoded = Path(raw.name)
    try:
        with wave.open(str(joined), "wb") as output:
            output.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
            for seg in plan.segments:
                with wave.open(str(seg.audio_path), "rb") as source:
                    if (source.getnchannels(), source.getsampwidth(), source.getframerate()) != (1, 2, 24000):
                        raise ValueError("Expected mono 24 kHz PCM16 candidates")
                    if seg.gap_frames > 0:
                        output.writeframes(b"\x00" * (seg.gap_frames * 2))
                    while data := source.readframes(24000):
                        output.writeframes(data)
        ffmpeg_input = joined
        if sfx_plan is not None and sfx_catalog is not None and sfx_plan.events:
            overlay_sfx_on_wav(joined, sfx_plan, sfx_catalog, mixed)
            ffmpeg_input = mixed
        audio_filter = "loudnorm=I=-18:TP=-2:LRA=11"
        if destination.suffix.lower() == ".wav" and plan.total_frames > 0:
            audio_filter = f"{audio_filter},aresample=24000,apad,atrim=end_sample={plan.total_frames}"
        subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(ffmpeg_input), "-af",
             audio_filter, "-ar", "24000", "-ac", "1", str(encoded)],
            check=True, capture_output=True,
        )
        publish(encoded, destination)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise HTTPException(500, f"Audio export failed: {error}") from error
    finally:
        joined.unlink(missing_ok=True)
        mixed.unlink(missing_ok=True)
        encoded.unlink(missing_ok=True)
