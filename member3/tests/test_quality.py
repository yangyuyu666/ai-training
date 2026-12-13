"""Regression cases where an invalid or uncertain clip must not falsely pass."""

import numpy as np
import pytest
import soundfile as sf

from voice_quality.audio import MAX_DURATION, read_audio
from voice_quality.evaluator import evaluate_segment
from voice_quality.scoring import Thresholds, cosine_similarity, decide_retry, normalize, score_identity


def tone(seconds=3.0, rate=16000):
    samples = np.arange(int(seconds * rate)) / rate
    return (0.1 * np.sin(2 * np.pi * 220 * samples)).astype(np.float32)


def write_audio(tmp_path, samples, rate=16000):
    path = tmp_path / "test.wav"
    sf.write(path, samples, rate, subtype="FLOAT")
    return path


def test_silence_and_short_input_have_insufficient_evidence(tmp_path):
    path = write_audio(tmp_path, np.zeros(48000))
    _, info = read_audio(path)
    assert not info.has_enough_audio
    path = write_audio(tmp_path, tone(0.5))
    _, info = read_audio(path)
    assert not info.has_enough_audio


def test_resample_and_opposite_stereo_channels_do_not_cancel(tmp_path):
    samples = tone(rate=44100)
    path = write_audio(tmp_path, np.column_stack([samples, -samples]), 44100)
    waveform, info = read_audio(path)
    assert info.original_sample_rate == 44100
    assert info.sample_rate == 16000
    assert len(waveform) == 48000
    assert info.rms > 0.05
    assert info.has_enough_audio


def test_nan_and_empty_audio_are_rejected(tmp_path):
    path = write_audio(tmp_path, np.array([0, np.nan], dtype=np.float32))
    with pytest.raises(ValueError, match="NaN"):
        read_audio(path)
    path = write_audio(tmp_path, np.array([], dtype=np.float32))
    with pytest.raises(ValueError, match="empty"):
        read_audio(path)


def test_long_audio_requires_explicit_segmentation(tmp_path):
    path = write_audio(tmp_path, tone(MAX_DURATION + 1))
    with pytest.raises(ValueError, match="Split"):
        read_audio(path)


@pytest.mark.parametrize("vector", [np.zeros(2), np.array([np.nan, 1]), np.ones((2, 2))])
def test_invalid_embedding_is_rejected(vector):
    with pytest.raises(ValueError):
        normalize(vector)


def test_scores_support_negative_similarity_and_require_equal_dimensions():
    assert cosine_similarity(np.array([1, 0]), np.array([-1, 0])) == -1
    with pytest.raises(ValueError, match="dimensions"):
        cosine_similarity(np.ones(2), np.ones(3))


def test_no_thresholds_never_produce_a_pass():
    result = score_identity(np.array([1, 0]), {"a": np.array([1, 0])}, "a")
    assert result["status"] == "uncalibrated"
    assert result["margin"] is None
    assert not result["role_confusion_checked"]


def test_competitor_margin_can_flag_an_apparently_similar_voice():
    result = score_identity(np.array([1, 0]), {"a": np.array([0.9, 0.1]), "b": np.array([1, 0])},
                            "a", Thresholds(self_min=0.8, margin_min=0.05))
    assert result["self_similarity"] > 0.8
    assert result["margin"] < 0
    assert result["status"] == "identity_flagged"


def test_unknown_character_and_invalid_thresholds_are_rejected():
    with pytest.raises(ValueError, match="no reference"):
        score_identity(np.ones(2), {"a": np.ones(2)}, "unknown")
    with pytest.raises(ValueError):
        Thresholds(float("nan"), 0)


def test_retry_budget_and_uncalibrated_report_require_review():
    report = {"identity": {"status": "identity_flagged"}, "content_check": {"status": "not_run"}}
    assert decide_retry(report, 0)["action"] == "verify_voice_mapping_then_regenerate"
    assert decide_retry(report, 2)["action"] == "manual_review"
    assert decide_retry(report, 2)["remaining_retries"] == 0
    report["identity"]["status"] = "uncalibrated"
    assert decide_retry(report)["action"] == "manual_review"
    report["identity"]["status"] = "identity_pass"
    assert decide_retry(report)["action"] == "accept_identity_only"


def test_silent_candidate_never_calls_the_model(tmp_path):
    class NeverCalled:
        metadata = {"test": True}

        def embed(self, path):
            raise AssertionError("Model inference must not run on silence")

    path = write_audio(tmp_path, np.zeros(48000))
    report = evaluate_segment(audio_path=path, character_id="a", references={"a": [path]}, embedder=NeverCalled())
    assert report["identity"]["status"] == "insufficient_audio"
    assert report["identity"]["self_similarity"] is None
    assert report["retry_suggestion"]["action"] == "manual_review"


def test_clipping_cannot_be_reported_as_accepted(tmp_path):
    class FixedEmbedding:
        metadata = {"test": True}

        def embed(self, path):
            _, info = read_audio(path)
            return np.array([1, 0]), info, False

    path = write_audio(tmp_path, np.sign(tone()))
    report = evaluate_segment(audio_path=path, character_id="a", references={"a": [path]},
                              embedder=FixedEmbedding(), thresholds=Thresholds(0.5, 0))
    assert report["identity"]["status"] == "needs_review"
    assert report["retry_suggestion"]["action"] == "manual_review"
