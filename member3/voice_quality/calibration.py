"""Speaker-disjoint calibration. A trial is a (recording, claimed role) pair."""
from __future__ import annotations

from collections import defaultdict
from math import isfinite

import numpy as np

from .scoring import Thresholds, cosine_similarity, normalize


def load_preview(config, metadata):
    if config.get("status") != "experimental_only" or config.get("auto_submit") is not False:
        raise ValueError("Expected an experimental preview configuration")
    for field in ("model_sha256", "architecture_sha256", "layers_sha256", "frontend",
                  "frontend_version", "preprocessing", "embedding_size"):
        if not metadata.get(field) or config["model"].get(field) != metadata[field]:
            raise ValueError("Calibration model differs from active model: " + field)
    limits = config["thresholds"]
    return Thresholds(float(limits["self_min"]), float(limits["margin_min"]))


def check_split(records):
    seen_audio, seen_text, people = set(), {}, {}
    for row in records:
        split, role, speaker = row["split"], row["role"], row["speaker"]
        if not row["text_hash"] or not row["sha256"] or not speaker:
            raise ValueError("Missing voice, text or recording identifier")
        if row["sha256"] in seen_audio:
            raise ValueError("Audio reused across trials: " + row["path"])
        seen_audio.add(row["sha256"])
        if split == "short" and role == "short":
            continue
        if split not in ("calibration", "test") or role not in ("reference", "probe", "outsider"):
            raise ValueError("Invalid split or role")
        if people.setdefault(speaker, split) != split:
            raise ValueError("Speaker overlaps calibration and test sets")
        if seen_text.setdefault(row["text_hash"], split) != split:
            raise ValueError("Transcript overlaps calibration and test sets")
    for split in ("calibration", "test"):
        groups = {key: {r["speaker"] for r in records if r["split"] == split and r["role"] == key}
                  for key in ("reference", "probe", "outsider")}
        if (len(groups["reference"]) < 2 or groups["reference"] != groups["probe"]
                or not groups["outsider"] or groups["outsider"] & groups["reference"]):
            raise ValueError(f"Need matched profiles and distinct outsiders in {split}")


def trials(records, vectors, split):
    """One score per claim. Mark the most competitive incorrect claim for each probe."""
    profiles = defaultdict(list)
    group = [r for r in records if r["split"] == split and r["path"] in vectors]
    for r in group:
        if r["role"] == "reference":
            profiles[r["speaker"]].append(normalize(vectors[r["path"]]))
    centroids = {k: normalize(np.mean(v, axis=0)) for k, v in profiles.items()}
    expected = {r["speaker"] for r in records if r["split"] == split and r["role"] == "reference"}
    if set(centroids) != expected:
        raise ValueError("A reference failed the audio gate. Replace it before calibration.")
    rows = []
    for r in group:
        if r["role"] == "reference":
            continue
        scores = {k: cosine_similarity(vectors[r["path"]], centroid) for k, centroid in centroids.items()}
        rows.extend(claims(split, r["path"], r["speaker"], scores))
    return rows


def claims(split, path, speaker, scores):
    if len(scores) < 2 or not all(isfinite(s) and -1 <= s <= 1 for s in scores.values()):
        raise ValueError("Need at least two valid cosine scores")
    strongest_wrong = max((k for k in scores if k != speaker), key=scores.get)
    for role, score in scores.items():
        rival = max((k for k in scores if k != role), key=scores.get)
        yield {"split": split, "path": path, "speaker": speaker, "target": role,
               "kind": "same" if role == speaker else ("wrong_role" if speaker in scores else "outsider"),
               "hard_negative": role == strongest_wrong, "score": score,
               "rival": rival, "margin": score - scores[rival]}


def _arrays(rows, field):
    scores = np.asarray([r[field] for r in rows], dtype=float)
    same = np.asarray([r["kind"] == "same" for r in rows], dtype=bool)
    if not same.any() or same.all() or not np.isfinite(scores).all():
        raise ValueError("Both labels and finite values are required")
    return scores, same


def curve(rows, field="score"):
    """Empirical ROC, grouped ties. Positive means same speaker."""
    scores, same = _arrays(rows, field)
    order = np.argsort(-scores)
    scores, same = scores[order], same[order]
    ends = np.r_[np.flatnonzero(np.diff(scores)), len(scores) - 1]
    tp, fp = np.cumsum(same)[ends], np.cumsum(~same)[ends]
    tpr = np.r_[0., tp / tp[-1]]
    fpr = np.r_[0., fp / fp[-1]]
    auc = float(np.sum(np.diff(fpr) * (tpr[1:] + tpr[:-1]) / 2))
    return {"auc": auc, "fpr": fpr.tolist(), "tpr": tpr.tolist(),
            "thresholds": [None, *scores[ends].tolist()]}


def _cutoff(rows, field):
    # Evaluate interval midpoints, not sample quantiles from the held-out set.
    scores, same = _arrays(rows, field)
    values = np.unique(scores)
    if len(values) < 2:
        raise ValueError("Constant scores cannot calibrate a threshold")
    mids = (values[:-1] + values[1:]) / 2
    candidates = [float(v) for v in mids if v > 0]
    if field == "margin":
        candidates.append(0.)
    if not candidates:
        raise ValueError("No positive similarity threshold available")

    def loss(t):
        false_accept = np.mean(scores[~same] >= t)
        false_reject = np.mean(scores[same] < t)
        return (round(float(false_accept + false_reject), 12), false_accept, -t)
    return min(candidates, key=loss)


def fit(rows):
    if any(row["split"] != "calibration" for row in rows):
        raise ValueError("Fit accepts calibration trials only")
    hard = [r for r in rows if r["kind"] == "same" or r["hard_negative"]]
    return Thresholds(_cutoff(rows, "score"), _cutoff(hard, "margin"))


def verdict(row, limits):
    # C4 routes ties to manual review even at a configured margin of zero.
    return row["score"] >= limits.self_min and row["margin"] >= limits.margin_min and row["margin"] > 0


def measure(rows, limits, *, score_only=False):
    scores, same = _arrays(rows, "score")
    passed = scores >= limits.self_min if score_only else np.array([verdict(r, limits) for r in rows])
    good = int(same.sum())
    bad = len(rows) - good
    fa = int((passed & ~same).sum())
    fr = int((~passed & same).sum())
    return {"same": good, "different": bad, "false_accepts": fa, "false_rejects": fr,
            "far": fa / bad, "frr": fr / good, "balanced_accuracy": 1 - (fa / bad + fr / good) / 2,
            "anomaly_precision": (bad - fa) / (bad - fa + fr) if bad - fa + fr else None,
            "anomaly_recall": 1 - fa / bad}


def summarize(rows, limits):
    hard = [r for r in rows if r["kind"] == "same" or r["hard_negative"]]
    outside = [r for r in hard if r["kind"] == "outsider"]
    return {"similarity_only": measure(rows, limits, score_only=True),
            "combined": measure(rows, limits), "hard": measure(hard, limits),
            "hard_similarity_only": measure(hard, limits, score_only=True),
            "outsider_probes": len(outside), "outsider_passes": sum(verdict(r, limits) for r in outside),
            "roc_auc": curve(rows)["auc"], "hard_roc_auc": curve(hard)["auc"]}
