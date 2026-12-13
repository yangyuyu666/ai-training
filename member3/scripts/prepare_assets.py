"""Download public CAM++ weights, upstream architecture, and labeled demo audio.

No GitHub credential is required. Downloads are restricted to public upstream
resources, use temporary files, and record SHA-256 hashes for reproducibility.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
MODEL_ID = "iic/speech_campplus_sv_zh-cn_16k-common"
REVISION = "v1.0.0"


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "audiobook-member3/0.1"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


def save_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def save_json(path: Path, value: object) -> None:
    save_bytes(path, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def download(url: str, path: Path) -> dict:
    if not path.exists():
        print(f"Downloading {path.relative_to(ROOT)}", flush=True)
        save_bytes(path, fetch(url))
    data = path.read_bytes()
    return {
        "path": path.relative_to(ROOT).as_posix(),
        "url": url,
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
    }


def main() -> None:
    vendor_dir = ROOT / "voice_quality/vendor"
    source_path = vendor_dir / "SOURCE.json"
    if source_path.exists():
        commit = json.loads(source_path.read_text(encoding="utf-8"))["commit"]
    else:
        metadata = json.loads(fetch("https://api.github.com/repos/modelscope/3D-Speaker/commits/main"))
        commit = metadata["sha"]
    base = f"https://raw.githubusercontent.com/modelscope/3D-Speaker/{commit}"
    source_files = []
    for name in ("DTDNN.py", "layers.py"):
        url = f"{base}/speakerlab/models/campplus/{name}"
        path = vendor_dir / "campplus" / name
        if not path.exists():
            content = fetch(url)
            if name == "DTDNN.py":
                content = content.replace(b"from speakerlab.models.campplus.layers import", b"from .layers import")
            save_bytes(path, content)
        source_files.append(download(url, path))
    license_entry = download(f"{base}/LICENSE", vendor_dir / "LICENSE-3D-Speaker")
    save_json(source_path, {
        "repository": "https://github.com/modelscope/3D-Speaker",
        "commit": commit,
        "license": "Apache-2.0",
        "modifications": ["DTDNN.py uses a relative import for the vendored layers module."],
        "files": source_files + [license_entry],
        "hash_note": "Hashes identify the local files after the documented import adjustment.",
    })

    def model_url(file_path: str) -> str:
        query = urllib.parse.urlencode({"Revision": REVISION, "FilePath": file_path})
        return f"https://modelscope.cn/api/v1/models/{MODEL_ID}/repo?{query}"

    weight = download(model_url("campplus_cn_common.bin"), ROOT / ".models/campplus_cn_common.bin")
    entries = []
    for filename, speaker in (("speaker1_a_cn_16k.wav", "speaker1"),
                              ("speaker1_b_cn_16k.wav", "speaker1"),
                              ("speaker2_a_cn_16k.wav", "speaker2")):
        entry = download(model_url("examples/" + filename), ROOT / "data/raw" / filename)
        entry["speaker_id"] = speaker
        entries.append(entry)
    save_json(ROOT / "data/download_manifest.json", {
        "model_id": MODEL_ID,
        "model_revision": REVISION,
        "model_license_as_listed": "Apache-2.0",
        "source": "https://modelscope.cn/models/iic/speech_campplus_sv_zh-cn_16k-common",
        "purpose": "Official labeled examples for an inference smoke test; not a validation corpus.",
        "weights": weight,
        "audio": entries,
    })
    print("Assets ready. Model weights and WAV files are ignored by Git.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Asset preparation failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
