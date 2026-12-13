"""Audio loading and conservative checks before speaker inference."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from math import gcd
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly
import soundfile as sf

SAMPLE_RATE = 16000
MIN_DURATION = 2.0
MIN_ACTIVE_DURATION = 1.0
MAX_DURATION = 60.0


@dataclass(frozen=True)
class AudioInfo:
    path: str
    original_sample_rate: int
    original_channels: int
    selected_channel: int
    sample_rate: int
    duration_seconds: float
    rms: float
    peak: float
    clipping_ratio: float
    energy_active_seconds: float
    warnings: list[str]

    @property
    def has_enough_audio(self) -> bool:
        return self.duration_seconds >= MIN_DURATION and self.energy_active_seconds >= MIN_ACTIVE_DURATION

    @property
    def can_probe_short(self) -> bool:
        return (.8 <= self.duration_seconds < MIN_DURATION
                and self.energy_active_seconds >= .5 and "possible_clipping" not in self.warnings)

    def to_dict(self) -> dict:
        return {**asdict(self), "has_enough_audio": self.has_enough_audio,
                "can_probe_short": self.can_probe_short}


def read_audio(path: str | Path) -> tuple[np.ndarray, AudioInfo]:
    path = Path(path).expanduser().resolve()
    header = sf.info(path)
    if header.samplerate <= 0 or header.frames == 0:
        raise ValueError(f"Audio is empty or has an invalid sample rate: {path}")
    if header.duration > MAX_DURATION:
        raise ValueError(f"Split audio into segments of at most {MAX_DURATION:g} seconds: {path}")
    channels, sample_rate = sf.read(path, dtype="float32", always_2d=True)
    if not np.isfinite(channels).all():
        raise ValueError(f"Audio contains NaN or infinity: {path}")
    channel_rms = np.sqrt(np.mean(channels.astype(np.float64) ** 2, axis=0))
    selected = int(np.argmax(channel_rms))
    waveform = channels[:, selected]
    warnings = []
    if channels.shape[1] > 1:
        warnings.append("multichannel_selected_highest_rms_channel")
    clipping_ratio = float(np.mean(np.abs(waveform) >= 0.999))
    peak = float(np.max(np.abs(waveform)))
    if sample_rate != SAMPLE_RATE:
        divisor = gcd(sample_rate, SAMPLE_RATE)
        waveform = resample_poly(waveform, SAMPLE_RATE // divisor, sample_rate // divisor)
        warnings.append("resampled_to_16000_hz")
    waveform = np.ascontiguousarray(waveform, dtype=np.float32)
    rms = float(np.sqrt(np.mean(waveform.astype(np.float64) ** 2)))
    # Energy activity is only an input diagnostic, not a speech/music detector.
    frame_size = SAMPLE_RATE // 50
    padded = np.pad(waveform, (0, (-len(waveform)) % frame_size))
    frame_rms = np.sqrt(np.mean(padded.reshape(-1, frame_size).astype(np.float64) ** 2, axis=1))
    active = float(np.sum(frame_rms > max(1e-4, rms * 0.1)) * frame_size / SAMPLE_RATE)
    active = min(active, len(waveform) / SAMPLE_RATE)
    duration = len(waveform) / SAMPLE_RATE
    if duration < MIN_DURATION:
        warnings.append("short_audio")
    if active < MIN_ACTIVE_DURATION:
        warnings.append("insufficient_energy_activity")
    if clipping_ratio > 0.01:
        warnings.append("possible_clipping")
    info = AudioInfo(str(path), sample_rate, channels.shape[1], selected,
                     SAMPLE_RATE, duration, rms, peak, clipping_ratio, active, warnings)
    return waveform, info
