import argparse
import hashlib
import json
import os
import re
import sys
import wave
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import perf_counter, sleep


ROOT = Path(__file__).resolve().parents[1]
PROMPT_PREFIX = "You are a helpful assistant."
PROMPT_END = "<|endofprompt|>"
EMOTIONS = {
    "angry": "愤怒",
    "happy": "开心",
    "sad": "悲伤",
    "fearful": "害怕",
    "surprised": "惊讶",
    "disgusted": "厌恶",
}


@dataclass(frozen=True)
class VoiceProfile:
    reference_wav: Path
    transcript: str
    version: int
    reference_sha256: str
    gender: str | None = None
    label: str | None = None


def publish(source, destination):
    """Wait briefly for a Windows reader to release a newly written file."""
    for delay in (0.05, 0.1, 0.2, 0.4, 0.8, 1.6):
        try:
            os.replace(source, destination)
            return
        except OSError as exc:
            if getattr(exc, "winerror", None) not in (5, 32, 33):
                raise
            sleep(delay)
    os.replace(source, destination)


def read_profiles(path):
    path = Path(path).resolve()
    profiles = {}
    for character_id, record in json.loads(path.read_text(encoding="utf-8-sig")).items():
        reference = (path.parent / record["reference_wav"]).resolve(strict=True)
        if not reference.is_file() or reference.suffix.lower() != ".wav":
            raise ValueError(f"{character_id}: reference_wav must be a WAV file")
        transcript = record["transcript"].strip()
        version = record["version"]
        if not transcript or PROMPT_END in transcript or type(version) is not int or version < 1:
            raise ValueError(f"{character_id}: provide a transcript and a positive integer version")
        digest = hashlib.sha256(reference.read_bytes()).hexdigest()
        gender = record.get("gender")
        if gender not in (None, "female", "male"):
            raise ValueError(f"{character_id}: unsupported speaker gender label")
        label = record.get("label")
        if label is not None:
            if not isinstance(label, str) or not label.strip():
                raise ValueError(f"{character_id}: label must be a nonempty string")
            label = label.strip()
        profiles[character_id] = VoiceProfile(reference, transcript, version, digest, gender, label)
    return profiles


class SegmentSynthesizer:
    """Reuse one CosyVoice model in a single synthesis worker."""

    def __init__(self, profiles, model_dir):
        self.profiles = profiles
        self.model_dir = Path(model_dir).resolve()
        self.model = None
        self.registered = set()

    def _load_model(self):
        if not (self.model_dir / "cosyvoice3.yaml").is_file():
            raise FileNotFoundError(f"CosyVoice 3 model files missing: {self.model_dir}")
        repo = Path(os.getenv("VOICE_BACKEND_COSYVOICE_REPO", ROOT / "CosyVoice")).resolve()
        sys.path[:0] = [str(repo), str(repo / "third_party" / "Matcha-TTS")]
        os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
        os.environ.setdefault("RAYON_NUM_THREADS", "1")
        import torch
        from cosyvoice.cli.cosyvoice import CosyVoice3

        if torch.cuda.is_available():
            torch.cuda.init()
        self.model = CosyVoice3(str(self.model_dir), fp16=torch.cuda.is_available())

    def synthesize_segment(self, segment, output_dir, *, speed=1.0):
        segment_id = segment["segment_id"]
        if not re.fullmatch(r"[A-Za-z0-9_-]+", segment_id):
            raise ValueError("segment_id may contain only letters, digits, underscores and hyphens")
        character_id = segment["character_id"]
        if character_id not in self.profiles:
            raise ValueError(f"{segment_id}: no voice profile for {character_id}")
        profile = self.profiles[character_id]
        text = segment["text"].strip()
        delivery = segment.get("delivery") or {}
        instruction = (delivery.get("instruction") or "").strip()
        emotion = EMOTIONS.get(segment.get("emotion"))
        if not instruction and emotion:
            instruction = f"请用{emotion}的语气说这句话。"
        if not text or PROMPT_END in text or PROMPT_END in instruction:
            raise ValueError(f"{segment_id}: invalid text or delivery instruction")

        load_seconds = None
        if self.model is None:
            loading = perf_counter()
            self._load_model()
            load_seconds = round(perf_counter() - loading, 2)

        import torch

        if torch.cuda.is_available():
            torch.cuda.reset_peak_memory_stats()
        start = perf_counter()
        reference = str(profile.reference_wav)
        speaker_id = None
        if instruction:
            # CosyVoice's cached zero-shot prompt would override this instruction.
            prompt = f"{PROMPT_PREFIX} {instruction}{PROMPT_END}"
            outputs = self.model.inference_instruct2(text, prompt, reference, stream=False, speed=speed)
            mode = "instruct2"
        else:
            speaker_id = f"{character_id}:v{profile.version}:{profile.reference_sha256}"
            if speaker_id not in self.registered:
                prompt = f"{PROMPT_PREFIX}{PROMPT_END}{profile.transcript}"
                self.model.add_zero_shot_spk(prompt, reference, speaker_id)
                self.registered.add(speaker_id)
            outputs = self.model.inference_zero_shot(
                text, "", "", zero_shot_spk_id=speaker_id, stream=False, speed=speed
            )
            mode = "zero_shot"

        chunks = [result["tts_speech"].cpu() for result in outputs]
        if not chunks:
            raise RuntimeError(f"{segment_id}: CosyVoice returned no audio")
        speech = torch.cat(chunks, dim=-1)
        if not speech.numel() or not torch.isfinite(speech).all():
            raise RuntimeError(f"{segment_id}: CosyVoice returned invalid or silent audio")
        peak = speech.abs().max().item()
        if peak == 0:
            raise RuntimeError(f"{segment_id}: CosyVoice returned silent audio")
        if peak > 0.99:
            speech = speech * (0.99 / peak)
        output_dir = Path(output_dir).resolve()
        output_dir.mkdir(parents=True, exist_ok=True)
        audio_path = output_dir / f"{segment_id}.wav"
        if speech.ndim != 2 or speech.shape[0] != 1 or self.model.sample_rate != 24000:
            raise RuntimeError(f"{segment_id}: expected mono 24 kHz audio")
        pcm = (speech.float() * 32768).round().clamp(-32768, 32767).to(torch.int16)
        temp = NamedTemporaryFile(dir=output_dir, suffix=".part", delete=False)
        temporary_path = Path(temp.name)
        try:
            # Write to the existing handle. Reopening a new file can fail on Windows.
            with temp, wave.open(temp, "wb") as wav:
                wav.setparams((1, 2, self.model.sample_rate, 0, "NONE", "not compressed"))
                wav.writeframes(pcm.numpy().astype("<i2", copy=False).tobytes())
            publish(temporary_path, audio_path)
        finally:
            temporary_path.unlink(missing_ok=True)
        return {
            "segment_id": segment_id,
            "character_id": character_id,
            "text": text,
            "emotion": segment.get("emotion"),
            "instruction": instruction or None,
            "script_version": segment.get("script_version"),
            "voice_profile_version": profile.version,
            "reference_sha256": profile.reference_sha256,
            "model": self.model_dir.name,
            "mode": mode,
            "zero_shot_spk_id": speaker_id,
            "audio_path": str(audio_path),
            "sample_rate": self.model.sample_rate,
            "duration_seconds": speech.shape[-1] / self.model.sample_rate,
            "elapsed_seconds": round(perf_counter() - start, 2),
            "model_load_seconds": load_seconds,
            "peak_cuda_mib": round(torch.cuda.max_memory_allocated() / 2**20, 1) if torch.cuda.is_available() else None,
        }


def main():
    parser = argparse.ArgumentParser(description="Synthesize an ordered list of CosyVoice 3 segments.")
    parser.add_argument("profiles", type=Path)
    parser.add_argument("script", type=Path)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--model-dir", type=Path, default=ROOT / "CosyVoice/pretrained_models/Fun-CosyVoice3-0.5B")
    args = parser.parse_args()
    try:
        synthesizer = SegmentSynthesizer(read_profiles(args.profiles), args.model_dir)
        segments = json.loads(args.script.read_text(encoding="utf-8-sig"))
        ids = [segment["segment_id"].casefold() for segment in segments]
        if not ids or len(set(ids)) != len(ids):
            raise ValueError("script must contain at least one segment and unique segment IDs")
        args.output_dir.mkdir(parents=True, exist_ok=False)
        for segment in segments:
            print(f"Synthesizing {segment['segment_id']}", file=sys.stderr, flush=True)
            result = synthesizer.synthesize_segment(segment, args.output_dir)
            with (args.output_dir / "segments.jsonl").open("a", encoding="utf-8") as manifest:
                manifest.write(json.dumps(result, ensure_ascii=False) + "\n")
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        parser.exit(1, f"Synthesis failed: {error}\n")


if __name__ == "__main__":
    main()
