"""Run A's two snapshots with real B synthesis and simulated review, in an isolated queue."""

import argparse
import io
import json
import os
import time
import wave
from pathlib import Path
from tempfile import mkdtemp

from fastapi.testclient import TestClient


ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT.parent / "member1" / "demo"


def read(name):
    return json.loads((DEMO / name).read_text(encoding="utf-8-sig"))


def review(client, route, version, changed):
    deadline = time.monotonic() + 3600
    while time.monotonic() < deadline:
        job = client.get(route).raise_for_status().json()
        if job["state"] == "completed":
            return job
        if job["state"] in {"failed", "manual_review", "cancelled"}:
            raise RuntimeError(job["error"] or job["state"])
        for segment in job["segments"]:
            if segment["state"] != "review":
                continue
            pos, attempt = segment["position"], segment["attempt"]
            candidate = segment["candidates"][-1]
            audio = client.get(candidate["url"]).raise_for_status().content
            with wave.open(io.BytesIO(audio)) as source:
                assert source.getparams()[:3] == (1, 2, 24000) and source.getnframes() > 0
            decision = {"action": "accept", "reason": "simulated review"}
            if (version, pos, attempt) == (1, changed, 0):
                decision.update(action="retry", speed=0.9)
            client.post(f"{route}/segments/{pos}/review/{attempt}", json=decision).raise_for_status()
        time.sleep(0.5)
    raise TimeoutError(route)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run A's two snapshots with real B synthesis.")
    parser.add_argument(
        "--bind",
        action="append",
        default=[],
        metavar="CHARACTER_ID=VOICE_ID",
        help="Override a character's voice_id from member1/demo/scene.json",
    )
    args = parser.parse_args(argv)
    scene = read("scene.json")
    voices = {r["character_id"]: r["voice_id"] for r in scene["roles"]}
    for item in args.bind:
        character_id, sep, voice_id = item.partition("=")
        if not sep or not character_id or not voice_id:
            parser.error(f"Invalid --bind value: {item}")
        voices[character_id] = voice_id
    changed = scene["changed_position"]
    base = ROOT / "voice-data"
    base.mkdir(exist_ok=True)
    output = Path(mkdtemp(prefix="scene-", dir=base))
    print(output, flush=True)
    os.environ["VOICE_BACKEND_DATA"] = str(output)
    from .service import app

    with TestClient(app) as client:
        for role, voice in voices.items():
            route = f"/projects/{scene['project_id']}/bindings/{role}"
            client.put(route, json={"voice_id": voice}).raise_for_status()
            client.get(f"/voices/{voice}/preview").raise_for_status()
        for version in (1, 2):
            payload = read(f"job-v{version}.json")
            assert payload["require_review"] and payload["script_version"] == version
            response = client.post("/jobs", json=payload).raise_for_status()
            assert response.status_code == 202
            assert client.post("/jobs", json=payload).json() == response.json()
            route = "/jobs/" + response.json()["job_id"]
            job = review(client, route, version, changed)
            (output / f"v{version}.json").write_text(
                json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
            for pos, (src, row) in enumerate(zip(payload["segments"], job["segments"], strict=True)):
                assert row["position"] == pos
                retry = version == 1 and pos == changed
                assert len(row["candidates"]) == 1 + int(retry)
                assert row["attempt"] == int(retry)
                for attempt, item in enumerate(row["candidates"]):
                    assert all(item[k] == src[k] for k in ("segment_id", "character_id", "text", "intensity"))
                    assert item["voice_id"] == voices[src["character_id"]]
                    assert item["script_version"] == version
                    assert item["instruction"] == src["delivery"]["instruction"]
                    assert item["speed"] == (0.9 if attempt else 1.0)
                    assert item["cache_hit"] == (version == 2 and pos != changed)
                    client.get(item["url"]).raise_for_status()
            for fmt in ("wav", "mp3"):
                audio = client.get(f"{route}/export/{fmt}").raise_for_status().content
                assert len(audio) > 100
                (output / f"v{version}.{fmt}").write_bytes(audio)
            print(version, job["metrics"], flush=True)


if __name__ == "__main__":
    main()
