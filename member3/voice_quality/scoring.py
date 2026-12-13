"""Speaker-score decisions; scores are cosine similarities, not probabilities."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import numpy as np

from .policy import MAX_RETRIES, plan_review


def normalize(vector: np.ndarray) -> np.ndarray:
    vector = np.asarray(vector, dtype=np.float64)
    if vector.ndim != 1 or not len(vector) or not np.isfinite(vector).all():
        raise ValueError("An embedding must be a finite nonempty one-dimensional vector.")
    norm = float(np.linalg.norm(vector))
    if norm <= 1e-12:
        raise ValueError("A zero embedding cannot be used for speaker comparison.")
    return (vector / norm).astype(np.float32)


def cosine_similarity(left: np.ndarray, right: np.ndarray) -> float:
    left, right = normalize(left), normalize(right)
    if left.shape != right.shape:
        raise ValueError("Embedding dimensions differ.")
    return float(np.clip(np.dot(left, right), -1.0, 1.0))


@dataclass(frozen=True)
class Thresholds:
    self_min: float
    margin_min: float

    def __post_init__(self) -> None:
        if not math.isfinite(self.self_min) or not -1 <= self.self_min <= 1:
            raise ValueError("self_min must be a finite cosine score between -1 and 1.")
        if not math.isfinite(self.margin_min) or not -2 <= self.margin_min <= 2:
            raise ValueError("margin_min must be finite and between -2 and 2.")


def score_identity(candidate: np.ndarray, profiles: dict[str, np.ndarray],
                   target: str, thresholds: Thresholds | None = None) -> dict:
    if target not in profiles:
        raise ValueError(f"Target character has no reference profile: {target}")
    scores = {name: cosine_similarity(candidate, vector) for name, vector in profiles.items()}
    others = {name: value for name, value in scores.items() if name != target}
    competitor = max(others, key=others.get) if others else None
    margin = scores[target] - others[competitor] if competitor else None
    reasons = []
    if thresholds is None:
        status = "uncalibrated"
        reasons.append("thresholds_not_configured")
    else:
        if scores[target] < thresholds.self_min:
            reasons.append("target_similarity_below_threshold")
        if margin is not None and margin < thresholds.margin_min:
            reasons.append("character_separation_below_threshold")
        status = "identity_flagged" if reasons else "identity_pass"
    return {
        "status": status,
        "target_character_id": target,
        "self_similarity": scores[target],
        "strongest_other_character_id": competitor,
        "margin": margin,
        "role_confusion_checked": bool(others),
        "reference_scores": scores,
        "thresholds": asdict(thresholds) if thresholds else None,
        "threshold_source": "caller_supplied_not_validated_by_this_tool" if thresholds else None,
        "reasons": reasons,
    }


def decide_retry(report: dict, retries_completed: int = 0, max_retries: int = MAX_RETRIES, *, plan=None) -> dict:
    """Summarize the same decision for local callers and B. Preserve legacy identity-only hints."""
    if plan is None:
        plan = plan_review(report, retries_completed, max_retries=max_retries)
    status = report["identity"]["status"]
    content = report.get("content_check", {}).get("status", "not_run")
    action = {"manual": "manual_review", "retry": "retry", "accept": "accept"}[plan["payload"]["action"]]
    if content == "not_run" and status == "identity_pass" and not report.get("script_changed"):
        action = "accept_identity_only"
    elif (content == "not_run" and status == "identity_flagged" and retries_completed < max_retries
          and plan["issue"] not in ("role_confusion", "script_changed")):
        action = "verify_voice_mapping_then_regenerate"
    return {
        "action": action,
        "issue": plan["issue"],
        "reason": plan["payload"]["reason"],
        "stop_reason": plan["stop_reason"],
        "adjustment": {k: v for k, v in plan["payload"].items() if k == "instruction"},
        "retries_completed": retries_completed,
        "max_retries": max_retries,
        "remaining_retries": max(0, max_retries - retries_completed),
        "executes_generation": False,
        "content_check_status": content,
    }
