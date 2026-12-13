"""Fetch a reproducible subset of AISHELL-3 for local evaluation only."""
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict
import random
from hashlib import sha256
import json
from pathlib import Path
import time

import httpx

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "data/raw/aishell3"
REV = "f20d5db4a31fe779ef07bb1af4ea92da5c786622"
REPO = "AISHELL/AISHELL-3"
BASE = f"https://huggingface.co/datasets/{REPO}/resolve/{REV}/"


def fetch(client, path):
    target = DEST / path
    if target.exists():
        return target
    url = f"https://huggingface.co/api/datasets/{REPO}/revision/{REV}" if path == "index.json" else BASE + path
    for attempt in range(3):
        try:
            response = client.get(url)
            response.raise_for_status()
            data = response.content
            if path.endswith(".wav") and not data.startswith(b"RIFF"):
                raise ValueError("Missing WAV header")
            if path == "index.json" and response.json()["sha"] != REV:
                raise ValueError("Unexpected dataset revision")
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(target.suffix + ".tmp")
            tmp.write_bytes(data)
            tmp.replace(target)
            return target
        except (httpx.HTTPError, ValueError) as exc:
            if attempt == 2:
                raise RuntimeError(f"Download failed for {path}: {type(exc).__name__}") from None
            time.sleep(2 ** attempt)


def select():
    rng = random.Random(20261212)
    voices = {}
    for line in (DEST / "spk-info.txt").read_text(encoding="utf-8-sig").splitlines():
        if line.startswith("SSB"):
            fields = line.split()
            voices[fields[0]] = fields[2]
    texts = {}
    for part in ["test", "train"]:
        for line in (DEST / part / "content.txt").read_text(encoding="utf-8-sig").splitlines():
            fields = line.split()
            if fields:
                texts[fields[0]] = "".join(fields[1::2])
    pool, short = defaultdict(list), []
    skip = {"SSB1020", "SSB0590", "SSB0863", "SSB1593"}
    for file in json.loads((DEST / "index.json").read_bytes())["siblings"]:
        path = file["rfilename"]
        if not path.endswith(".wav"):
            continue
        speaker = Path(path).parent.name
        if speaker in skip:
            continue
        text = texts.get(Path(path).name, "")
        if path.startswith("train/") and 10 <= len(text) <= 18:
            pool[speaker].append(path)
        if path.startswith("test/") and 1 <= len(text) <= 2:
            short.append(path)
    records, used = [], set()

    def add(path, split, role):
        key = sha256(texts[Path(path).name].encode()).hexdigest()
        if key in used:
            return False
        used.add(key)
        records.append(dict(path=path, speaker=Path(path).parent.name, split=split, role=role, text_hash=key))
        return True

    for gender in ("female", "male"):
        choices = sorted(k for k, v in pool.items() if voices.get(k) == gender and len(v) >= 10)
        for i, speaker in enumerate(rng.sample(choices, 16)):
            split = "calibration" if i < 8 else "test"
            external = i % 8 >= 6
            paths = sorted(pool[speaker])
            rng.shuffle(paths)
            count = 0
            for path in paths:
                role = "outsider" if external else ("reference" if count == 0 else "probe")
                count += add(path, split, role)
                if count == (5 if external else 6):
                    break
            if count != (5 if external else 6):
                raise ValueError("Not enough distinct scripts for a speaker")
    remaining = 16
    for path in rng.sample(sorted(short), len(short)):
        remaining -= add(path, "short", "short")
        if remaining == 0:
            break
    return records


def main():
    with httpx.Client(timeout=35, follow_redirects=True) as client, ThreadPoolExecutor(6) as pool:
        manifest = ROOT / "data/aishell3_calibration.json"
        # The audition library also needs the speaker table on fresh clones.
        fetch(client, "spk-info.txt")
        if not manifest.exists():
            files = ["index.json", "test/content.txt", "train/content.txt"]
            for f in pool.map(lambda p: fetch(client, p), files):
                print(f.name, f.stat().st_size, flush=True)
        records = json.loads(manifest.read_bytes())["records"] if manifest.exists() else select()
        def download(row):
            path = row["path"]
            if not path.endswith(".wav") or not (DEST / path).resolve().is_relative_to(DEST.resolve()):
                raise ValueError("Invalid dataset path")
            audio = fetch(client, path)
            digest = sha256(audio.read_bytes()).hexdigest()
            if row.get("sha256", digest) != digest:
                raise ValueError("Hash mismatch: " + path)
            row["sha256"] = digest
        for i, _ in enumerate(pool.map(download, records), 1):
            if i % 20 == 0:
                print(i, "/", len(records), flush=True)
        if not manifest.exists():
            manifest.write_text(json.dumps(dict(source=BASE, seed=20261212, records=records),
                                           indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
