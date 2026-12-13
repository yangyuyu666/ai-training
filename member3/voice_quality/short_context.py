"""Job-local speaker evidence for prioritizing short clips during human review."""
from collections import defaultdict, deque
from dataclasses import asdict

import numpy as np

from .content import normalize_text
from .scoring import cosine_similarity, normalize, score_identity

MIN_ANCHORS = 2
MAX_ANCHORS = 5


def assess_probe(vector, target, profiles, anchors, limits):
    """Keep the probe out of the centroid and retain a separate raw-reference veto."""
    if len(anchors) < MIN_ANCHORS or len(profiles) < 2 or limits is None:
        raise ValueError("Need independent anchors, a competitor and configured thresholds")
    original = score_identity(vector, profiles, target, limits)
    combined = normalize(np.mean([normalize(profiles[target]), *map(normalize, anchors)], axis=0))
    pooled = score_identity(vector, {**profiles, target: combined}, target, limits)
    if original["margin"] <= 0 or pooled["margin"] <= 0:
        status = "role_conflict"
    elif pooled["status"] == "identity_pass" and original["margin"] >= limits.margin_min:
        status = "consistent"
    else:
        status = "uncertain"
    return dict(status=status, diagnostic_only=True, thresholds=asdict(limits),
                reference_similarity=original["self_similarity"], reference_margin=original["margin"],
                rival_character_id=original["strongest_other_character_id"],
                pooled_similarity=pooled["self_similarity"], pooled_margin=pooled["margin"],
                anchor_similarities=[cosine_similarity(vector, v) for v in anchors])


def _scope(row):
    c = row["candidate"]
    return (row["job_id"], c.get("project_id"), c.get("chapter_id"), c["script_version"],
            c["character_id"], c["voice_id"], c["voice_profile_version"], c["reference_sha256"])


def _keys(row):
    candidate = row["candidate"]
    return (candidate["segment_id"], row["audio_sha256"], normalize_text(candidate["text"] or ""),
            normalize_text(candidate["synthesis_text"] or ""))


class ShortContext:
    """One instance per scan. Retain only independently verified long recordings."""
    def __init__(self, references, embedder, thresholds):
        self.references = references
        self.embedder = embedder
        self.thresholds = thresholds
        self.profiles = None
        self.history = defaultdict(lambda: deque(maxlen=32))

    def remember(self, row, path):
        q = row["quality"]
        if (not self.thresholds or q["identity"]["status"] != "identity_pass"
                or q["content_check"]["status"] != "pass" or q.get("script_changed")
                or not q["audio"]["has_enough_audio"] or "possible_clipping" in q["audio"]["warnings"]
                or row["audio_sha256"] == row["candidate"]["reference_sha256"]
                or row.get("suggestion", {}).get("action", "accept") != "accept"):
            return
        self.history[_scope(row)].append((row["position"], row["attempt"], _keys(row), path))

    def inspect(self, row, path):
        quality = row["quality"]
        if quality["identity"]["status"] != "insufficient_audio":
            return
        out = quality["short_context"] = dict(status="insufficient_context", diagnostic_only=True,
                                               anchors=[], minimum_anchors=MIN_ANCHORS)
        if not quality["audio"].get("can_probe_short"):
            out["status"] = "unusable_probe"
            return
        if self.thresholds is None or len(self.references) < 2:
            out["status"] = "missing_configuration"
            return
        segment, digest, original, spoken = _keys(row)
        if not all((segment, digest, original, spoken)) or digest == row["candidate"]["reference_sha256"]:
            out["status"] = "unusable_probe"
            return
        seen_ids, seen_audio, texts = {segment}, {digest}, {original, spoken}
        paths = []
        prior = sorted(self.history[_scope(row)], key=lambda item: item[:2], reverse=True)
        positions = set()
        for pos, attempt, (sid, sha, text, synth), audio in prior:
            if pos in positions or pos >= row["position"]:
                continue
            positions.add(pos)
            if (not sid or not text or not synth or sid in seen_ids
                    or sha in seen_audio or texts.intersection((text, synth))):
                continue
            seen_ids.add(sid)
            seen_audio.add(sha)
            texts.update((text, synth))
            out["anchors"].append(dict(position=pos, attempt=attempt, segment_id=sid, audio_sha256=sha))
            paths.append(audio)
            if len(paths) == MAX_ANCHORS:
                break
        if len(paths) < MIN_ANCHORS:
            return
        try:
            if self.profiles is None:
                self.profiles = {role: normalize(np.mean([self.embedder.embed(p)[0] for p in files], axis=0))
                                 for role, files in self.references.items()}
            anchors = [self.embedder.embed(p)[0] for p in paths]
            probe = self.embedder.short_probe(path)
            out.update(assess_probe(probe, row["candidate"]["character_id"], self.profiles, anchors,
                                    self.thresholds))
        except (OSError, ValueError, RuntimeError, KeyError):
            out["status"] = "context_error"
