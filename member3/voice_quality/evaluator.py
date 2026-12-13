"""Stable function boundary for B's generated clips and D's quality report view."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import time

import numpy as np

from .audio import read_audio
from .content import check_content, compare_text, normalize_text
from .scoring import Thresholds, decide_retry, normalize, score_identity


def evaluate_segment(*, audio_path: str | Path, character_id: str,
                     references: dict[str, list[str | Path]], embedder,
                     segment_id: str = "", expected_text: str | None = None,
                     synthesis_text: str | None = None,
                     voice_profile_version: str | int | None = None, recognizer=None,
                     thresholds: Thresholds | None = None, retries_completed: int = 0) -> dict:
    if not character_id or character_id not in references:
        raise ValueError("character_id must have a reference profile.")
    if any(not paths or isinstance(paths, (str, Path)) for paths in references.values()):
        raise ValueError("Each reference profile must be a nonempty list of audio paths.")
    start = time.perf_counter()
    waveform, candidate_info = read_audio(audio_path)
    target = synthesis_text if synthesis_text is not None else expected_text
    content = check_content(target, waveform, candidate_info, recognizer)
    # A short line can be transcribed for listening assistance. Do not remove
    # the speaker gate or let a short transcription authorize a decision.
    if (synthesis_text and content["status"] == "insufficient_audio"
            and candidate_info.energy_active_seconds >= .5):
        try:
            transcript = recognizer.transcribe(waveform)
            content.update(compare_text(synthesis_text, transcript))
            content.update(status="insufficient_audio", diagnostic_only=True, model=recognizer.metadata)
        except (ValueError, RuntimeError, OSError) as exc:
            content.update(status="asr_error", error=str(exc))
    report = {
        "schema_version": "0.1",
        "segment_id": segment_id,
        "character_id": character_id,
        "voice_profile_version": voice_profile_version,
        "expected_text": expected_text,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": embedder.metadata,
        "audio": candidate_info.to_dict(),
        "content_check": content,
        "reference_audio": {},
    }
    if synthesis_text is not None:
        report["synthesis_text"] = synthesis_text
        report["script_changed"] = expected_text is not None and normalize_text(expected_text) != normalize_text(synthesis_text)
        if report["script_changed"] and "transcript" in content:
            report["script_check"] = compare_text(expected_text or "", content["transcript"])
    if not candidate_info.has_enough_audio:
        report["identity"] = {"status": "insufficient_audio", "self_similarity": None,
                              "margin": None, "reasons": candidate_info.warnings}
    else:
        profiles = {}
        for name, paths in references.items():
            vectors, details = [], []
            for path in paths:
                vector, info, cached = embedder.embed(path)
                vectors.append(vector)
                details.append({**info.to_dict(), "embedding_cache_hit": cached})
            profiles[name] = normalize(np.mean(vectors, axis=0))
            report["reference_audio"][name] = details
        candidate, _, cached = embedder.embed(audio_path)
        report["embedding_cache_hit"] = cached
        report["identity"] = score_identity(candidate, profiles, character_id, thresholds)
        if "possible_clipping" in candidate_info.warnings:
            report["identity"]["status"] = "needs_review"
            report["identity"]["reasons"].append("possible_clipping")
    report["retry_suggestion"] = decide_retry(report, retries_completed)
    report["elapsed_seconds"] = time.perf_counter() - start
    return report
