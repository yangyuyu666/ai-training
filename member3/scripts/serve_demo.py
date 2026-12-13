"""Serve a read-only replay archive for the frontend without loading ML models."""
from pathlib import Path
import sys
import json

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from voice_quality.report_api import create_app
from voice_quality.report_store import ReportStore


def demo_app():
    db = ROOT / ".quality/demo.sqlite3"
    ReportStore(db).ingest(json.loads((ROOT / "reports/auto_review.json").read_text(encoding="utf-8")))
    return create_app(db, origins=["http://localhost:5173", "http://127.0.0.1:5173"])


if __name__ == "__main__":
    uvicorn.run(demo_app(), host="127.0.0.1", port=8002)
