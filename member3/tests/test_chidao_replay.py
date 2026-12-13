"""Checks for the replay harness that don't require B, FFmpeg or model weights."""
from io import BytesIO

import numpy as np
import pytest
import soundfile as sf

from scripts.replay_chidao import check_sequence, double_line, exercise, export_audio


def wav(samples):
    out = BytesIO()
    sf.write(out, samples, 24000, format="WAV", subtype="PCM_16")
    return out.getvalue()


def test_repeat_fixture_preserves_both_copies():
    samples = np.arange(12000, dtype="int16")
    result, rate = sf.read(BytesIO(double_line(wav(samples))), dtype="int16")
    assert rate == 24000
    np.testing.assert_array_equal(result, np.r_[samples, np.zeros(6000), samples])


def test_chapter_check_accepts_level_change_but_rejects_wrong_take_or_order():
    a, b, other = np.random.default_rng(17).uniform(-.35, .35, (3, 24000))
    chapter = wav(np.r_[a * 1.3, np.zeros(6000), b * .8])
    assert min(check_sequence(chapter, [wav(a), wav(b)])) > .999
    for selected in ((b, a), (a, other)):
        with pytest.raises(ValueError, match="selected take"):
            check_sequence(chapter, list(map(wav, selected)))
    with pytest.raises(ValueError, match="Truncated"):
        check_sequence(wav(a), [wav(a), wav(b)])


def test_scripted_approvals_never_use_a_network_client():
    with pytest.raises(ValueError, match="in-process"):
        exercise(object(), {}, "v1", {}, None, None, None, None)


def test_preview_is_local_and_tagged_separately(tmp_path):
    time = np.arange(24000) / 24000
    clips = [wav(.1 * np.sin(2 * np.pi * hz * time)) for hz in (250, 500)]
    result = export_audio(None, "local", "test", 2.25, clips, tmp_path, preview=True)
    assert set(result) == {"test.wav", "test.mp3"}
    for name, metadata in result.items():
        assert metadata["source"] == "soundfile_preview"
        assert (tmp_path / name).is_file()
        assert min(metadata["selected_take_correlations"]) > .99
