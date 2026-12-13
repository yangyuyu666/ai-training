"""Run with python -m voice_quality from member3."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
from pathlib import Path
import sys
from uuid import uuid4

import httpx

from .audio import read_audio
from .report_store import DEFAULT_DB, ReportStore
from .scoring import Thresholds, cosine_similarity


def write_json(path: str | Path, data: dict) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + "." + uuid4().hex + ".tmp")
    try:
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="CAM++ speaker quality tools and B review client.")
    commands = parser.add_subparsers(dest="command", required=True)
    archive = commands.add_parser("report-import", help="Import existing B scans, audits or review receipts.")
    archive.add_argument("files", nargs="+")
    index = commands.add_parser("chapter-index", help="Index selected recordings for local speaker drift checks.")
    index.add_argument("job_id")
    index.add_argument("--ordinal", type=int, required=True, help="One-based chapter order in the book")
    index.add_argument("--project-id")
    index.add_argument("--chapter-id")
    index.add_argument("--audio-dir", type=Path, help="Directory of SHA-256 named WAVs")
    index.add_argument("--base-url", help="Explicitly fetch missing WAVs from this original B service")
    drift = commands.add_parser("chapter-drift", help="Inspect one role in chapter order without inference.")
    drift.add_argument("project_id")
    drift.add_argument("character_id")
    drift.add_argument("--output", type=Path)
    serve = commands.add_parser("serve-reports", help="Start the read-only C quality API.")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8002)
    serve.add_argument("--origin", action="append", help="Allow a frontend origin. Repeat for multiple origins.")
    inspect = commands.add_parser("inspect", help="Check an audio file without loading CAM++.")
    inspect.add_argument("audio")
    content = commands.add_parser("content", help="Transcribe Mandarin speech locally and compare with the script.")
    content.add_argument("audio")
    content.add_argument("--text", required=True)
    content.add_argument("--threads", type=int, default=2)
    compare = commands.add_parser("compare", help="Measure cosine similarity between two recordings.")
    compare.add_argument("reference")
    compare.add_argument("candidate")
    evaluate = commands.add_parser("evaluate", help="Produce a per-character report from a JSON request.")
    evaluate.add_argument("request", help="Audio paths are relative to this JSON file.")
    scan = commands.add_parser("b-scan", help="Read B's review candidates without writing decisions.")
    scan.add_argument("job_id")
    auto = commands.add_parser("b-auto", allow_abbrev=False, help="Preview one job or run a bounded review loop.")
    auto.add_argument("job_id")
    auto.add_argument("--submit", action="store_true", help="Send decisions to B and poll until settled.")
    auto.add_argument("--poll-seconds", type=float, default=3)
    auto.add_argument("--timeout-seconds", type=float, default=900)
    auto.add_argument("--max-retries", type=int, choices=(0, 1, 2), default=2)
    auto.add_argument("--output", required=True, help="Write a checkpoint and the full audit report.")
    review = commands.add_parser("b-review", allow_abbrev=False, help="Preview a human decision. Only --submit sends it.")
    review.add_argument("report")
    review.add_argument("--position", type=int, required=True)
    review.add_argument("--attempt", type=int, required=True)
    review.add_argument("--action", choices=("accept", "retry", "manual"), required=True)
    review.add_argument("--reason", required=True)
    review.add_argument("--submit", action="store_true")
    review.add_argument("--selected-attempt", type=int, help="Accept a previously evaluated candidate.")
    tweaks = review.add_mutually_exclusive_group()
    tweaks.add_argument("--speed", type=float)
    tweaks.add_argument("--instruction")
    tweaks.add_argument("--synthesis-text")
    for command in (scan, review, auto):
        command.add_argument("--base-url", default="http://127.0.0.1:8001")
    for command in (scan, review, auto, serve, archive, index, drift):
        command.add_argument("--db", type=Path, default=DEFAULT_DB, help="SQLite report archive")
    for command in (evaluate, scan):
        command.add_argument("--asr", action="store_true", help="Run local SenseVoice content checks.")
    for command in (evaluate, scan, auto):
        command.add_argument("--threshold-file", type=Path, help="Load an experimental calibration for preview only.")
        command.add_argument("--self-min", type=float)
        command.add_argument("--margin-min", type=float)
    evaluate.add_argument("--retries-completed", type=int, default=0)
    for command in (inspect, compare, evaluate, scan, review, content):
        command.add_argument("--output", help="Optional JSON report path.")
    for command in (compare, evaluate, scan, auto):
        command.add_argument("--model-path")
        command.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
        command.add_argument("--threads", type=int, default=2)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "chapter-drift":
            from .drift import timeline
            result = timeline(ReportStore(args.db), args.project_id, args.character_id)
            if not result["chapters"]:
                raise ValueError("No indexed chapters for this character")
            if args.output:
                if args.output.resolve() == args.db.resolve():
                    raise ValueError("Choose a JSON output separate from the archive")
                write_json(args.output, result)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.command == "chapter-index":
            from contextlib import nullcontext
            from .drift import index_chapter
            from .embedder import CampPlusEmbedder
            from .report_store import AUDIO_DIR
            with (httpx.Client(base_url=args.base_url, timeout=30, trust_env=False)
                  if args.base_url else nullcontext()) as client:
                result = index_chapter(ReportStore(args.db), args.job_id, args.ordinal, CampPlusEmbedder(),
                                       chapter_id=args.chapter_id, project_id=args.project_id,
                                       audio_dir=args.audio_dir or AUDIO_DIR, client=client)
            print(json.dumps(result, ensure_ascii=False))
            return 0
        if args.command == "serve-reports":
            import uvicorn
            from .drift import timeline  # Load numeric dependencies before starting HTTP worker threads.
            from .report_api import create_app
            uvicorn.run(create_app(args.db, origins=args.origin), host=args.host, port=args.port)
            return 0
        if args.command == "report-import":
            store = ReportStore(args.db)
            for file in args.files:
                print(json.dumps(store.ingest(json.loads(Path(file).read_text(encoding="utf-8-sig")))))
            return 0
        if args.command in ("b-scan", "b-auto", "b-review"):
            store = ReportStore(args.db)
        if args.command in ("evaluate", "b-scan", "b-auto"):
            if (args.self_min is None) != (args.margin_min is None):
                raise ValueError("Specify both --self-min and --margin-min, or neither.")
            thresholds = Thresholds(args.self_min, args.margin_min) if args.self_min is not None else None
            if args.threshold_file and (thresholds or getattr(args, "submit", False)):
                raise ValueError("Experimental calibration is preview-only. Do not combine it with --submit or numeric thresholds.")
        recognizer = None
        if args.command in ("content", "b-auto") or getattr(args, "asr", False):
            from .sensevoice import SenseVoice
            recognizer = SenseVoice(args.threads)
        if args.command == "content":
            from .content import check_content
            waveform, info = read_audio(args.audio)
            result = check_content(args.text, waveform, info, recognizer)
        elif args.command == "inspect":
            _, info = read_audio(args.audio)
            result = info.to_dict()
        elif args.command == "b-review":
            from .b_review import review_one
            scan = json.loads(Path(args.report).read_text(encoding="utf-8-sig"))
            if args.output and Path(args.output).resolve() == Path(args.report).resolve():
                raise ValueError("Save the receipt separately from the original scan.")
            if args.submit:
                store.ingest(scan)
            with httpx.Client(base_url=args.base_url, timeout=30, trust_env=False) as client:
                result = review_one(client, scan, args.position, args.attempt, args.action,
                                    args.reason, submit=args.submit, speed=args.speed,
                                    instruction=args.instruction, synthesis_text=args.synthesis_text,
                                    selected_attempt=args.selected_attempt)
        else:
            from .embedder import CampPlusEmbedder
            options = {"device": args.device, "threads": args.threads}
            if args.model_path:
                options["model_path"] = args.model_path
            embedder = CampPlusEmbedder(**options)
            if getattr(args, "threshold_file", None):
                from .calibration import load_preview
                thresholds = load_preview(json.loads(args.threshold_file.read_text(encoding="utf-8-sig")),
                                          embedder.metadata)
            if args.command == "b-auto":
                from .automation import run_reviews
                with httpx.Client(base_url=args.base_url, timeout=30, trust_env=False) as client:
                    result = run_reviews(client, args.job_id, embedder, recognizer, thresholds,
                                         submit=args.submit, poll_seconds=args.poll_seconds,
                                         timeout_seconds=args.timeout_seconds, max_retries=args.max_retries,
                                         checkpoint=lambda data: write_json(args.output, data))
            elif args.command == "b-scan":
                from .b_review import scan_job
                with httpx.Client(base_url=args.base_url, timeout=30, trust_env=False) as client:
                    result = scan_job(client, args.job_id, embedder, thresholds, recognizer=recognizer,
                                      include_history=True)
            elif args.command == "compare":
                first, first_info, cached_first = embedder.embed(args.reference)
                second, second_info, cached_second = embedder.embed(args.candidate)
                result = {
                    "schema_version": "0.1",
                    "status": "measured_only",
                    "cosine_similarity": cosine_similarity(first, second),
                    "reference": first_info.to_dict(), "candidate": second_info.to_dict(),
                    "same_file": Path(args.reference).resolve() == Path(args.candidate).resolve(),
                    "cache_hits": [cached_first, cached_second], "model": embedder.metadata,
                }
            else:
                from .evaluator import evaluate_segment
                request_path = Path(args.request).resolve()
                request = json.loads(request_path.read_text(encoding="utf-8"))
                references = request["references"]
                if not isinstance(references, dict) or any(not isinstance(paths, list) for paths in references.values()):
                    raise ValueError("references must map character IDs to lists of audio paths.")
                result = evaluate_segment(
                    audio_path=request_path.parent / request["audio_path"],
                    character_id=request["character_id"],
                    references={name: [request_path.parent / p for p in paths] for name, paths in references.items()},
                    embedder=embedder, segment_id=request.get("segment_id", ""),
                    expected_text=request.get("expected_text"),
                    voice_profile_version=request.get("voice_profile_version"),
                    thresholds=thresholds, retries_completed=args.retries_completed, recognizer=recognizer,
                )
        if args.output:
            write_json(args.output, result)
        if args.command in ("b-scan", "b-auto") or (args.command == "b-review" and args.submit):
            store.ingest(result)
        display = result if args.command != "b-auto" else {
            k: v for k, v in result.items() if k != "rounds"}
        print(json.dumps(display, ensure_ascii=False, indent=2, allow_nan=False))
        if result.get("status") == "conflict":
            return 3
        if args.command == "b-auto" and result["status"] not in ("preview", "completed", "manual_review"):
            return 2
        if result.get("content_check", result).get("status") == "asr_error":
            return 2
        if args.command == "b-scan" and any(
            row.get("quality", {}).get("content_check", {}).get("status") == "asr_error"
            for row in result["results"]
        ):
            return 2
        if args.command == "b-scan" and (result.get("reference_errors") or any("error" in r for r in result["results"])):
            return 2
        return 0
    except (OSError, ValueError, KeyError, RuntimeError, ImportError, httpx.HTTPError, sqlite3.Error) as exc:
        print(json.dumps({"status": "error", "error_type": type(exc).__name__, "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
