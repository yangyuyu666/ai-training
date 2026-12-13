"""C11 feature extraction and read-only exports."""
import json
from pathlib import Path

import numpy as np
import pytest

from voice_quality.casting import pitch_frames, attach_casting


def test_pitch_unvoiced_and_harmonics():
    t = np.arange(16000) / 16000
    assert len(pitch_frames(np.zeros_like(t))) == 0
    for hz in (98, 180, 241):
        tone = np.sin(2*np.pi*t*hz) + .42*np.sin(4*np.pi*t*hz)
        assert np.median(pitch_frames(tone)) == pytest.approx(hz, abs=2)


def test_library_scores_are_symmetric_and_bound():
    root = Path(__file__).resolve().parents[1]
    profile = root / "reports/casting/voice_features.json"
    if not profile.exists():
        pytest.skip("Run scripts/prepare_casting.py to check the measured local library")
    scores = json.loads(profile.read_bytes())
    assert len(scores) == 21
    for name, data in scores.items():
        assert set(data["similarity"]) == set(scores) - {name}
        assert data["pace"] > 0 and data["hz"] > 0 and data["span"] >= 0
        assert "embedding" not in data and "vector" not in data
        for other, score in data["similarity"].items():
            assert -1 <= score <= 1 and scores[other]["similarity"][name] == score


def test_casting_rejects_stale_recording(tmp_path):
    folder = tmp_path / "reports/casting"
    folder.mkdir(parents=True)
    (folder / "voice_features.json").write_text('{"CosyVoice":{"hashes":["original"]}}')
    with pytest.raises(ValueError, match="library changed"):
        attach_casting(dict(voices=[dict(id="CosyVoice", clips=[dict(kind="ref", hash="changed")])]), tmp_path)
