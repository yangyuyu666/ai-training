from copy import deepcopy
from types import SimpleNamespace

import httpx
import pytest

from voice_quality import automation
from voice_quality.automation import run_reviews
from voice_quality.content import compare_text
from voice_quality.policy import compare_attempts, decide_segment, plan_review
from voice_quality.scoring import Thresholds, decide_retry


TEXT = "你明明答应过我为什么还要骗我"


def quality(text=TEXT, score=.75, margin=.5, status="identity_pass", reasons=()):
    return {"identity": {"status": status, "self_similarity": score, "margin": margin, "reasons": reasons},
            "content_check": compare_text(TEXT, text)}


def row(n, report, digest=None):
    return {"position": 0, "attempt": n, "quality": report, "audio_sha256": digest or str(n)}


@pytest.mark.parametrize("text,issue,action", [
    (TEXT, "pass", "accept"),
    (TEXT[:-4], "omission", "retry"),
    (TEXT + TEXT, "repetition", "retry"),
    (TEXT.replace("骗", "瞒"), "substitution", "manual"),
    (TEXT[:-1], "content_uncertain", "manual"),
    (TEXT + "真的", "content_uncertain", "manual"),
    ("", "content_unavailable", "manual"),
])
def test_classification(text, issue, action):
    result = plan_review(quality(text))
    assert result["issue"] == issue and result["payload"]["action"] == action
    hint = decide_retry(quality(text))
    assert hint["action"] == ("manual_review" if action == "manual" else action)
    assert hint["executes_generation"] is False


def test_drift_vs_misassignment_vs_compound_error():
    report = quality(score=.3, status="identity_flagged", reasons=["target_similarity_below_threshold"])
    assert plan_review(report)["issue"] == "voice_drift"
    assert plan_review(report)["payload"]["action"] == "retry"
    report["content_check"] = compare_text(TEXT, TEXT[:-3])
    assert plan_review(report)["issue"] == "multiple_issues"
    report["identity"]["margin"] = -.1
    assert plan_review(report)["issue"] == "role_confusion"
    assert plan_review(report)["payload"]["action"] == "manual"
    report["identity"]["reasons"] = ["character_separation_below_threshold"]
    report["identity"]["margin"] = .01
    assert plan_review(report)["issue"] == "role_confusion"


@pytest.mark.parametrize("status", ["uncalibrated", "needs_review", "insufficient_audio", "unknown"])
def test_do_not_regenerate_when_evidence_is_weak(status):
    assert plan_review(quality(TEXT[:-3], status=status))["payload"]["action"] == "manual"


def test_retries_preserve_original_emotion_change_one_control_and_end():
    report = quality(TEXT + TEXT)
    original = "愤怒地质问。"
    first = plan_review(report, 0, direction=original)["payload"]
    assert set(first) == {"action", "reason", "instruction"}
    segment = {"input": {}, "candidates": [{"attempt": 1, "instruction": first["instruction"]},
                                           {"attempt": 0, "instruction": original}]}
    second = decide_segment(row(1, report), [row(0, report)], segment)["payload"]
    assert second["instruction"].startswith(original) and first["instruction"].startswith(original)
    assert first["instruction"] != second["instruction"]
    assert first["instruction"] not in second["instruction"]
    assert plan_review(report, 2)["stop_reason"] == "retry_limit"
    assert plan_review(report, 1, max_retries=1)["stop_reason"] == "retry_limit"
    assert plan_review(quality(), 2)["payload"]["action"] == "accept"
    assert plan_review(report, 1, direction=original,
                       used=[first["instruction"], second["instruction"]])["stop_reason"] == "no_new_adjustment"


def test_no_duplicate_or_regressing_audio_retry():
    segment = {"input": {}, "candidates": [{"attempt": 0}, {"attempt": 1}]}
    old = row(0, quality(TEXT[:-2]))
    same = row(1, quality(TEXT[:-2]), "0")
    worse = row(1, quality(TEXT[:-4]))
    assert decide_segment(same, [old], segment)["stop_reason"] == "same_audio"
    assert decide_segment(worse, [old], segment)["stop_reason"] == "regression"
    assert compare_attempts([old, worse])["best_passing_attempt"] is None


def test_content_precedes_score_and_history_needs_listening():
    old, current = row(0, quality()), row(1, quality(TEXT[:-3], score=.99))
    segment = {"input": {}, "candidates": [{"attempt": 0}, {"attempt": 1}]}
    plan = decide_segment(current, [old], segment)
    assert plan["comparison"]["best_passing_attempt"] == 0
    assert plan["stop_reason"] == "history_requires_listening"
    assert plan["payload"]["action"] == "manual"
    assert compare_attempts([old, row(1, quality(score=.9))])["best_passing_attempt"] == 1


@pytest.fixture()
def engine(monkeypatch):
    state = SimpleNamespace(posts=[], checkpoints=[], mode="ok")
    pending = {"job_id": "test", "state": "awaiting_review", "cancel_requested": False,
               "segment_states": [{"position": 0, "attempt": 0, "state": "review"}],
               "results": [{**row(0, quality()), "suggestion": {"action": "accept", "reason": "ok"}}]}

    def scan(*args, **kwargs):
        if state.mode == "error":
            raise httpx.ReadTimeout("read timeout")
        if state.mode == "cancel":
            return {**pending, "cancel_requested": True}
        if state.mode == "input":
            return {**pending, "reference_errors": {"bad": "mismatch"}}
        if state.mode == "waiting":
            return {**pending, "state": "queued", "results": []}
        if state.posts and state.mode != "stale":
            return {**pending, "state": "completed", "results": []}
        return pending

    def review(*args, **kwargs):
        state.posts.append(kwargs)
        if state.mode == "network":
            raise httpx.ReadTimeout("unknown submission outcome")
        return {"status": "conflict" if state.mode == "conflict" else "submitted",
                "payload": {"action": kwargs["action"]}}

    def run(submit=True, thresholds=Thresholds(.4, .1), **options):
        return run_reviews(SimpleNamespace(base_url="http://test"), "test", object(), object(),
                           thresholds, submit=submit, checkpoint=lambda r: state.checkpoints.append(deepcopy(r)),
                           **options)

    monkeypatch.setattr(automation, "scan_job", scan)
    monkeypatch.setattr(automation, "review_one", review)
    state.run = run
    return state


@pytest.mark.parametrize("mode,status,count", [
    ("ok", "completed", 1), ("cancel", "cancelled", 0), ("input", "input_error", 0),
    ("error", "input_error", 0), ("stale", "unchanged_after_submit", 1),
    ("network", "submission_error", 1), ("conflict", "conflict", 1),
])
def test_automation_stops_and_never_blindly_resubmits(engine, mode, status, count):
    engine.mode = mode
    report = engine.run()
    assert report["status"] == status and len(engine.posts) == count
    assert engine.checkpoints[-1] == report
    if count:
        assert engine.checkpoints[0]["status"] == "submitting"
        assert engine.checkpoints[0]["pending"]["attempt"] == 0


def test_no_write_without_opt_in_or_thresholds(engine):
    assert engine.run(submit=False, thresholds=None)["status"] == "preview"
    with pytest.raises(ValueError):
        engine.run(thresholds=None)
    with pytest.raises(ValueError):
        engine.run(max_retries=3)
    assert not engine.posts


def test_bounded_polling(engine):
    engine.mode = "waiting"
    assert engine.run(timeout_seconds=.03, poll_seconds=.01)["status"] == "timeout"
    assert not engine.posts
