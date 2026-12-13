"""Offline Mandarin transcription using a single reusable sherpa-onnx recognizer."""

from hashlib import file_digest
from pathlib import Path

from .audio import SAMPLE_RATE

MODEL_DIR = Path(__file__).resolve().parents[1] / ".models/sensevoice"
FILES = {"tokens.txt": "f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc",
         "model.int8.onnx": "c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51"}


class SenseVoice:
    def __init__(self, threads: int = 2):
        if threads < 1:
            raise ValueError("threads must be positive")
        for name, digest in FILES.items():
            path = MODEL_DIR / name
            if not path.is_file():
                raise FileNotFoundError("Missing SenseVoice files. Run python scripts/prepare_sensevoice.py")
            with path.open("rb") as stream:
                if file_digest(stream, "sha256").hexdigest() != digest:
                    raise ValueError(f"Invalid {name}. Run python scripts/prepare_sensevoice.py")
        import sherpa_onnx
        self.metadata = {"model_id": "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17",
                         "sha256": FILES, "runtime": sherpa_onnx.__version__,
                         "language": "zh", "provider": "cpu", "use_itn": False}
        self.recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(MODEL_DIR / "model.int8.onnx"), tokens=str(MODEL_DIR / "tokens.txt"),
            language="zh", provider="cpu", use_itn=False, num_threads=threads,
        )

    def transcribe(self, waveform) -> str:
        stream = self.recognizer.create_stream()
        stream.accept_waveform(SAMPLE_RATE, waveform)
        self.recognizer.decode_stream(stream)
        return stream.result.text.strip()
