"""Build an offline C10 report. No remote audio downloads."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from voice_quality.workbench import demo_snapshot, page, snapshot
from voice_quality.report_store import ReportStore


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true")
    source.add_argument("--voices", action="store_true", help="Export only the offline listening library")
    source.add_argument("--casting", action="store_true", help="Open directly in the role casting view")
    source.add_argument("--db", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not args.output:
        name = "角色音色试听.html" if args.voices else "韵诵千言_C10质检工作台.html"
        if args.casting:
            name = "智能选声.html"
        args.output = ROOT / "reports/live/C10" / name
    if args.output.suffix.lower() != ".html" or (args.db and not args.db.is_file()):
        parser.error("Expected an HTML output and an existing database")
    if args.db:
        payload = snapshot(ReportStore(args.db))
    else:
        from voice_quality.auditions import build_library
        from voice_quality.casting import attach_casting
        library = build_library()
        attach_casting(library, ROOT)
        if args.voices or args.casting:
            payload = dict(**library, jobs=[], listenOnly=True, castFirst=args.casting)
        else:
            payload = demo_snapshot()
            payload["voices"] = library["voices"]
            payload["casting"] = library["casting"]
            payload["audio"].update(library["audio"])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(page(payload), encoding="utf8")
    print(len(payload["jobs"]), "jobs,", len(payload["audio"]), "unique audio tracks")


if __name__ == "__main__":
    main()
