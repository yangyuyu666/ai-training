"""Download the pinned offline SenseVoice int8 model. No remote Python code."""
from hashlib import file_digest
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from urllib.request import urlopen
import tarfile
import sys
from http.client import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from voice_quality.sensevoice import FILES, MODEL_DIR as DEST


NAME = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
REV = "2365baeacb507f821a0c8120fcee3d484dba7a07"
BASE = f"https://huggingface.co/csukuangfj/{NAME}/resolve/{REV}"
RELEASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2"


def check(path):
    with path.open("rb") as f:
        digest = file_digest(f, "sha256").hexdigest()
    print(path.name, digest, flush=True)
    return digest == FILES[path.name]


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=DEST) as tmp:
        missing = [n for n in FILES if not (DEST / n).is_file() or not check(DEST / n)]
        if not missing:
            return
        if "model.int8.onnx" in missing:
            try:
                print("Downloading sherpa-onnx SenseVoice INT8 release...", flush=True)
                with urlopen(RELEASE, timeout=60) as source, tarfile.open(fileobj=source, mode="r|bz2") as archive:
                    for item in archive:
                        name = Path(item.name).name
                        if name in missing and item.isfile():
                            with archive.extractfile(item) as src, (Path(tmp)/name).open("wb") as out:
                                shutil.copyfileobj(src, out)
            except (OSError, tarfile.TarError, HTTPException, EOFError) as exc:
                print("Release download failed:", exc, flush=True)
        for name in missing:
            path = Path(tmp) / name
            if path.is_file() and check(path):
                continue
            print("Downloading pinned Hugging Face file:", name, flush=True)
            with urlopen(f"{BASE}/{name}", timeout=60) as source, path.open("wb") as out:
                shutil.copyfileobj(source, out, 1024*1024)
            if not check(path):
                raise ValueError("Bad file hash: " + name)
        for name in missing:
            (Path(tmp)/name).replace(DEST/name)


if __name__ == "__main__":
    main()
