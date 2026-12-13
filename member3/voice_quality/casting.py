"""Extract acoustic evidence for offline casting. Only aggregate statistics leave the builder."""
from base64 import b64decode
from hashlib import sha256
from pathlib import Path
import json

import numpy as np

from .audio import SAMPLE_RATE, read_audio
from .content import normalize_text
from .scoring import normalize


def pitch_frames(samples):
    """First strong local peak of the normalized correlation, 40 ms frames every 10 ms."""
    frames = np.lib.stride_tricks.sliding_window_view(samples, 640)[::160].astype(float)
    frames -= frames.mean(axis=1, keepdims=True)
    power = np.sum(frames ** 2, axis=1)
    frames = frames[power > max(1e-6, np.max(power) * .01)]
    if not len(frames):
        return np.array([])
    lags = np.arange(39, 232)
    cum = np.pad(np.cumsum(frames * frames, axis=1), ((0, 0), (1, 0)))
    den = np.sqrt(cum[:, 640-lags] * (cum[:, -1:] - cum[:, lags]))
    corr = np.fft.irfft(abs(np.fft.rfft(frames, n=1024))**2)[:, lags] / np.maximum(den, 1e-10)
    mid = corr[:, 1:-1]
    peaks = ((mid > corr[:, :-2]) & (mid >= corr[:, 2:]) &
             (mid >= np.maximum(.55, .90 * mid.max(axis=1, keepdims=True))))
    return SAMPLE_RATE / lags[1:-1][peaks[peaks.any(axis=1)].argmax(axis=1)]


def analyze(library, model, recognizer, directory):
    vectors, features = {}, {}
    for voice in library["voices"]:
        refs = [c for c in voice["clips"] if c["kind"] in ("ref", "extra")]
        speaker, pitch, lengths, seconds = [], [], 0, 0
        for c in refs:
            raw = b64decode(library["audio"][c["hash"]], validate=True)
            if sha256(raw).hexdigest() != c["hash"]:
                raise ValueError("Audition hash mismatch")
            path = Path(directory) / (c["hash"] + ".wav")
            path.write_bytes(raw)
            vector, meta, _ = model.embed(path)
            speaker.append(vector)
            wave, _ = read_audio(path)
            pitch.extend(pitch_frames(wave))
            text = c["text"] if c["kind"] == "ref" else recognizer.transcribe(wave)
            if text:
                lengths += len(normalize_text(text))
                seconds += meta.duration_seconds
        if len(pitch) < 20 or not seconds:
            raise ValueError("Insufficient speech evidence for " + voice["id"])
        lo, median, hi = np.percentile(pitch, [15, 50, 85])
        code = voice["id"]
        vectors[code] = normalize(np.mean(speaker, axis=0))
        features[code] = dict(hz=round(float(median)), span=round(float(12*np.log2(hi/lo)), 2),
                              pace=round(lengths/seconds, 2), hashes=[c["hash"] for c in refs])
    for key, vec in vectors.items():
        features[key]["similarity"] = {k: round(float(vec @ v), 4) for k, v in vectors.items() if k != key}
    return features


def attach_casting(library, root):
    path = root / "reports/casting/voice_features.json"
    features = json.loads(path.read_text(encoding="utf8"))
    for v in library["voices"]:
        data = features[v["id"]]
        if data["hashes"] != [c["hash"] for c in v["clips"] if c["kind"] in ("ref", "extra")]:
            raise ValueError("Voice library changed. Run scripts/prepare_casting.py")
        v["features"] = data
    report = root / "reports/live/chidao/job-v1.json"
    if not report.exists():
        demo = root.parent / "member1/demo"
        task = json.loads((demo / "job-v1.json").read_bytes())
        scene = json.loads((demo / "scene.json").read_bytes())
        if task["project_id"] != scene["project_id"]:
            raise ValueError("A's demo job and role table have different project IDs")
        names = {r["voice_id"]: r["name"] for r in scene["roles"] if r.get("voice_id")}
        for v in library["voices"]:
            v["role"] = names.get(v["voice_id"], "")
        library["casting"] = dict(project_id=task["project_id"], roles=scene["roles"],
                                  segments=task["segments"], title="《迟到》第一版")
        return
    results = json.loads(report.read_bytes())["results"]
    roles, lines = {}, {}
    for row in results:
        c = row["candidate"]
        cid = c["character_id"]
        roles[cid] = dict(character_id=cid, name=c["role"], voice_id=c["voice_id"],
                          kind="narrator" if c["voice_id"] == "narrator" else "person")
        lines.setdefault(c["segment_id"], dict(character_id=cid, text=c["text"], emotion=c["emotion"],
                                              intensity=c["intensity"], delivery=dict(instruction=c["instruction"])))
    library["casting"] = dict(project_id=results[0]["candidate"]["project_id"], roles=list(roles.values()),
                              segments=list(lines.values()), title="《迟到》第一版")
