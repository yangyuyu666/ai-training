"""Build C11's read-only measurements for the local audition library."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from voice_quality.auditions import build_library
from voice_quality.casting import analyze
from voice_quality.embedder import CampPlusEmbedder
from voice_quality.sensevoice import SenseVoice


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        result = analyze(build_library(), CampPlusEmbedder(), SenseVoice(), directory)
    output = ROOT / "reports/casting/voice_features.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf8")
    for name, row in result.items():
        print(name, row["hz"], row["span"], row["pace"], max(row["similarity"].values()))
