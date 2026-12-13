"""Character-level alignment, ASR integration and conservative review rules."""
from types import SimpleNamespace

import numpy as np
import pytest

from voice_quality.content import check_content, compare_text, normalize_text
from voice_quality.b_review import _suggest
from voice_quality.scoring import decide_retry
from voice_quality.sensevoice import MODEL_DIR, SenseVoice
from voice_quality.audio import read_audio
from voice_quality.embedder import ROOT


@pytest.mark.parametrize("script,transcript", [
    ("你明明答应过我，为什么还要骗我！", " 你明明答应过我 为什么还要骗我"),
    ("２０２６年，１２月", "二零二六年十二月"),
    ("1,200元", "一千二百元"),
    ("ＡＩ，3.5分", "ai三点五分"),
    ("20%", "百分之二十"),
    ("-5度", "负五度"),
    ("编号007", "编号零零七"),
])
def test_text_equivalence(script, transcript):
    result = compare_text(script, transcript)
    assert result["cer"] == 0 and result["status"] == "pass"
    assert result["differences"] == []


@pytest.mark.parametrize("script,transcript,op,count,expected,recognized", [
    ("他来过", "他去过", "substitution", 1, "来", "去"),
    ("他明天回来", "他回来", "deletion", 2, "明天", ""),
    ("他回来", "他明天回来", "insertion", 2, "", "明天"),
    ("对不起", "对不起对不起", "insertion", 3, "", "对不起"),
])
def test_positions_and_counts(script, transcript, op, count, expected, recognized):
    r = compare_text(script, transcript)
    assert r["status"] == "needs_review" and r["counts"][op] == count
    assert r["cer"] == pytest.approx(count / len(script))
    diff, = r["differences"]
    assert diff["expected"] == expected and diff["recognized"] == recognized
    assert script[diff["ref_start"]:diff["ref_end"]] == expected
    assert transcript[diff["hyp_start"]:diff["hyp_end"]] == recognized
    if op == "insertion":
        assert diff["possible_repeat"] == (recognized == "对不起")


def test_no_silent_success_and_no_clamp():
    assert normalize_text("明明") == "明明"
    assert compare_text("好", "好好好")["cer"] == 2
    assert compare_text("…", "你好")["cer"] is None
    assert compare_text("你好", "")["cer"] == 1
    assert compare_text("你好", "")["status"] == "empty_transcript"
    assert compare_text("好" * 2049, "好")["status"] == "text_too_long"


def test_asr_error_and_input_gates():
    def fail(wave):
        raise RuntimeError("recognizer failed")

    recognizer = SimpleNamespace(transcribe=fail)
    info = SimpleNamespace(has_enough_audio=True)
    assert check_content("原文", None, info, None)["status"] == "not_run"
    assert check_content(None, None, info, recognizer)["status"] == "missing_text"
    assert check_content("原文", None, info, recognizer)["status"] == "asr_error"
    info.has_enough_audio = False
    assert check_content("原文", None, info, recognizer)["status"] == "insufficient_audio"


def test_review_suggestion_needs_both_checks():
    report = {"identity": {"status": "identity_pass"}, "content_check": compare_text("明天见", "明年见")}
    assert _suggest(report)["action"] == "manual"
    assert decide_retry(report)["action"] == "manual_review"
    report["content_check"] = compare_text("明天见", "明天见！")
    assert _suggest(report)["action"] == "accept"
    report["identity"]["status"] = "uncalibrated"
    assert _suggest(report)["action"] == "manual"


@pytest.mark.skipif(not (MODEL_DIR / "model.int8.onnx").exists() or
                    not (ROOT / "data/raw/speaker1_a_cn_16k.wav").exists(), reason="ASR assets absent")
def test_offline_sensevoice_real_audio():
    asr = SenseVoice()
    audio, info = read_audio(ROOT / "data/raw/speaker1_a_cn_16k.wav")
    assert info.has_enough_audio and audio.dtype == np.float32
    text = asr.transcribe(audio)
    assert len(normalize_text(text)) > 1
    assert asr.transcribe(audio) == text
