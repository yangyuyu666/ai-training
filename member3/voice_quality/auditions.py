"""Prepare a local listening library from approved demo files, outside the review database."""
from base64 import b64encode
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

import soundfile as sf

from .audio import read_audio, SAMPLE_RATE

ROOT = Path(__file__).resolve().parents[1]
# Two specific whole utterances per speaker from the local calibration manifest.
EXTRA = {
    "0261": ("0077", "0059"), "0784": ("0023", "0058"), "0375": ("0089", "0008"),
    "0434": ("0080", "0035"), "0623": ("0109", "0089"), "0609": ("0060", "0021"),
    "0544": ("0039", "0018"), "0273": ("0002", "0012"),
    "0267": ("0108", "0087"), "0671": ("0080", "0024"), "0009": ("0047", "0034"),
    "0502": ("0074", "0022"), "0379": ("0054", "0087"), "0539": ("0018", "0081"),
    "0382": ("0035", "0008"), "0122": ("0015", "0089"),
}


def pcm(samples, rate):
    stream = BytesIO()
    sf.write(stream, samples, rate, format="WAV", subtype="PCM_16")
    return stream.getvalue()


def add_clip(audio, voice, kind, label, text, raw, expected=None):
    key = sha256(raw).hexdigest()
    if expected and key != expected:
        raise ValueError("Audition audio hash mismatch: " + voice["id"])
    if any(c["hash"] == key for c in voice["clips"]):
        return
    audio[key] = b64encode(raw).decode("ascii")
    voice["clips"].append(dict(hash=key, kind=kind, label=label, text=text,
                               duration=round(sf.info(BytesIO(raw)).duration, 3)))


def build_library(root=ROOT):
    data = root / "data"
    corpus = data / "raw/aishell3"
    member = root.parent / "member2"
    if not (member / "demo/baseline-results.json").is_file():
        member = root / ".cache/member2"
    backend = member / "voice_backend"

    def load(path):
        return json.loads(path.read_text(encoding="utf-8-sig"))

    info = {cols[0]: cols[1:3] for line in (corpus / "spk-info.txt").read_text(encoding="utf8").splitlines()
            if len(cols := line.split()) >= 3 and cols[0].startswith("SSB")}
    audio, voices, refs = {}, {}, {}

    def register(key, code):
        age, sex = info.get(code, ("", ""))
        gender = {"male": "男声", "female": "女声"}.get(sex, "")
        voices[key] = dict(id=code, gender=gender, age=age, voice_id=key if key in profiles else None,
                           role="", clips=[])
        return voices[key]

    profiles = load(backend / "profiles.example.json")
    for key in ("narrator", "aishell_ssb1020", "aishell_ssb0863", "aishell_ssb0590", "aishell_ssb1593"):
        profile = profiles[key]
        code = key.split("_")[-1].upper() if key != "narrator" else "CosyVoice"
        voice = register(key, code)
        name = Path(profile["reference_wav"]).name
        raw = (backend / "references" / name).read_bytes()
        refs[key] = sha256(raw).hexdigest()
        add_clip(audio, voice, "ref", "参考原音", profile["transcript"], raw)

    # Use the clean baseline MP3, never the fault-injected retry archive.
    baseline = member / "demo"
    wave, rate = sf.read(baseline / "four-voice-baseline.mp3", dtype="float32")
    cursor = 0
    for segment in load(baseline / "baseline-results.json")["segments"]:
        c = segment["candidates"][0]
        key = c["voice_id"]
        if refs[key] != c["reference_sha256"] or c["sample_rate"] != rate:
            raise ValueError("Baseline profile or sample rate changed")
        end = cursor + round(c["duration_seconds"] * rate)
        add_clip(audio, voices[key], "same", "同句合成", c["synthesis_text"], pcm(wave[cursor:end], rate))
        cursor = end + rate // 4
    if end != len(wave):
        raise ValueError("Unexpected baseline audio length")

    for version in (1, 2):
        report = root / f"reports/live/chidao/job-v{version}.json"
        if not report.exists():
            continue  # Private candidate WAVs are optional for the public audition library.
        for row in load(report)["results"]:
            c = row["candidate"]
            key, digest = c["voice_id"], c["sha256"]
            if refs[key] != c["reference_sha256"] or digest != row["audio_sha256"]:
                raise ValueError("Chidao profile or audio changed")
            voice = voices[key]
            voice["role"] = c["role"]
            label = "《迟到》"
            if c["role"] == "张三":
                label = "第二版重音" if version == 2 else ("第一版降速" if c["speed"] == .9 else "初次合成")
            raw = (root / ".cache/replay-audio" / (digest + ".wav")).read_bytes()
            add_clip(audio, voice, "book", label, c["synthesis_text"], raw, digest)

    manifest = {Path(r["path"]).stem: r for r in load(data / "aishell3_calibration.json")["records"]}
    for speaker, ids in EXTRA.items():
        code = "SSB" + speaker
        voice = register(code, code)
        for n, suffix in enumerate(ids, 1):
            row = manifest[code + suffix]
            path = corpus / row["path"]
            if row["speaker"] != code or sha256(path.read_bytes()).hexdigest() != row["sha256"]:
                raise ValueError("Unexpected AISHELL-3 sample: " + code)
            wave, meta = read_audio(path)
            # Match preview levels without changing the source or the analysis inputs.
            gain = min(.05 / max(meta.rms, 1e-6), .95 / max(abs(wave).max(), 1e-6))
            add_clip(audio, voice, "extra", f"录音 {n}", path.stem, pcm(wave * gain, SAMPLE_RATE))
    return dict(voices=list(voices.values()), audio=audio)
