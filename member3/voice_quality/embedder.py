"""Local CAM++ inference with Kaldi-compatible features and content-addressed cache."""

from __future__ import annotations

import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
from uuid import uuid4

import kaldi_native_fbank as knf
import numpy as np
import torch

from .audio import AudioInfo, SAMPLE_RATE, read_audio
from .scoring import normalize

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL = ROOT / ".models/campplus_cn_common.bin"


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def extract_fbank(waveform: np.ndarray) -> np.ndarray:
    options = knf.FbankOptions()
    options.frame_opts.samp_freq = SAMPLE_RATE
    options.frame_opts.dither = 0
    options.frame_opts.snip_edges = True
    options.frame_opts.frame_length_ms = 25
    options.frame_opts.frame_shift_ms = 10
    options.frame_opts.window_type = "povey"
    options.mel_opts.num_bins = 80
    options.mel_opts.low_freq = 20
    options.mel_opts.high_freq = 0
    options.use_energy = False
    bank = knf.OnlineFbank(options)
    bank.accept_waveform(SAMPLE_RATE, waveform.tolist())
    bank.input_finished()
    if bank.num_frames_ready < 2:
        raise ValueError("Audio is too short to extract filterbank features.")
    features = np.stack([bank.get_frame(i) for i in range(bank.num_frames_ready)])
    return np.ascontiguousarray(features - features.mean(axis=0, keepdims=True), dtype=np.float32)


class CampPlusEmbedder:
    def __init__(self, model_path: str | Path = DEFAULT_MODEL, cache_dir: str | Path | None = None,
                 device: str = "cpu", threads: int = 2) -> None:
        self.model_path = Path(model_path).expanduser().resolve()
        self.cache_dir = Path(cache_dir) if cache_dir else ROOT / ".cache/embeddings"
        if not self.model_path.is_file():
            raise FileNotFoundError("CAM++ weights are missing. Run python scripts/prepare_assets.py first.")
        if device not in ("cpu", "cuda") or threads < 1:
            raise ValueError("device must be cpu/cuda and threads must be positive.")
        if device == "cuda" and not torch.cuda.is_available():
            raise ValueError("CUDA was requested, but no CUDA device is available.")
        self.device = device
        self.threads = threads
        source_manifest = ROOT / "voice_quality/vendor/SOURCE.json"
        self.metadata = {
            "model_id": "iic/speech_campplus_sv_zh-cn_16k-common",
            "model_revision": "v1.0.0",
            "model_sha256": file_sha256(self.model_path),
            "architecture_sha256": file_sha256(ROOT / "voice_quality/vendor/campplus/DTDNN.py"),
            "layers_sha256": file_sha256(ROOT / "voice_quality/vendor/campplus/layers.py"),
            "architecture_commit": json.loads(source_manifest.read_text(encoding="utf-8"))["commit"],
            "frontend": "kaldi-native-fbank-80-mean-norm-povey25ms10ms-snip-v1",
            "frontend_version": version("kaldi-native-fbank"),
            "torch_version": torch.__version__,
            "preprocessing": "16k-resample-poly-highest-rms-channel-v1",
            "embedding_size": 192,
            "device": device,
        }
        self._model = None

    def _load_model(self) -> None:
        if self._model is not None:
            return
        from .vendor.campplus.DTDNN import CAMPPlus

        torch.set_num_threads(self.threads)
        model = CAMPPlus(feat_dim=80, embedding_size=192, memory_efficient=False)
        state = torch.load(self.model_path, map_location="cpu", weights_only=True)
        model.load_state_dict(state, strict=True)
        self._model = model.to(self.device).eval()

    def embed(self, path: str | Path) -> tuple[np.ndarray, AudioInfo, bool]:
        waveform, info = read_audio(path)
        if not info.has_enough_audio:
            raise ValueError(f"Audio has insufficient duration/activity for speaker inference: {path}")
        return self._vector(waveform, info)

    def short_probe(self, path: str | Path) -> np.ndarray:
        """Diagnostic vector only. Never use this path to enroll a speaker."""
        waveform, info = read_audio(path)
        if not info.can_probe_short:
            raise ValueError("Expected a usable short diagnostic probe")
        return self._vector(waveform, info)[0]

    def _vector(self, waveform, info):
        signature = json.dumps(self.metadata, sort_keys=True).encode("utf-8")
        key = hashlib.sha256(signature + waveform.tobytes()).hexdigest()
        cache_path = self.cache_dir / (key + ".npy")
        if cache_path.exists():
            try:
                vector = normalize(np.load(cache_path, allow_pickle=False))
                if vector.shape == (192,):
                    return vector, info, True
            except (OSError, ValueError, EOFError):
                pass
        self._load_model()
        features = torch.from_numpy(extract_fbank(waveform)).unsqueeze(0).to(self.device)
        with torch.inference_mode():
            vector = normalize(self._model(features).squeeze(0).cpu().numpy())
        if vector.shape != (192,):
            raise ValueError("CAM++ returned an unexpected embedding dimension.")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        # Keep the atomic staging name short even inside deep Windows temp paths.
        temporary = self.cache_dir / (uuid4().hex + ".tmp")
        try:
            with temporary.open("wb") as stream:
                np.save(stream, vector, allow_pickle=False)
            os.replace(temporary, cache_path)
        finally:
            temporary.unlink(missing_ok=True)
        return vector, info, False
