"""SQLite archive for B scans, automatic audits and operator receipts."""
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / ".quality" / "reports.sqlite3"
AUDIO_DIR = ROOT / ".cache" / "replay-audio"

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
 job_id TEXT PRIMARY KEY, base_url TEXT NOT NULL, state TEXT NOT NULL, mode TEXT NOT NULL,
 updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS segments (
 job_id TEXT, position INTEGER, state TEXT NOT NULL, attempt INTEGER NOT NULL,
 PRIMARY KEY(job_id,position), FOREIGN KEY(job_id) REFERENCES jobs(job_id)
);
CREATE TABLE IF NOT EXISTS attempts (
 job_id TEXT, position INTEGER, attempt INTEGER, audio_hash TEXT, segment_id TEXT, character_id TEXT,
 issue TEXT, suggestion TEXT, details TEXT NOT NULL, assessed_at TEXT NOT NULL,
 PRIMARY KEY(job_id,position,attempt), FOREIGN KEY(job_id,position) REFERENCES segments
);
CREATE TABLE IF NOT EXISTS reviews (
 id INTEGER PRIMARY KEY, job_id TEXT, position INTEGER, attempt INTEGER,
 action TEXT, status TEXT, details TEXT NOT NULL UNIQUE, recorded_at TEXT NOT NULL,
 FOREIGN KEY(job_id,position,attempt) REFERENCES attempts
);
CREATE INDEX IF NOT EXISTS ix_reviews_job ON reviews(job_id,position,attempt);
CREATE TABLE IF NOT EXISTS imports (
 digest TEXT PRIMARY KEY, job_id TEXT REFERENCES jobs(job_id), recorded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chapter_profiles (
 job_id TEXT PRIMARY KEY REFERENCES jobs(job_id), project_id TEXT NOT NULL,
 chapter_id TEXT NOT NULL, ordinal INTEGER NOT NULL CHECK(ordinal >= 1),
 script_version INTEGER NOT NULL CHECK(script_version >= 1), evidence TEXT NOT NULL,
 UNIQUE(project_id,chapter_id,script_version)
);
CREATE INDEX IF NOT EXISTS ix_chapter_order ON chapter_profiles(project_id,ordinal);
CREATE VIEW IF NOT EXISTS current_segments AS
 SELECT s.*,a.segment_id,a.character_id,a.issue,a.suggestion,a.assessed_at,
 json_extract(a.details,'$.quality.identity.self_similarity') AS self_similarity,
 json_extract(a.details,'$.quality.identity.margin') AS margin,
 json_extract(a.details,'$.quality.content_check.cer') AS cer,
 json_extract(a.details,'$.candidate.text') AS text,
 json_extract(a.details,'$.suggestion.reason') AS reason,
 json_extract(a.details,'$.error') AS error
 FROM segments s LEFT JOIN attempts a USING(job_id,position,attempt);
"""


def encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def indexes(row):
    position, attempt = row["position"], row["attempt"]
    if type(position) is not int or position < 0 or type(attempt) is not int or attempt not in range(3):
        raise ValueError("Invalid position or attempt")
    return position, attempt


def _segment(db, job, row, state):
    pos, attempt = indexes(row)
    db.execute("""INSERT INTO segments VALUES(?,?,?,?)
        ON CONFLICT(job_id,position) DO UPDATE SET state=excluded.state,attempt=excluded.attempt
        WHERE segments.state!='accepted' AND
        (excluded.state='accepted' OR excluded.attempt>segments.attempt OR
        (excluded.attempt=segments.attempt AND segments.state!='manual'))""",
               (job, pos, state, attempt))


def _measure(db, job, row, history=False):
    pos, n = indexes(row)
    old = db.execute("SELECT * FROM attempts WHERE job_id=? AND position=? AND attempt=?",
                     (job, pos, n)).fetchone()
    candidate = row.get("candidate", {})
    quality = row.get("quality", {})
    digest = row.get("audio_sha256")
    if "error" not in row:
        if (candidate["attempt"] != n or candidate["character_id"] != quality["character_id"]
                or candidate["segment_id"] != quality["segment_id"] or not digest):
            raise ValueError("Candidate and report identifiers disagree")
        if old and old["audio_hash"] and old["audio_hash"] != digest:
            raise ValueError("Candidate bytes changed for an existing attempt")
        original = db.execute("""SELECT details FROM attempts WHERE job_id=? AND position=?
                              AND segment_id IS NOT NULL LIMIT 1""", (job, pos)).fetchone()
        if original:
            prior = json.loads(original[0])["candidate"]
            for key in ("segment_id", "character_id", "voice_id", "voice_profile_version",
                        "reference_sha256", "script_version", "text"):
                if prior[key] != candidate[key]:
                    raise ValueError(f"Segment metadata changed: {key}")
    assessed = quality.get("generated_at", "")
    if old and old["audio_hash"] and (history or "error" in row or
                                      (old["suggestion"] and old["assessed_at"] > assessed)):
        return
    details = {k: v for k, v in row.items() if k != "history"}
    issue = "input_error" if "error" in row else row.get("decision", {}).get("issue")
    db.execute("""INSERT INTO attempts VALUES(?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(job_id,position,attempt) DO UPDATE SET audio_hash=excluded.audio_hash,
        segment_id=excluded.segment_id,character_id=excluded.character_id,issue=excluded.issue,
        suggestion=excluded.suggestion,details=excluded.details,assessed_at=excluded.assessed_at""",
               (job, pos, n, digest, candidate.get("segment_id"), candidate.get("character_id"),
                issue, row.get("suggestion", {}).get("action"), encode(details), assessed))


def _receipt(db, job, item, now):
    if item["job_id"] != job or item.get("response", {}).get("job_id", job) != job:
        raise ValueError("Receipt job mismatch")
    pos, n = indexes(item)
    action = item["payload"]["action"]
    status = item["status"]
    if action not in ("manual", "retry", "accept") or status not in ("submitted", "conflict", "preview"):
        raise ValueError("Invalid review receipt")
    if status == "preview":
        return
    if not db.execute("SELECT 1 FROM attempts WHERE job_id=? AND position=? AND attempt=?",
                      (job, pos, n)).fetchone():
        raise ValueError("No archived candidate for this review")
    inserted = db.execute("""INSERT INTO reviews(job_id,position,attempt,action,status,details,recorded_at)
                            VALUES(?,?,?,?,?,?,?) ON CONFLICT(details) DO NOTHING""",
                          (job, pos, n, action, status, encode(item), now)).rowcount
    if not inserted or status != "submitted":
        return
    selected = item["payload"].get("selected_attempt", n)
    if selected != n and (action != "accept" or selected > n or not db.execute(
            "SELECT 1 FROM attempts WHERE job_id=? AND position=? AND attempt=?", (job, pos, selected)).fetchone()):
        raise ValueError("Unknown historical selection")
    new = {"position": pos, "attempt": n + 1 if action == "retry" else selected}
    _segment(db, job, new, {"retry": "pending", "manual": "manual", "accept": "accepted"}[action])


class ReportStore:
    def __init__(self, path=DEFAULT_DB):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    def ingest(self, report):
        if not isinstance(report, dict) or not isinstance(report.get("job_id"), str) or not report["job_id"]:
            raise ValueError("Expected a B scan, automatic audit or operator receipt with job_id")
        job = report["job_id"]
        digest = sha256(encode(report).encode()).hexdigest()
        now = datetime.now(timezone.utc).isoformat()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM imports WHERE digest=?", (digest,)).fetchone():
                return {"job_id": job, "imported": False}
            old = db.execute("SELECT * FROM jobs WHERE job_id=?", (job,)).fetchone()
            if (old and old["mode"] == "offline") or report.get("offline_snapshot"):
                if "payload" in report or report.get("receipts"):
                    raise ValueError("Offline snapshots cannot have review receipts")
            if "payload" in report:
                if not old:
                    raise ValueError("Import the original scan before the receipt")
                if report.get("base_url", old["base_url"]) != old["base_url"]:
                    raise ValueError("Receipt belongs to another service")
                _receipt(db, job, report, now)
                db.execute("UPDATE jobs SET updated_at=? WHERE job_id=?", (now, job))
            else:
                scans = report["rounds"] if "rounds" in report else [report]
                base = report["base_url"]
                if old and old["base_url"] != base:
                    raise ValueError("Same job_id on another service. Use a separate database.")
                offline = base == "offline://bundle" and report.get("offline_snapshot") is True
                if report.get("offline_snapshot") and not offline:
                    raise ValueError("Invalid offline service address")
                if not offline and (not isinstance(base, str) or not base.startswith(("http://", "https://"))):
                    raise ValueError("Invalid service address")
                mode = "offline" if offline else ("replay" if base == "http://testserver" else "live")
                state = report.get("job_state") or report.get("state") or "unknown"
                db.execute("""INSERT INTO jobs VALUES(?,?,?,?,?) ON CONFLICT(job_id) DO UPDATE SET
                    state=CASE WHEN jobs.state='completed' THEN jobs.state ELSE excluded.state END,
                    updated_at=excluded.updated_at""", (job, base, state, mode, now))
                for scan in scans:
                    if scan["job_id"] != job or scan["base_url"] != base:
                        raise ValueError("Mixed job or service in audit")
                    for row in scan["results"]:
                        _segment(db, job, row, "review")
                        for previous in row.get("history", []):
                            if previous["position"] != row["position"] or previous["attempt"] >= row["attempt"]:
                                raise ValueError("History does not match current candidate")
                            _measure(db, job, previous, history=True)
                        _measure(db, job, row)
                    for segment in scan.get("segment_states", []):
                        _segment(db, job, segment, segment["state"])
                for item in report.get("receipts", []):
                    _receipt(db, job, item, now)
                for segment in report.get("segments", []):
                    _segment(db, job, segment, segment["state"])
            counts = db.execute("""SELECT count(*) AS total,sum(state='accepted') AS accepted,
                sum(state='manual') AS manual FROM segments WHERE job_id=?""", (job,)).fetchone()
            if counts["total"] and counts["total"] == counts["accepted"] + counts["manual"]:
                db.execute("UPDATE jobs SET state=? WHERE job_id=? AND state NOT IN ('cancelled','failed')",
                           ("manual_review" if counts["manual"] else "completed", job))
            db.execute("INSERT INTO imports VALUES(?,?,?)", (digest, job, now))
        return {"job_id": job, "imported": True}

    def jobs(self, job_id=None, *, limit=50, offset=0):
        with self.connect() as db:
            rows = db.execute("""SELECT j.*,count(s.position) AS segment_count,
                count(CASE WHEN s.state='accepted' THEN 1 END) AS accepted_count,
                count(CASE WHEN s.state='manual' THEN 1 END) AS manual_count,
                (SELECT count(*) FROM attempts WHERE job_id=j.job_id) AS attempt_count,
                (SELECT count(*) FROM reviews WHERE job_id=j.job_id AND status='submitted'
                 AND action='retry') AS retry_count
                FROM jobs j LEFT JOIN segments s ON j.job_id=s.job_id
                WHERE (? IS NULL OR j.job_id=?) GROUP BY j.job_id
                ORDER BY j.updated_at DESC LIMIT ? OFFSET ?""", (job_id, job_id, limit, offset))
            return [dict(r) for r in rows]

    def segments(self, job, *, state=None, character_id=None, issue=None, limit=100, offset=0):
        sql = "FROM current_segments WHERE job_id=?"
        args = [job]
        for field, value in (("state", state), ("character_id", character_id), ("issue", issue)):
            if value is not None:
                sql += f" AND {field}=?"
                args.append(value)
        with self.connect() as db:
            count = db.execute("SELECT count(*) " + sql, args).fetchone()[0]
            rows = db.execute("""SELECT *, (SELECT json_extract(a.details,'$.quality.short_context.status')
                FROM attempts a WHERE a.job_id=current_segments.job_id AND a.position=current_segments.position
                AND a.attempt=current_segments.attempt) AS short_context_status """
                + sql + " ORDER BY position LIMIT ? OFFSET ?", [*args, limit, offset])
            return {"total": count, "items": [dict(r) for r in rows]}

    def history(self, job, pos):
        with self.connect() as db:
            segment = db.execute("SELECT * FROM current_segments WHERE job_id=? AND position=?", (job, pos)).fetchone()
            if not segment:
                return None
            rows = db.execute("SELECT details FROM attempts WHERE job_id=? AND position=? ORDER BY attempt", (job, pos))
            attempts = [json.loads(r[0]) for r in rows]
            receipts = db.execute("SELECT details,recorded_at FROM reviews WHERE job_id=? AND position=? ORDER BY id",
                                  (job, pos))
            return {"segment": dict(segment), "attempts": attempts,
                    "reviews": [{**json.loads(r[0]), "recorded_at": r[1]} for r in receipts]}
