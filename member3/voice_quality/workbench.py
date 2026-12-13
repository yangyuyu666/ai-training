"""Read-only C10 view models shared by the report server and offline exporter."""
from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.parse import quote, urlsplit

from .report_store import AUDIO_DIR, ReportStore

ASSETS = Path(__file__).with_name("workbench")
ROOT = ASSETS.parents[1]


def pick(data, keys):
    return {key: data[key] for key in keys.split() if key in data}


def catalog(store):
    with store.connect() as db:
        rows = db.execute("""SELECT j.job_id,j.mode,j.state,p.project_id,p.chapter_id,p.ordinal,p.script_version,
            (SELECT count(*) FROM segments s WHERE s.job_id=j.job_id) AS segment_count,
            (SELECT count(*) FROM attempts a WHERE a.job_id=j.job_id AND a.audio_hash IS NOT NULL) AS candidate_count,
            (SELECT count(*) FROM current_segments s WHERE s.job_id=j.job_id AND (s.state='manual' OR
             (s.state!='accepted' AND (s.suggestion IN ('manual','retry') OR s.error IS NOT NULL)))) AS attention_count,
            (SELECT count(*) FROM reviews r WHERE r.job_id=j.job_id AND r.action='retry'
             AND r.status='submitted') AS retry_count,
            (SELECT a.details FROM attempts a WHERE a.job_id=j.job_id AND a.character_id IS NOT NULL
             ORDER BY a.position,a.attempt LIMIT 1) AS sample
            FROM jobs j LEFT JOIN chapter_profiles p USING(job_id)
            ORDER BY j.updated_at DESC, j.job_id""").fetchall()
    jobs = []
    for row in rows:
        record = dict(row)
        candidate = json.loads(record.pop("sample") or "{}").get("candidate", {})
        for field in ("project_id", "chapter_id", "script_version"):
            if record[field] is None:
                record[field] = candidate.get(field)
        key = record["project_id"]
        record["group"] = str(key) if key else "unassigned-" + record["mode"]
        record["name"] = ("项目 " + str(key)[:10]) if key else "未分组任务"
        record["title"] = ((f'第 {record["ordinal"]} 章 · ' if record["ordinal"] else "")
                           + (f'V{record["script_version"]} · ' if record.get("script_version") is not None else "")
                           + record["job_id"][:10])
        if key == "aishell3-c9-demo" and record["mode"] == "offline":
            record.update(experiment=True, name="跨章声纹实验", title=f'第 {record["ordinal"]} 章')
        jobs.append(record)
    return jobs


def _audio(job, row, audio_dir):
    digest = row.get("audio_sha256", "")
    if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        return None
    route = f"/{quote(job['job_id'], safe='')}/segments/{row['position']}/candidates/{row['attempt']}"
    if job["mode"] in ("offline", "replay"):
        path = audio_dir / (digest + ".wav")
        if path.is_file() and not path.is_symlink():
            return "/api/quality/jobs" + route + "/audio"
    else:
        base = urlsplit(job["base_url"])
        if base.scheme in ("http", "https") and base.hostname and not base.username and not base.password:
            return job["base_url"].rstrip("/") + "/jobs" + route
    return None


def _take(job, row, audio_dir):
    q = row.get("quality", {})
    c = row.get("candidate", {})
    content = q.get("content_check", {})
    context = q.get("short_context", {})
    return dict(
        attempt=row["attempt"], hash=row.get("audio_sha256"), url=_audio(job, row, audio_dir),
        error=bool(row.get("error")), candidate=pick(c, "text synthesis_text role speed instruction emotion cache_hit voice_id"),
        duration=q.get("audio", {}).get("duration_seconds"), active=q.get("audio", {}).get("energy_active_seconds"),
        identity=pick(q.get("identity", {}), "status self_similarity margin reference_scores thresholds strongest_other_character_id"),
        content=pick(content, "status cer diagnostic_only transcript normalized_expected normalized_transcript differences"),
        context=pick(context, "status pooled_similarity pooled_margin diagnostic_only"),
        anchors=len(context.get("anchors", [])),
        issue=row.get("decision", {}).get("issue"), stop=row.get("decision", {}).get("stop_reason"),
        suggestion=pick(row.get("suggestion", {}), "action reason instruction speed synthesis_text"))


def detail(store, job_id, audio_dir=AUDIO_DIR):
    with store.connect() as db:
        db.execute("BEGIN")
        job = db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if job is None:
            return None
        segments = {r["position"]: dict(**dict(r), takes=[], reviews=[]) for r in db.execute(
            "SELECT position,state,attempt FROM segments WHERE job_id=? ORDER BY position", (job_id,))}
        for r in db.execute("SELECT * FROM attempts WHERE job_id=? ORDER BY position,attempt", (job_id,)):
            row = json.loads(r["details"])
            s = segments[r["position"]]
            if r["character_id"]:
                s.update(role=r["character_id"], segment_id=r["segment_id"])
            take = _take(job, row, audio_dir)
            if job["mode"] == "offline" and row.get("candidate", {}).get("project_id") == "aishell3-c9-demo":
                take["candidate"].update(text="独立录音 " + str(s["position"] + 1), role="主角")
            s["takes"].append(take)
        for r in db.execute("SELECT details FROM reviews WHERE job_id=? ORDER BY id", (job_id,)):
            item = json.loads(r[0])
            segments[item["position"]]["reviews"].append(dict(
                **pick(item, "attempt status source"),
                **pick(item["payload"], "action reason speed instruction selected_attempt synthesis_text")))
    return dict(job_id=job_id, segments=list(segments.values()))


def page(payload=None):
    # Keep uploaded text in a non-executable JSON element, including when it contains HTML.
    encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    template = (ASSETS / "index.html").read_text(encoding="utf-8")
    casting = (ASSETS / "casting.js").read_text(encoding="utf-8") if payload and payload.get("casting") else ""
    return (template.replace("/*STYLE*/", (ASSETS / "style.css").read_text(encoding="utf-8"))
            .replace("/*APP*/", casting + "\n" + (ASSETS / "app.js").read_text(encoding="utf-8")).replace("/*DATA*/", encoded))


def snapshot(store, *, audio_dir=AUDIO_DIR):
    from .drift import timeline
    result = dict(jobs=catalog(store), data={}, drift={}, audio={})
    for job in result["jobs"]:
        job_id = job["job_id"]
        data = detail(store, job_id, audio_dir)
        result["data"][job_id] = data
        for s in data["segments"]:
            role = s.get("role")
            if role and job["ordinal"]:
                project = job["project_id"]
                roles = result["drift"].setdefault(project, {})
                if role not in roles:
                    roles[role] = timeline(store, project, role)["chapters"]
            for take in s["takes"]:
                url = take.pop("url", None)
                key = take["hash"]
                if not url or not url.startswith("/api/") or key in result["audio"]:
                    continue
                raw = (audio_dir / (key + ".wav")).read_bytes()
                if sha256(raw).hexdigest() != key:
                    raise ValueError("WAV hash mismatch: " + key)
                result["audio"][key] = b64encode(raw).decode("ascii")
    return result


def demo_snapshot():
    result = dict(jobs=[], data={}, drift={}, audio={}, roles={})
    for source, name in [("chidao-c9", "迟到"), ("chidao-replay", "迟到 · 重试演练"),
                         ("demo", "四角色演练"), ("drift-demo", "跨章声纹实验")]:
        path = ROOT / ".quality" / (source + ".sqlite3")
        if not path.is_file():
            raise FileNotFoundError(path)
        bundle = snapshot(ReportStore(path))
        if result["data"].keys() & bundle["data"].keys():
            raise ValueError("Duplicate demo job IDs")
        for key in ("data", "drift", "audio"):
            result[key].update(bundle[key])
        result["roles"][source] = {}
        for j in bundle["jobs"]:
            j.update(group=source, name=name)
            data = result["data"][j["job_id"]]
            if source.startswith("chidao"):
                version = j["script_version"]
                j["title"] = {1: "第一版 · 降速对照", 2: "第二版 · 重音调整",
                              "test-repeat": "重复朗读测试"}.get(version, str(version))
            elif source == "demo":
                j["title"] = "漏读、重复与串角"
            else:
                j.update(title=f'第 {j["ordinal"]} 章', experiment=True)
            for s in data["segments"]:
                role = s.get("role")
                if not role:
                    continue
                if source == "chidao-c9":
                    result["roles"][source][role] = s["takes"][0]["candidate"]["role"]
                elif source == "demo":
                    result["roles"][source][role] = "角色" + str(int(role.split("_")[-1]))
                elif source == "drift-demo":
                    result["roles"][source].update(lead="主角", SSB0080="对照声 A", SSB0193="对照声 B")
        result["jobs"].extend(sorted(bundle["jobs"], key=lambda j: (
            j["ordinal"] or 0, 0 if j["script_version"] == "test-repeat" else 1, str(j["script_version"]))))
    result["roles"]["chidao-replay"] = result["roles"]["chidao-c9"]
    # The C8 check may have been produced later than the archived A/B bundle.
    # Add only the local diagnostic fields, never replace suggestions or receipts.
    check = ROOT / "reports/live/chidao-c8/check.json"
    if check.exists():
        for row in json.loads(check.read_text(encoding="utf8"))["records"]:
            for segment in result["data"].get(row["job_id"], {}).get("segments", []):
                if segment["position"] != row["position"]:
                    continue
                for take in segment["takes"]:
                    if take["attempt"] == row["attempt"] and take["hash"] == row["audio_sha256"]:
                        ctx = row["quality"]["short_context"]
                        take["context"] = pick(ctx, "status pooled_similarity pooled_margin diagnostic_only")
                        take["anchors"] = len(ctx.get("anchors", []))
    return result
