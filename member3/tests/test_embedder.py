"""Actual model integration checks, run after public assets have been prepared."""

from pathlib import Path

import numpy as np
import pytest

from voice_quality.embedder import CampPlusEmbedder, DEFAULT_MODEL, extract_fbank
from voice_quality.scoring import cosine_similarity

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(not DEFAULT_MODEL.exists(), reason="Run scripts/prepare_assets.py for model integration checks")
def test_real_model_cache_and_official_labeled_examples(tmp_path):
    model = CampPlusEmbedder(cache_dir=tmp_path)
    path = ROOT / "data/raw/speaker1_a_cn_16k.wav"
    first, _, cached = model.embed(path)
    assert not cached
    second, _, cached = model.embed(path)
    assert cached
    assert first.shape == (192,)
    assert np.linalg.norm(first) == pytest.approx(1, abs=1e-6)
    np.testing.assert_allclose(first, second, atol=1e-6)
    # A malformed cache must be recomputed instead of silently yielding a score.
    for corrupt_content in (b"broken", b""):
        next(tmp_path.glob("*.npy")).write_bytes(corrupt_content)
        recovered, _, cached = model.embed(path)
        assert not cached
        np.testing.assert_allclose(first, recovered, atol=1e-6)
    same, _, _ = model.embed(ROOT / "data/raw/speaker1_b_cn_16k.wav")
    different, _, _ = model.embed(ROOT / "data/raw/speaker2_a_cn_16k.wav")
    assert cosine_similarity(first, same) > cosine_similarity(first, different)


def test_filterbank_is_80_dimensional_and_mean_normalized():
    signal = (0.05 * np.sin(np.arange(16000 * 2) * 0.1)).astype(np.float32)
    features = extract_fbank(signal)
    assert features.shape[1] == 80
    assert features.dtype == np.float32
    assert np.isfinite(features).all()
    np.testing.assert_allclose(features.mean(axis=0), 0, atol=1e-4)
