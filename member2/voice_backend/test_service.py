"""Exercise the B lifecycle independently of GPU and external A/C services."""

import os
import tempfile
import time
import unittest
import wave
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from . import service


class FixtureSynthesizer:
    def __init__(self, profiles, model_dir):
        self.profiles = profiles

    def synthesize_segment(self, segment, output_dir, *, speed):
        output_dir.mkdir(parents=True)
        output = output_dir / f"{segment['segment_id']}.wav"
        with wave.open(str(output), "wb") as wav:
            wav.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
            wav.writeframes(b"\x00\x10\x00\xf0" * 1200)
        return {**segment, "audio_path": str(output), "elapsed_seconds": 1.0,
                "duration_seconds": 1.76, "peak_cuda_mib": None}


class JobLifecycleTest(unittest.TestCase):
    def test_example_voice_labels_and_previews(self):
        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(service, "DATA", Path(temporary)), \
             patch.object(service, "PROFILES", Path(__file__).with_name("profiles.example.json")), \
             TestClient(service.app) as client:
            labels = {v["voice_id"]: v["gender"] for v in client.get("/voices").json()}
            self.assertEqual(labels["aishell_ssb0863"], "male")
            self.assertIsNone(labels["narrator"])
            for code in ("0794", "0080", "1607", "0470", "0822", "1593"):
                voice = "aishell_ssb" + code
                self.assertEqual(labels[voice], "female")
                wav = client.get(f"/voices/{voice}/preview").raise_for_status().content
                self.assertEqual(wav[:4], b"RIFF")
            entries = {v["voice_id"]: v for v in client.get("/voices").json()}
            for vid, expected_gender in (
                ("v01", "female"), ("v02", "male"), ("v03", "male"), ("v04", "male"), ("v05", "female"),
                ("v06", "male"), ("v07", "male"), ("v08", "male"), ("v09", "male"), ("v10", "male"),
            ):
                self.assertEqual(entries[vid]["gender"], expected_gender)
                self.assertTrue(entries[vid].get("label"))
                wav = client.get(f"/voices/{vid}/preview").raise_for_status().content
                self.assertEqual(wav[:4], b"RIFF")
                client.put(f"/projects/any_script/bindings/role_{vid}", json={"voice_id": vid}).raise_for_status()
            self.assertIsNone(service.app.state.inference.pid)

    def test_child_only_runs_for_cache_misses_and_restarts_for_retry(self):
        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(service, "DATA", Path(temporary)), \
             patch.object(service, "SegmentSynthesizer", FixtureSynthesizer), \
             patch.dict(os.environ, VOICE_BACKEND_IDLE_SECONDS="1"), \
             TestClient(service.app) as client:
            def pid():
                return client.get("/health").json()["inference_pid"]

            def wait_until(predicate):
                limit = time.monotonic() + 30
                while not predicate():
                    if time.monotonic() >= limit:
                        self.fail("Inference state did not change")
                    time.sleep(0.05)

            client.get("/voices/narrator/preview").raise_for_status()
            client.put("/projects/demo/bindings/n", json={"voice_id": "narrator"}).raise_for_status()
            self.assertIsNone(pid())
            payload = {"project_id": "demo", "script_version": 1, "segments": [
                {"segment_id": "a", "character_id": "n", "text": "你好。"}]}
            route = "/jobs/" + client.post("/jobs", json=payload).raise_for_status().json()["job_id"]
            wait_until(lambda: client.get(route).json()["state"] == "awaiting_review")
            first = pid()
            self.assertIsNotNone(first)
            wait_until(lambda: pid() is None)
            client.get(route + "/segments/0/candidates/0").raise_for_status()
            payload["script_version"] = 2
            cached = "/jobs/" + client.post("/jobs", json=payload).raise_for_status().json()["job_id"]
            wait_until(lambda: client.get(cached).json()["metrics"]["cache_hits"] == 1)
            self.assertIsNone(pid())
            client.post(route + "/segments/0/review/0", json={"action": "retry", "speed": 0.9}).raise_for_status()
            wait_until(lambda: client.get(route).json()["state"] == "awaiting_review")
            self.assertIsNotNone(pid())
            self.assertNotEqual(first, pid())
            self.assertEqual(len(client.get(route).json()["segments"][0]["candidates"]), 2)
        self.assertIsNone(service.app.state.inference.pid)

    def test_voice_binding_survives_restart_and_version_change_invalidates_cache(self):
        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(service, "DATA", Path(temporary)), patch.object(service, "_worker"):
            payload = {"project_id": "book", "script_version": 1, "require_review": False,
                       "segments": [{"segment_id": "line", "character_id": "r", "text": "早。"}]}
            with TestClient(service.app) as client:
                client.put("/projects/book/bindings/r", json={"voice_id": "narrator"}).raise_for_status()
                first = client.post("/jobs", json=payload).json()["job_id"]
                service._run_one(FixtureSynthesizer(service.app.state.profiles, service.MODEL))
                profile = service.app.state.profiles["narrator"]
            edited = replace(profile, transcript=profile.transcript + "。")
            with self.assertRaises(ValueError):
                service._store_voice_profiles({"narrator": edited})
            updated = {"narrator": replace(edited, version=profile.version + 1)}
            with patch.object(service, "read_profiles", return_value=updated), TestClient(service.app) as client:
                self.assertEqual(client.get("/projects/book/bindings").json(), {"r": "narrator"})
                self.assertEqual(client.get("/projects/other/bindings").json(), {})
                second = client.post("/jobs", json=payload).json()["job_id"]
                self.assertNotEqual(first, second)
                service._run_one(FixtureSynthesizer(updated, service.MODEL))
                self.assertEqual(service.status(second)["metrics"]["generated_candidates"], 1)

    def test_transient_windows_lock_retries_only_the_publish(self):
        locked = PermissionError("sharing violation")
        locked.winerror = 32
        with patch("voice_backend.synthesis.os.replace", side_effect=[locked, None]) as replace, \
             patch("voice_backend.synthesis.sleep") as wait:
            service.publish("input.part", "candidate.wav")
            self.assertEqual(replace.call_count, 2)
            wait.assert_called_once()
        with patch("voice_backend.synthesis.os.replace", side_effect=OSError("disk full")) as replace:
            with self.assertRaises(OSError):
                service.publish("input.part", "candidate.wav")
            replace.assert_called_once()

    def test_live_chapter_version_and_review_gate(self):
        chapter = "a" * 32
        line = dict(ordinal=1, speakable=True, id="s1", character_id="role", text="你好。",
                    instruction="自然朗读", emotion="neutral", intensity=0.2, needs_review=True)
        script = dict(project_id="demo", chapter_id=chapter, script_version=1, status="ready",
                      segments=[line, dict(ordinal=0, speakable=False)])
        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(service, "DATA", Path(temporary)), \
             patch.object(service, "_worker"), patch.object(service.httpx, "get") as get, \
             TestClient(service.app) as client:
            get.return_value.raise_for_status.return_value.json.return_value = script
            client.put("/projects/demo/bindings/role", json={"voice_id": "narrator"}).raise_for_status()
            url = f"/chapters/{chapter}/jobs?expected_version=1"
            self.assertEqual(client.post(url).status_code, 409)
            line["needs_review"] = False
            job_id = client.post(url).raise_for_status().json()["job_id"]
            route = "/jobs/" + job_id
            service._run_one(FixtureSynthesizer(service.app.state.profiles, service.MODEL))
            job = client.get(route).json()
            self.assertEqual(job["chapter_id"], chapter)
            self.assertEqual(len(job["segments"]), 1)
            self.assertEqual(job["segments"][0]["input"]["delivery"]["instruction"], "自然朗读")
            client.post(route + "/segments/0/review/0", json={"action": "accept"}).raise_for_status()
            client.get(route + "/export/wav").raise_for_status()
            script["script_version"] = 2
            self.assertEqual(client.get(route + "/export/wav").status_code, 409)
            self.assertEqual(client.post(url).status_code, 409)
            get.side_effect = service.httpx.ConnectError("offline")
            self.assertEqual(client.get(route + "/export/mp3").status_code, 502)

    def test_restart_after_audio_publish_before_database_commit(self):
        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(service, "DATA", Path(temporary)), \
             patch.object(service, "_worker"), TestClient(service.app) as client:
            client.put("/projects/demo/bindings/role", json={"voice_id": "narrator"}).raise_for_status()
            payload = {"project_id": "demo", "script_version": 1, "require_review": False,
                       "segments": [{"segment_id": "line", "character_id": "role", "text": "天亮了。"}]}
            job_id = client.post("/jobs", json=payload).raise_for_status().json()["job_id"]
            synth = FixtureSynthesizer(service.app.state.profiles, service.MODEL)
            engine = service.app.state.engine
            # Abort the transaction after the candidate directory was atomically published.
            with patch.object(service, "_refresh_job", side_effect=SystemExit), self.assertRaises(SystemExit):
                service._run_one(synth, engine)
            self.assertEqual(service.status(job_id)["state"], "running")
            service.init_db()
            with patch.object(synth, "synthesize_segment") as generate:
                self.assertTrue(service._run_one(synth, engine))
                generate.assert_not_called()
            job = service.status(job_id)
            self.assertEqual(job["state"], "completed")
            self.assertEqual(job["metrics"]["cache_hits"], 1)
            self.assertEqual(len(job["segments"][0]["candidates"]), 1)
            self.assertEqual(len(list(Path(temporary).rglob("*.wav"))), 1)

    def test_restart_requeues_interrupted_work(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(service, "DATA", Path(temporary)):
            service.init_db()
            with service.db() as conn:
                conn.executemany(
                    "INSERT INTO jobs (id,request,state,cancel_requested) VALUES (?,'{}','running',?)",
                    [("interrupted", 0), ("cancelled", 1)],
                )
                conn.executemany(
                    "INSERT INTO segments (job_id,position,input,state) VALUES ('interrupted',?,'{}',?)",
                    [(0, "accepted"), (1, "pending")],
                )
            service.init_db()
            with service.db() as conn:
                self.assertEqual(dict(conn.execute("SELECT id,state FROM jobs")),
                                 {"interrupted": "queued", "cancelled": "cancelled"})
                self.assertEqual(dict(conn.execute("SELECT position,state FROM segments")),
                                 {0: "accepted", 1: "pending"})

    def test_review_retry_resume_cache_and_export(self):
        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(service, "DATA", Path(temporary)), \
             patch.object(service, "SegmentSynthesizer", FixtureSynthesizer), \
             TestClient(service.app) as client:
            def wait_for(job_id, state):
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    job = client.get(f"/jobs/{job_id}").json()
                    if job["state"] == state:
                        return job
                    if job["state"] == "failed":
                        self.fail(job["error"])
                    time.sleep(0.05)
                self.fail(f"Expected {state}, got {job}")

            def submit(payload):
                response = client.post("/jobs", json=payload)
                self.assertEqual(response.status_code, 202, response.text)
                return response.json()["job_id"]

            for role, voice in [("narrator", "narrator"), ("role_a", "aishell_ssb1020")]:
                self.assertEqual(client.put(f"/projects/example/bindings/{role}", json={"voice_id": voice}).status_code, 200)
            self.assertEqual(client.get("/voices/aishell_ssb1020/preview").status_code, 200)
            payload = {"project_id": "example", "script_version": 1, "segments": [
                {"segment_id": "s1", "character_id": "narrator", "text": "风停了。"},
                {"segment_id": "s2", "character_id": "role_a", "text": "开门！"},
            ]}
            job_id = submit(payload)
            self.assertEqual(submit(payload), job_id)
            wait_for(job_id, "awaiting_review")
            route = f"/jobs/{job_id}"
            self.assertEqual(client.post(f"{route}/cancel").status_code, 200)
            wait_for(job_id, "cancelled")
            self.assertEqual(client.post(f"{route}/resume").status_code, 200)
            wait_for(job_id, "awaiting_review")

            def review(position, attempt, **decision):
                response = client.post(f"{route}/segments/{position}/review/{attempt}", json=decision)
                self.assertEqual(response.status_code, 200, response.text)

            review(0, 0, action="accept")
            review(1, 0, action="retry", speed=0.9)
            wait_for(job_id, "awaiting_review")
            review(1, 1, action="retry", speed=0.8)
            wait_for(job_id, "awaiting_review")
            review(1, 2, action="retry")
            manual = wait_for(job_id, "manual_review")
            self.assertEqual(len(manual["segments"][1]["candidates"]), 3)
            review(1, 2, action="accept", selected_attempt=1)
            completed = wait_for(job_id, "completed")
            self.assertEqual(completed["segments"][1]["attempt"], 1)
            self.assertEqual([c["speed"] for c in completed["segments"][1]["candidates"]], [1.0, 0.9, 0.8])
            self.assertEqual([entry["action"] for entry in completed["segments"][1]["candidates"][2]["review_history"]],
                             ["retry", "accept"])
            for format in ("wav", "mp3"):
                result = client.get(f"{route}/export/{format}")
                self.assertEqual(result.status_code, 200, result.text if result.status_code != 200 else "")
                self.assertGreater(len(result.content), 100)

            payload["script_version"] = 2
            payload["segments"][1]["text"] = "请开门。"
            payload["require_review"] = False
            revised = wait_for(submit(payload), "completed")
            first, second = (segment["candidates"][0] for segment in revised["segments"])
            self.assertTrue(first["cache_hit"])
            self.assertFalse(second["cache_hit"])
            self.assertEqual(first["script_version"], 2)


if __name__ == "__main__":
    unittest.main()
