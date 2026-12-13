"""Read-only FastAPI endpoints for member D. No synthesis or inference on reads."""
from hashlib import sha256
import re
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, HTTPException, Path, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, Response

from .report_store import AUDIO_DIR, DEFAULT_DB, ReportStore

PREFIX = "/api/quality/jobs"


def metrics(row):
    quality = row.get("quality", {})
    identity = quality.get("identity", {})
    content = quality.get("content_check", {})
    return {"attempt": row["attempt"], "audio_url": row.get("audio_url"),
            "issue": row.get("decision", {}).get("issue"),
            "self_similarity": identity.get("self_similarity"), "margin": identity.get("margin"),
            "cer": content.get("cer"), "transcript": content.get("transcript"),
            "diagnostic_only": content.get("diagnostic_only", False),
            "identity_status": identity.get("status"),
            "short_context": quality.get("short_context"),
            "differences": content.get("differences"), "error": row.get("error")}


def compare(history, before=0, after=None):
    rows = {r["attempt"]: r for r in history["attempts"]}
    after = max(rows, default=-1) if after is None else after
    if before not in rows or after not in rows:
        raise HTTPException(404, "Candidate not found")
    if after <= before:
        raise HTTPException(422, "Choose a later attempt for the second recording")
    left, right = metrics(rows[before]), metrics(rows[after])
    delta = {k: None if left[k] is None or right[k] is None else right[k] - left[k]
             for k in ("self_similarity", "margin", "cer")}
    return {"segment": history["segment"], "before": left, "after": right, "delta": delta,
            "reviews": [r for r in history["reviews"] if before <= r["attempt"] < after]}


def create_app(db_path=DEFAULT_DB, *, origins=None, audio_dir=AUDIO_DIR):
    store = ReportStore(db_path)
    app = FastAPI(title="韵诵千言 · C 质检报告查询", version="1.0",
                  description="只读查询。position 和 attempt 从 0 开始。CER 和余弦相似度均返回原始数值。")
    if origins:
        app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET"])

    @app.get("/", include_in_schema=False)
    @app.get("/workbench", response_class=HTMLResponse, summary="打开 C10 质检工作台")
    def workbench():
        from .workbench import page
        return HTMLResponse(page(), headers={"Cache-Control": "no-store"})

    @app.get("/api/quality/workbench", summary="查询工作台中的项目与任务")
    def workbench_catalog():
        from .workbench import catalog
        return {"jobs": catalog(store)}

    @app.get("/api/quality/workbench/jobs/{job_id}", summary="汇总单个任务的候选和回执")
    def workbench_job(job_id: str):
        from .workbench import detail
        result = detail(store, job_id, audio_dir)
        if result is None:
            raise HTTPException(404, "Job not found")
        return result

    @app.get("/health", summary="检查数据库连接")
    def health():
        with store.connect() as db:
            return {"status": "ok", "jobs": db.execute("SELECT count(*) FROM jobs").fetchone()[0]}

    @app.get(PREFIX, summary="列出任务及审核计数，最近入库的在前")
    def jobs(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
        return {"items": store.jobs(limit=limit, offset=offset), "limit": limit, "offset": offset}

    @app.get("/api/quality/projects/{project_id}/characters/{character_id}/drift",
             summary="按章节查看角色声纹变化及待复核片段")
    def drift(project_id: str, character_id: str):
        from .drift import timeline
        result = timeline(store, project_id, character_id)
        if not result["chapters"]:
            raise HTTPException(404, "No indexed chapters for this character")
        return result

    @app.get(PREFIX + "/{job_id}", summary="查询任务、通过数、人工复核数和重试数")
    def job(job_id: str):
        records = store.jobs(job_id)
        if not records:
            raise HTTPException(404, "Job not found")
        return records[0]

    @app.get(PREFIX + "/{job_id}/segments", summary="按状态、角色和问题筛选当前片段")
    def segments(job_id: str, state: str | None = None, character_id: str | None = None,
                 issue: str | None = None, limit: int = Query(100, ge=1, le=500),
                 offset: int = Query(0, ge=0)):
        job(job_id)
        return store.segments(job_id, state=state, character_id=character_id,
                              issue=issue, limit=limit, offset=offset)

    segment_path = PREFIX + "/{job_id}/segments/{position}"

    @app.get(segment_path, summary="查询片段全部候选、逐字差异及审核历史")
    def history(job_id: str, position: int = Path(ge=0)):
        entry = job(job_id)
        result = store.history(job_id, position)
        if not result:
            raise HTTPException(404, "Segment not found")
        for row in result["attempts"]:
            row["audio_url"] = None
            if not row.get("audio_sha256"):
                continue
            target = f"/{quote(job_id, safe='')}/segments/{position}/candidates/{row['attempt']}"
            if entry["mode"] in ("replay", "offline"):
                if cached_wav(row) is not None:
                    row["audio_url"] = PREFIX + target + "/audio"
            elif urlsplit(entry["base_url"]).scheme in ("http", "https"):
                row["audio_url"] = entry["base_url"].rstrip("/") + "/jobs" + target
        return result

    def cached_wav(row):
        digest = row.get("audio_sha256") or ""
        if re.fullmatch("[0-9a-f]{64}", digest):
            path = audio_dir / (digest + ".wav")
            if path.is_file() and not path.is_symlink():
                return path
        return None

    @app.get(segment_path + "/candidates/{attempt}/audio", summary="播放隔离演练的本地 WAV",
             response_class=Response, responses={200: {"content": {"audio/wav": {}}}})
    def replay_audio(job_id: str, position: int = Path(ge=0), attempt: int = Path(ge=0, le=2)):
        record = store.history(job_id, position)
        if record and job(job_id)["mode"] in ("replay", "offline"):
            for row in record["attempts"]:
                if row["attempt"] == attempt and (path := cached_wav(row)):
                    data = path.read_bytes()
                    if sha256(data).hexdigest() != row["audio_sha256"]:
                        raise HTTPException(409, "Replay audio hash mismatch")
                    return Response(data, media_type="audio/wav")
        raise HTTPException(404, "Replay audio unavailable")

    @app.get(segment_path + "/compare", summary="对比前后候选，差值为后版减前版")
    def comparison(job_id: str, position: int = Path(ge=0), before: int = Query(0, ge=0, le=2),
                   after: int | None = Query(None, ge=0, le=2)):
        return compare(history(job_id, position), before, after)

    return app
