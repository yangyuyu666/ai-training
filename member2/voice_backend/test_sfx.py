"""Unit and integration tests for rule-based scene SFX matching, negation filtering, and mixing."""

import hashlib
import io
import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from . import pacing, service, sfx
from .test_pacing import VariableLengthSynthesizer, _make_wav


class SfxCatalogAndRulesTest(unittest.TestCase):
    def test_whitelist_catalog_loads_all_seventeen_cc0_assets(self):
        catalog = sfx.load_sfx_catalog()
        self.assertEqual(len(catalog.assets), 17)
        self.assertEqual(catalog.warnings, ())
        expected_ids = (
            "vcr_button", "tape_rewind", "door_knock", "footsteps", "doorbell", "applause",
            "door_open", "door_close", "phone_ring", "rain", "thunder", "page_turn",
            "glass_break", "clock_tick", "wind", "car_horn", "heartbeat",
        )
        for eid in expected_ids:
            self.assertIn(eid, catalog.assets)
            self.assertGreater(catalog.assets[eid].duration_ms, 200)

    def test_missing_catalog_and_path_traversal_fail_safely(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = sfx.load_sfx_catalog(Path(tmp) / "nonexistent")
            self.assertEqual(missing.assets, {})
            self.assertTrue(missing.warnings)

            # Path traversal entry in manifest must be rejected
            bad_dir = Path(tmp) / "bad"
            bad_dir.mkdir()
            (bad_dir / "manifest.json").write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "effects": [
                            {"effect_id": "evil_sfx", "filename": "../../outside.wav", "label_zh": "越界"},
                            {"effect_id": "../bad", "filename": "a.wav", "label_zh": "非法ID"},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            bad_cat = sfx.load_sfx_catalog(bad_dir)
            self.assertEqual(bad_cat.assets, {})
            self.assertEqual(len(bad_cat.warnings), 2)

    def test_spec_cases_negation_dedup_and_bounds(self):
        catalog = sfx.load_sfx_catalog()
        with tempfile.TemporaryDirectory() as tmp:
            w = _make_wav(Path(tmp) / "seg.wav", speech_ms=1800, leading_silence_ms=20, trailing_silence_ms=20)
            entries = [
                (0, 0, {"segment_id": "s0", "character_id": "zhou", "text": "你先别快进，仔细看那面镜子。", "emotion": "neutral", "intensity": 0.35}, {}, w),
                (1, 0, {"segment_id": "s1", "character_id": "lin", "text": "停一下！", "emotion": "surprised", "intensity": 0.78}, {}, w),
                (2, 0, {"segment_id": "s2", "character_id": "narrator", "text": "画面定格了，镜子里有人。", "emotion": "neutral", "intensity": 0.3}, {}, w),
                (3, 0, {"segment_id": "s3", "character_id": "lin", "text": "没有听到敲门声，屋里很安静。", "emotion": "neutral", "intensity": 0.3}, {}, w),
                (4, 0, {"segment_id": "s4", "character_id": "narrator", "text": "她把录像倒回开头，慢慢听着。", "emotion": "neutral", "intensity": 0.3}, {}, w),
                (5, 0, {"segment_id": "s5", "character_id": "narrator", "text": "他又把录像倒回开头一次。", "emotion": "neutral", "intensity": 0.3}, {}, w),
            ]
            plan = pacing.build_export_plan(
                job_id="j_sfx",
                project_id="p_sfx",
                chapter_id=None,
                script_version=1,
                entries=entries,
                pace="dynamic",
            )
            sfx_plan = sfx.plan_sfx_events(plan, catalog, enabled=True)

            # Matched: pos 2 -> vcr_button (before_gap, negative offset_ms), pos 4 -> tape_rewind
            # Pos 5 same tape_rewind consecutively -> deduped!
            self.assertEqual([(e.position, e.effect_id) for e in sfx_plan.events], [(2, "vcr_button"), (4, "tape_rewind")])
            self.assertLess(sfx_plan.events[0].offset_ms, 0)
            self.assertGreaterEqual(sfx_plan.events[0].start_ms, 0)
            for ev in sfx_plan.events:
                self.assertLessEqual(ev.start_ms + ev.duration_ms, plan.total_duration_ms)

            # Negated: pos 0 ("别快进") and pos 3 ("没有听到敲门声") must be suppressed!
            suppressed_pairs = [(s.position, s.keyword) for s in sfx_plan.suppressed]
            self.assertIn((0, "快进"), suppressed_pairs)
            self.assertIn((3, "敲门"), suppressed_pairs)

    def test_negative_offset_clamped_to_zero_on_first_segment(self):
        catalog = sfx.load_sfx_catalog()
        with tempfile.TemporaryDirectory() as tmp:
            w = _make_wav(Path(tmp) / "short.wav", speech_ms=500)
            plan = pacing.build_export_plan(
                job_id="j_zero",
                project_id="p_zero",
                chapter_id=None,
                script_version=1,
                entries=[(0, 0, {"segment_id": "s0", "character_id": "n", "text": "画面定格了。"}, {}, w)],
                pace="dynamic",
            )
            sp = sfx.plan_sfx_events(
                plan,
                catalog,
                enabled=True,
                explicit_events_by_pos={0: [{"effect_id": "vcr_button", "offset_ms": -500, "gain_db": -8}]},
            )
            self.assertEqual(len(sp.events), 1)
            self.assertEqual(sp.events[0].start_ms, 0)
            self.assertEqual(sp.events[0].offset_ms, 0)
            self.assertLessEqual(sp.events[0].duration_ms, plan.total_duration_ms)

    def test_expanded_common_novel_rules_and_no_false_positive_on_theater_closing(self):
        catalog = sfx.load_sfx_catalog()
        with tempfile.TemporaryDirectory() as tmp:
            w = _make_wav(Path(tmp) / "seg.wav", speech_ms=1800, leading_silence_ms=20, trailing_silence_ms=20)
            entries = [
                (0, 0, {"segment_id": "s0", "character_id": "n", "text": "张三推开门，怒道："}, {}, w),
                (1, 0, {"segment_id": "s1", "character_id": "n", "text": "老剧场关门那晚，周远翻出了一盘录像带。"}, {}, w),
                (2, 0, {"segment_id": "s2", "character_id": "n", "text": "窗外没有下雨，街道很安静。"}, {}, w),
                (3, 0, {"segment_id": "s3", "character_id": "n", "text": "外面下起大雨，视线渐渐模糊。"}, {}, w),
                (4, 0, {"segment_id": "s4", "character_id": "n", "text": "桌上电话响了起来。"}, {}, w),
                (5, 0, {"segment_id": "s5", "character_id": "n", "text": "玻璃杯摔碎了一地。"}, {}, w),
            ]
            plan = pacing.build_export_plan(
                job_id="j_common",
                project_id="p_common",
                chapter_id=None,
                script_version=1,
                entries=entries,
                pace="dynamic",
            )
            sp = sfx.plan_sfx_events(plan, catalog, enabled=True)
            self.assertEqual(
                [(e.position, e.effect_id) for e in sp.events],
                [(0, "door_open"), (3, "rain"), (4, "phone_ring"), (5, "glass_break")],
            )
            self.assertEqual(sp.events[0].start_ms, 0)
            self.assertIn((2, "下雨"), [(s.position, s.keyword) for s in sp.suppressed])


class SfxExportApiTest(unittest.TestCase):
    def test_sfx_on_vs_off_export_preserves_duration_and_isolates_cache(self):
        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(service, "DATA", Path(temporary)), \
             patch.object(service, "_worker"), \
             TestClient(service.app) as client:
            for role, voice in [("narrator", "narrator"), ("lin", "v05"), ("zhou", "v06")]:
                client.put(f"/projects/p_sfx_api/bindings/{role}", json={"voice_id": voice}).raise_for_status()

            payload = {
                "project_id": "p_sfx_api",
                "script_version": 1,
                "require_review": True,
                "segments": [
                    {"segment_id": "s0", "character_id": "zhou", "text": "你先别快进。", "emotion": "neutral", "intensity": 0.35},
                    {"segment_id": "s1", "character_id": "lin", "text": "停一下！", "emotion": "surprised", "intensity": 0.78},
                    {"segment_id": "s2", "character_id": "narrator", "text": "画面定格了，镜子里有人。", "emotion": "neutral", "intensity": 0.32},
                    {"segment_id": "s3", "character_id": "narrator", "text": "她把录像倒回开头。", "emotion": "neutral", "intensity": 0.3},
                ],
            }
            job_id = client.post("/jobs", json=payload).raise_for_status().json()["job_id"]
            synth = VariableLengthSynthesizer(service.app.state.profiles, service.MODEL)
            for _ in range(4):
                self.assertTrue(service._run_one(synth, service.app.state.engine))

            # Uncompleted job must reject sfx=on with 409
            self.assertEqual(client.get(f"/jobs/{job_id}/export/wav?pace=dynamic&sfx=on").status_code, 409)
            self.assertEqual(client.get(f"/jobs/{job_id}/export/timeline?pace=dynamic&sfx=on").status_code, 409)

            for pos in range(4):
                client.post(f"/jobs/{job_id}/segments/{pos}/review/0", json={"action": "accept"}).raise_for_status()
            self.assertEqual(client.get(f"/jobs/{job_id}").json()["state"], "completed")

            calls_before = synth.calls
            orig_wavs = sorted((Path(temporary) / "audio").rglob("*.wav"))
            orig_hashes = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in orig_wavs}

            tl_off = client.get(f"/jobs/{job_id}/export/timeline?pace=dynamic&sfx=off").raise_for_status().json()
            tl_on = client.get(f"/jobs/{job_id}/export/timeline?pace=dynamic&sfx=on").raise_for_status().json()
            wav_off = client.get(f"/jobs/{job_id}/export/wav?pace=dynamic&sfx=off").raise_for_status().content
            wav_on = client.get(f"/jobs/{job_id}/export/wav?pace=dynamic&sfx=on").raise_for_status().content
            mp3_on = client.get(f"/jobs/{job_id}/export/mp3?pace=dynamic&sfx=on").raise_for_status().content

            self.assertEqual(synth.calls, calls_before)
            for p, digest in orig_hashes.items():
                self.assertEqual(hashlib.sha256(Path(p).read_bytes()).hexdigest(), digest)

            self.assertFalse(tl_off["sfx"]["enabled"])
            self.assertTrue(tl_on["sfx"]["enabled"])
            self.assertGreaterEqual(len(tl_on["sfx"]["events"]), 1)
            self.assertTrue(any(s["keyword"] == "快进" for s in tl_on["sfx"]["suppressed"]))
            self.assertNotIn(temporary, str(tl_on))

            # Dry vs SFX WAV must have exact same frame count (0 ms duration shift) but different audio bytes
            with wave.open(io.BytesIO(wav_off), "rb") as w_off, wave.open(io.BytesIO(wav_on), "rb") as w_on:
                self.assertEqual(w_off.getnframes(), w_on.getnframes())
                self.assertEqual(w_on.getnframes(), tl_on["total_frames"])
            self.assertNotEqual(wav_off, wav_on)
            self.assertGreater(len(mp3_on), 100)

            # Separate cache files for sfx=off vs sfx=on
            wav_exports = list((Path(temporary) / "exports" / job_id).rglob("audiobook-dynamic*.wav"))
            self.assertEqual(len(wav_exports), 2)

            # GET /jobs returns newest-first job summaries with accurate counts & no path leak
            payload_v2 = {
                "project_id": "p_sfx_api",
                "script_version": 2,
                "require_review": True,
                "segments": [
                    {"segment_id": "s_new", "character_id": "narrator", "text": "第一章 雨夜归还", "emotion": "neutral", "intensity": 0.2},
                ],
            }
            job_id_2 = client.post("/jobs", json=payload_v2).raise_for_status().json()["job_id"]
            listed = client.get("/jobs?limit=10").raise_for_status().json()
            items = listed["items"]
            self.assertEqual(len(items), 2)
            self.assertEqual(items[0]["job_id"], job_id_2)
            self.assertEqual(items[0]["preview_text"], "第一章 雨夜归还")
            self.assertEqual(items[0]["segment_count"], 1)
            self.assertEqual(items[0]["accepted_count"], 0)
            self.assertEqual(items[1]["job_id"], job_id)
            self.assertEqual(items[1]["state"], "completed")
            self.assertEqual(items[1]["segment_count"], 4)
            self.assertEqual(items[1]["accepted_count"], 4)
            self.assertNotIn(temporary, json.dumps(listed, ensure_ascii=False))
            self.assertEqual(synth.calls, calls_before)


if __name__ == "__main__":
    unittest.main()
