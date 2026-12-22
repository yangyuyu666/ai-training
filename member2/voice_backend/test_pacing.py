"""Unit and integration tests for dynamic pacing, frame-exact timeline, SRT, and cache isolation."""

import array
import hashlib
import io
import math
import tempfile
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from . import pacing, service


def _make_wav(
    path: Path,
    *,
    speech_ms: int = 400,
    leading_silence_ms: int = 0,
    trailing_silence_ms: int = 0,
    amplitude: int = 12000,
) -> Path:
    sr = pacing.SAMPLE_RATE
    lead = [0] * (sr * leading_silence_ms // 1000)
    trail = [0] * (sr * trailing_silence_ms // 1000)
    n_speech = sr * speech_ms // 1000
    speech = [int(amplitude * math.sin(2 * math.pi * 440 * i / sr)) for i in range(n_speech)]
    samples = array.array("h", lead + speech + trail)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, sr, 0, "NONE", "not compressed"))
        wav.writeframes(samples.tobytes())
    return path


class VariableLengthSynthesizer:
    """Deterministic fake synthesizer whose length depends on speed so selected_attempt is distinguishable."""

    def __init__(self, profiles, model_dir):
        self.profiles = profiles
        self.calls = 0

    def synthesize_segment(self, segment, output_dir, *, speed):
        self.calls += 1
        output_dir.mkdir(parents=True, exist_ok=True)
        output = output_dir / f"{segment['segment_id']}.wav"
        # Different speed produces distinct frame count so we can verify selected_attempt=0 vs 1.
        speech_ms = int(round(500 / float(speed)))
        _make_wav(output, speech_ms=speech_ms, leading_silence_ms=30, trailing_silence_ms=40)
        return {
            **segment,
            "audio_path": str(output),
            "elapsed_seconds": 0.2,
            "duration_seconds": round((speech_ms + 70) / 1000.0, 3),
            "peak_cuda_mib": None,
        }


class PacingRulesTest(unittest.TestCase):
    def test_srt_timestamp_formatting_minutes_and_hours(self):
        self.assertEqual(pacing.format_srt_timestamp(0), "00:00:00,000")
        self.assertEqual(pacing.format_srt_timestamp(65_432), "00:01:05,432")
        self.assertEqual(pacing.format_srt_timestamp(3_661_005), "01:01:01,005")
        self.assertEqual(pacing.format_srt_timestamp(-50), "00:00:00,000")

    def test_silence_measurement_and_unreliable_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            clean = _make_wav(Path(tmp) / "clean.wav", speech_ms=500, leading_silence_ms=60, trailing_silence_ms=80)
            m = pacing.measure_wav_metrics(clean)
            self.assertTrue(m.silence_reliable)
            self.assertEqual(m.num_frames, 24000 * 640 // 1000)
            self.assertGreaterEqual(m.leading_silence_ms, 50)
            self.assertLessEqual(m.leading_silence_ms, 70)
            self.assertGreaterEqual(m.trailing_silence_ms, 70)
            self.assertLessEqual(m.trailing_silence_ms, 90)

            silent = _make_wav(Path(tmp) / "silent.wav", speech_ms=200, amplitude=0)
            ms = pacing.measure_wav_metrics(silent)
            self.assertFalse(ms.silence_reliable)

            tiny = _make_wav(Path(tmp) / "tiny.wav", speech_ms=20)
            mt = pacing.measure_wav_metrics(tiny)
            self.assertFalse(mt.silence_reliable)

            # Unreliable silence falls back to uncompensated target
            dec = pacing.compute_gap_before(
                {"character_id": "a", "text": "前一句", "emotion": "neutral", "intensity": 0.3},
                {"character_id": "b", "text": "后一句", "emotion": "neutral", "intensity": 0.3},
                ms,
                m,
                pace="dynamic",
            )
            self.assertFalse(dec.compensated)
            self.assertEqual(dec.target_gap_ms, 500)
            self.assertEqual(dec.appended_gap_ms, 500)

    def test_all_nine_priority_rules_and_edge_cases(self):
        wav_clean = pacing.WavMetrics(12000, 500, 0, 0, True)
        wav_padded = pacing.WavMetrics(12000, 500, 50, 70, True)
        wav_long_silence = pacing.WavMetrics(12000, 500, 140, 220, True)
        wav_extreme_silence = pacing.WavMetrics(12000, 500, 300, 500, True)

        # First segment -> 0
        d0 = pacing.compute_gap_before(None, {"character_id": "a", "text": "开场"}, None, wav_clean, "dynamic")
        self.assertEqual((d0.rule_id, d0.appended_gap_ms), ("first_segment", 0))

        # Fixed mode -> always 250 ms
        df = pacing.compute_gap_before({"character_id": "a", "text": "前"}, {"character_id": "a", "text": "后"}, wav_padded, wav_padded, "fixed")
        self.assertEqual((df.rule_id, df.appended_gap_ms), ("fixed_default", 250))

        # P1: Explicit pause clamped to [250, 2000]
        d1_hi = pacing.compute_gap_before(
            {"character_id": "a", "text": "前"},
            {"character_id": "b", "text": "停一下！", "pause_before_ms": 2500},
            wav_clean,
            wav_clean,
            "dynamic",
        )
        self.assertEqual((d1_hi.rule_id, d1_hi.target_gap_ms, d1_hi.appended_gap_ms), ("explicit_pause", 2000, 2000))
        d1_lo = pacing.compute_gap_before(
            {"character_id": "a", "text": "前"},
            {"character_id": "b", "text": "停一下！", "pause_before_ms": 0},
            wav_clean,
            wav_clean,
            "dynamic",
        )
        self.assertEqual((d1_lo.rule_id, d1_lo.target_gap_ms, d1_lo.appended_gap_ms), ("explicit_pause", 250, 250))

        # P2: Scene break -> 1250 ms
        d2 = pacing.compute_gap_before(
            {"character_id": "a", "text": "前"},
            {"character_id": "b", "text": "次日清晨。", "scene_break": True},
            wav_clean,
            wav_clean,
            "dynamic",
        )
        self.assertEqual((d2.rule_id, d2.target_gap_ms), ("scene_break", 1250))

        # P3: Short interruption -> 250 ms (strictly floored at 250 ms even with long/extreme silence)
        d3 = pacing.compute_gap_before(
            {"character_id": "zhou", "text": "你先别快进。", "emotion": "neutral", "intensity": 0.35},
            {"character_id": "lin", "text": "停一下！", "emotion": "surprised", "intensity": 0.78},
            wav_extreme_silence,
            wav_extreme_silence,
            "dynamic",
        )
        self.assertEqual((d3.rule_id, d3.target_gap_ms, d3.appended_gap_ms), ("short_interruption", 250, 250))

        # P4: Post interruption narration -> 850 ms
        d4 = pacing.compute_gap_before(
            {"character_id": "lin", "text": "停一下！", "emotion": "surprised", "intensity": 0.78},
            {"character_id": "narr", "text": "画面定格了。", "emotion": "neutral", "intensity": 0.32},
            wav_clean,
            wav_clean,
            "dynamic",
        )
        self.assertEqual((d4.rule_id, d4.target_gap_ms), ("post_interruption_narration", 850))

        # P5: Calm narration -> strong surprise/reveal -> 1000 ms
        d5 = pacing.compute_gap_before(
            {"character_id": "narr", "text": "画面定格了。", "emotion": "neutral", "intensity": 0.32},
            {"character_id": "lin", "text": "是爸爸！", "emotion": "happy", "intensity": 0.82},
            wav_clean,
            wav_clean,
            "dynamic",
        )
        self.assertEqual((d5.rule_id, d5.target_gap_ms), ("suspense_or_surprise_reveal", 1000))

        # P6: After sad -> 650..1000 ms (missing intensity defaults to 0.5 -> 825 ms; excess silence deducted with 250 ms floor)
        d6_missing = pacing.compute_gap_before(
            {"character_id": "lin", "text": "他没来。", "emotion": "sad", "intensity": None},
            {"character_id": "zhou", "text": "别难过。", "emotion": "neutral", "intensity": 0.3},
            wav_clean,
            wav_clean,
            "dynamic",
        )
        self.assertEqual((d6_missing.rule_id, d6_missing.target_gap_ms), ("after_sad", 825))
        d6_comp = pacing.compute_gap_before(
            {"character_id": "lin", "text": "他没来。", "emotion": "sad", "intensity": None},
            {"character_id": "zhou", "text": "别难过。", "emotion": "neutral", "intensity": 0.3},
            wav_long_silence,
            wav_long_silence,
            "dynamic",
        )
        # prev_trail(220) + curr_lead(140) = 360 ms -> excess 180 ms -> 825 - 180 = 645 ms
        self.assertEqual((d6_comp.target_gap_ms, d6_comp.appended_gap_ms), (825, 645))
        d6_extreme = pacing.compute_gap_before(
            {"character_id": "lin", "text": "他没来。", "emotion": "sad", "intensity": None},
            {"character_id": "zhou", "text": "别难过。", "emotion": "neutral", "intensity": 0.3},
            wav_extreme_silence,
            wav_extreme_silence,
            "dynamic",
        )
        # prev_trail(500) + curr_lead(300) = 800 ms -> excess 620 ms -> 825 - 620 = 205 -> floored at 250 ms
        self.assertEqual((d6_extreme.target_gap_ms, d6_extreme.appended_gap_ms), (825, 250))
        d6_clamp = pacing.compute_gap_before(
            {"character_id": "lin", "text": "他没来。", "emotion": "sad", "intensity": 5.0},
            {"character_id": "zhou", "text": "别难过。", "emotion": "neutral", "intensity": 0.3},
            wav_clean,
            wav_clean,
            "dynamic",
        )
        self.assertEqual(d6_clamp.target_gap_ms, 1000)

        # P7: Rapid angry exchange -> 320 ms
        d7 = pacing.compute_gap_before(
            {"character_id": "a", "text": "你干什么！", "emotion": "angry", "intensity": 0.7},
            {"character_id": "b", "text": "你怎么才来！", "emotion": "angry", "intensity": 0.8},
            wav_clean,
            wav_clean,
            "dynamic",
        )
        self.assertEqual((d7.rule_id, d7.target_gap_ms), ("angry_exchange", 320))

        # P8: Same speaker -> 380 ms; normal switch -> 500 ms (within 180 ms allowance no deduction; excess deducted)
        d8_same = pacing.compute_gap_before(
            {"character_id": "a", "text": "第一句", "emotion": "mystery_unknown"},
            {"character_id": "a", "text": "第二句", "emotion": "mystery_unknown"},
            wav_clean,
            wav_clean,
            "dynamic",
        )
        self.assertEqual((d8_same.rule_id, d8_same.target_gap_ms), ("same_speaker", 380))

        d8_diff_padded = pacing.compute_gap_before(
            {"character_id": "a", "text": "第一句"},
            {"character_id": "b", "text": "第二句"},
            wav_padded,
            wav_padded,
            "dynamic",
        )
        self.assertEqual((d8_diff_padded.rule_id, d8_diff_padded.target_gap_ms, d8_diff_padded.appended_gap_ms), ("speaker_switch", 500, 500))

        d8_diff_long = pacing.compute_gap_before(
            {"character_id": "a", "text": "第一句"},
            {"character_id": "b", "text": "第二句"},
            wav_long_silence,
            wav_long_silence,
            "dynamic",
        )
        self.assertEqual((d8_diff_long.rule_id, d8_diff_long.target_gap_ms, d8_diff_long.appended_gap_ms), ("speaker_switch", 500, 320))

        # P9: Missing speaker context -> 400 ms
        d9 = pacing.compute_gap_before({"text": "前"}, {"text": "后"}, wav_clean, wav_clean, "dynamic")
        self.assertEqual((d9.rule_id, d9.target_gap_ms), ("fallback_default", 400))

    def test_empty_and_single_segment_plan(self):
        empty = pacing.build_export_plan(
            job_id="j0", project_id="p0", chapter_id=None, script_version=1, entries=[], pace="dynamic"
        )
        self.assertEqual(empty.total_frames, 0)
        self.assertEqual(empty.total_duration_ms, 0)
        self.assertEqual(pacing.render_srt(empty), "")

        with tempfile.TemporaryDirectory() as tmp:
            w = _make_wav(Path(tmp) / "one.wav", speech_ms=600)
            one = pacing.build_export_plan(
                job_id="j1",
                project_id="p1",
                chapter_id=None,
                script_version=1,
                entries=[(0, 0, {"segment_id": "s0", "character_id": "narrator", "text": "独白。"}, {}, w)],
                pace="dynamic",
            )
            self.assertEqual(len(one.segments), 1)
            self.assertEqual(one.segments[0].gap_before_ms, 0)
            self.assertEqual(one.segments[0].start_ms, 0)
            self.assertEqual(one.segments[0].end_ms, 600)
            self.assertEqual(one.total_duration_ms, 600)


class ExportApiIntegrationTest(unittest.TestCase):
    def test_fixed_vs_dynamic_export_cache_isolation_accuracy_and_selected_attempt(self):
        synth_holder = []

        def factory(profiles, model_dir):
            s = VariableLengthSynthesizer(profiles, model_dir)
            synth_holder.append(s)
            return s

        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(service, "DATA", Path(temporary)), \
             patch.object(service, "_worker"), \
             TestClient(service.app) as client:
            for role, voice in [("narrator", "narrator"), ("lin", "v05"), ("zhou", "v06")]:
                client.put(f"/projects/p_pace/bindings/{role}", json={"voice_id": voice}).raise_for_status()

            payload = {
                "project_id": "p_pace",
                "script_version": 1,
                "require_review": True,
                "segments": [
                    {"segment_id": "s0", "character_id": "zhou", "text": "你先别快进。", "emotion": "neutral", "intensity": 0.35},
                    {"segment_id": "s1", "character_id": "lin", "text": "停一下！", "emotion": "surprised", "intensity": 0.78},
                    {"segment_id": "s2", "character_id": "narrator", "text": "画面定格了。", "emotion": "neutral", "intensity": 0.3},
                    {"segment_id": "s3", "character_id": "lin", "text": "是爸爸！", "emotion": "happy", "intensity": 0.85},
                ],
            }
            job_id = client.post("/jobs", json=payload).raise_for_status().json()["job_id"]
            synth = factory(service.app.state.profiles, service.MODEL)
            for _ in range(4):
                self.assertTrue(service._run_one(synth, service.app.state.engine))

            # Uncompleted / awaiting_review job must reject ALL export formats with 409
            for fmt in ("wav", "mp3", "srt", "timeline"):
                self.assertEqual(client.get(f"/jobs/{job_id}/export/{fmt}?pace=dynamic").status_code, 409)

            # Retry position 1 (speed=0.8 -> longer WAV), then accept selected_attempt=0!
            client.post(f"/jobs/{job_id}/segments/0/review/0", json={"action": "accept"}).raise_for_status()
            client.post(f"/jobs/{job_id}/segments/1/review/0", json={"action": "retry", "speed": 0.8}).raise_for_status()
            self.assertTrue(service._run_one(synth, service.app.state.engine))
            client.post(
                f"/jobs/{job_id}/segments/1/review/1",
                json={"action": "accept", "selected_attempt": 0, "reason": "回退初版"},
            ).raise_for_status()
            client.post(f"/jobs/{job_id}/segments/2/review/0", json={"action": "accept"}).raise_for_status()
            client.post(f"/jobs/{job_id}/segments/3/review/0", json={"action": "accept"}).raise_for_status()
            self.assertEqual(client.get(f"/jobs/{job_id}").json()["state"], "completed")

            # Record original WAV hashes & synthesizer call count BEFORE exporting
            calls_before_export = synth.calls
            orig_wavs = sorted((Path(temporary) / "audio").rglob("*.wav"))
            orig_hashes = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in orig_wavs}

            # Export fixed & dynamic across all 4 formats
            tl_fixed = client.get(f"/jobs/{job_id}/export/timeline?pace=fixed").raise_for_status().json()
            tl_dyn = client.get(f"/jobs/{job_id}/export/timeline?pace=dynamic").raise_for_status().json()
            srt_dyn = client.get(f"/jobs/{job_id}/export/srt?pace=dynamic").raise_for_status().text
            wav_fixed = client.get(f"/jobs/{job_id}/export/wav").raise_for_status().content
            wav_dyn = client.get(f"/jobs/{job_id}/export/wav?pace=dynamic").raise_for_status().content
            mp3_dyn = client.get(f"/jobs/{job_id}/export/mp3?pace=dynamic").raise_for_status().content

            # Zero extra synthesis calls & original candidate WAVs untouched
            self.assertEqual(synth.calls, calls_before_export)
            for p, digest in orig_hashes.items():
                self.assertEqual(hashlib.sha256(Path(p).read_bytes()).hexdigest(), digest)

            # Verify selected_attempt=0 was used for position 1
            self.assertEqual(tl_dyn["segments"][1]["attempt"], 0)
            self.assertEqual(tl_dyn["segments"][1]["duration_ms"], 570)  # speed=1.0 -> 500+70ms, not 695ms!

            # Verify no server absolute paths leaked
            raw_tl = str(tl_dyn)
            self.assertNotIn(temporary, raw_tl)
            self.assertNotIn("audio_path", raw_tl)

            # Verify monotonic non-overlapping timestamps, v2 >= 250ms floor & dynamic > fixed total
            self.assertEqual(tl_dyn["rule_version"], "v2")
            self.assertEqual(len(tl_dyn["segments"]), 4)
            for idx, seg in enumerate(tl_dyn["segments"]):
                self.assertLess(seg["start_ms"], seg["end_ms"])
                if idx > 0:
                    self.assertGreaterEqual(seg["start_ms"], tl_dyn["segments"][idx - 1]["end_ms"])
                    self.assertGreaterEqual(seg["gap_before_ms"], 250)
            self.assertGreater(tl_dyn["total_duration_ms"], tl_fixed["total_duration_ms"])
            self.assertEqual(tl_dyn["segments"][1]["gap_rule"], "short_interruption")
            self.assertEqual(tl_dyn["segments"][2]["gap_rule"], "post_interruption_narration")
            self.assertEqual(tl_dyn["segments"][3]["gap_rule"], "suspense_or_surprise_reveal")

            # Verify WAV actual duration matches timeline total_duration_ms within <= 20 ms
            for wav_bytes, tl in ((wav_fixed, tl_fixed), (wav_dyn, tl_dyn)):
                with wave.open(io.BytesIO(wav_bytes), "rb") as w:
                    actual_ms = round(w.getnframes() * 1000 / w.getframerate())
                self.assertLessEqual(abs(actual_ms - tl["total_duration_ms"]), 20)

            self.assertGreater(len(mp3_dyn), 100)
            self.assertIn("1\n00:00:00,000 -->", srt_dyn)
            self.assertIn("停一下！", srt_dyn)

            # Verify cache isolation: fixed & dynamic created separate export directories
            export_files = list((Path(temporary) / "exports" / job_id).rglob("audiobook-*.wav"))
            self.assertEqual(len(export_files), 2)

    def test_live_chapter_version_gate_applies_to_srt_and_timeline(self):
        chapter = "b" * 32
        line = dict(ordinal=1, speakable=True, id="s1", character_id="role", text="你好。",
                    instruction="自然朗读", emotion="neutral", intensity=0.2, needs_review=False)
        script = dict(project_id="demo", chapter_id=chapter, script_version=1, status="ready", segments=[line])
        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(service, "DATA", Path(temporary)), \
             patch.object(service, "_worker"), patch.object(service.httpx, "get") as get, \
             TestClient(service.app) as client:
            get.return_value.raise_for_status.return_value.json.return_value = script
            client.put("/projects/demo/bindings/role", json={"voice_id": "narrator"}).raise_for_status()
            job_id = client.post(f"/chapters/{chapter}/jobs?expected_version=1").raise_for_status().json()["job_id"]
            service._run_one(VariableLengthSynthesizer(service.app.state.profiles, service.MODEL), service.app.state.engine)
            client.post(f"/jobs/{job_id}/segments/0/review/0", json={"action": "accept"}).raise_for_status()
            self.assertEqual(client.get(f"/jobs/{job_id}/export/timeline?pace=dynamic").status_code, 200)
            self.assertEqual(client.get(f"/jobs/{job_id}/export/srt?pace=dynamic").status_code, 200)
            script["script_version"] = 2
            self.assertEqual(client.get(f"/jobs/{job_id}/export/timeline?pace=dynamic").status_code, 409)
            self.assertEqual(client.get(f"/jobs/{job_id}/export/srt?pace=dynamic").status_code, 409)
            get.side_effect = service.httpx.ConnectError("offline")
            self.assertEqual(client.get(f"/jobs/{job_id}/export/timeline?pace=dynamic").status_code, 502)


if __name__ == "__main__":
    unittest.main()
