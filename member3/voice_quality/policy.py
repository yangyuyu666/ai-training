"""Deterministic C decisions. B owns attempt numbers, synthesis and storage."""
from __future__ import annotations

MAX_RETRIES = 2
VERSION = "c4-v1"

# Instructions supplement the original performance direction, never the last retry.
CORRECTIONS = {
    "omission": ("按原文完整朗读，注意读完整个句尾。", "按标点自然停顿，逐个分句清晰读完，不要漏字。"),
    "repetition": ("每个分句只读一次，读完即停。", "按原文顺序连贯朗读，不要回读或重复句尾。"),
    "voice_drift": ("保持参考录音中的人物音色，按原有情绪表达。", "保持同一说话人的声线和自然音域，保留原有情绪。"),
}


def _diagnose(report):
    identity = report["identity"]
    content = report.get("content_check", {"status": "not_run"})
    status = identity["status"]
    if status == "insufficient_audio":
        context = report.get("short_context", {}).get("status")
        if context == "role_conflict":
            return "role_confusion", "短句更接近其他角色，请优先核对声音绑定和角色归属"
        if context == "consistent":
            if content.get("cer") != 0 or report.get("script_changed"):
                return "insufficient_audio", "多句声纹支持目标角色，短句内容仍需对照原文试听"
            return "insufficient_audio", "多句声纹支持目标角色，短句仅供辅助判断，请试听确认"
        if context == "uncertain":
            return "insufficient_audio", "短句与历史声纹的一致性不足，请对照参考音试听"
        if context == "insufficient_context":
            return "insufficient_audio", "可用的同角色历史录音不足两条，请人工试听短句"
        return "insufficient_audio", "片段过短或能量不足，请试听"
    if status == "needs_review":
        return "audio_quality", "疑似削波或音频质量异常，请排查录音"
    if report.get("script_changed"):
        return "script_changed", "合成文本与原剧本存在文字差异，请核对是否为预期的读音调整"
    margin = identity.get("margin")
    if (margin is not None and margin <= 0) or "character_separation_below_threshold" in identity.get("reasons", []):
        return "role_confusion", "目标音色与其他角色难以区分，请核对剧本归属和声音绑定"
    if status == "uncalibrated":
        return "uncalibrated", "未指定音色阈值，请先标定并试听"
    if status not in ("identity_pass", "identity_flagged"):
        return "unknown_identity", "缺少可用的音色证据"
    if content["status"] not in ("pass", "needs_review"):
        return "content_unavailable", "内容识别未完成或无有效转写，请人工核对"
    if status == "identity_flagged":
        if content["status"] != "pass":
            return "multiple_issues", "音色和台词同时异常，请核对绑定、原文与录音"
        if "target_similarity_below_threshold" in identity.get("reasons", []) and margin is not None:
            return "voice_drift", "台词一致，角色区分度达标，但目标音色相似度偏低"
        return "voice_uncertain", "音色证据不足，请先核对参考录音"
    if content["status"] == "pass":
        return "pass", "音色达到指定阈值，规范化转写与待朗读文本一致"
    # Isolated substitutions can easily be ASR homophones. Require a contiguous
    # multi-character anomaly and no conflicting edit types for automatic retry.
    diffs = content.get("differences", [])
    kinds = {d["type"] for d in diffs}
    if kinds == {"deletion"} and any(len(d["expected"]) >= 2 for d in diffs):
        return "omission", "转写连续缺少至少两个字，疑似漏读"
    if kinds == {"insertion"} and all(d.get("possible_repeat") and len(d["recognized"]) >= 2 for d in diffs):
        return "repetition", "检测到相邻词句重复"
    if kinds == {"substitution"}:
        return "substitution", "转写有替换字，请先排除同音字和识别误差"
    return "content_uncertain", "转写差异不足以确定重试方式，请试听"


def plan_review(report, attempt=0, *, direction="", used=(), previous=(), max_retries=MAX_RETRIES):
    if type(attempt) is not int or attempt < 0 or type(max_retries) is not int or not 0 <= max_retries <= MAX_RETRIES:
        raise ValueError("Invalid attempt or retry budget")
    code, reason = _diagnose(report)
    remaining = max(0, max_retries - attempt)
    action, extra, stop = "manual", {}, None
    if code == "pass":
        action = "accept"
    elif code in CORRECTIONS:
        if not remaining:
            stop = "retry_limit"
            reason += "，已达重试上限"
        elif "same_audio" in previous:
            stop = "same_audio"
            reason += "，输出与历史录音完全相同，请检查缓存"
        elif "regression" in previous:
            stop = "regression"
            reason += "，复检结果变差，请比较历史候选"
        else:
            for correction in CORRECTIONS[code]:
                text = (direction.strip() + " " + correction).strip()
                if text not in used and text != direction.strip():
                    extra["instruction"] = text
                    action = "retry"
                    break
            else:
                stop = "no_new_adjustment"
                reason += "，没有新的单项调整可用"
    return {"policy_version": VERSION, "issue": code, "stop_reason": stop,
            "remaining_retries": remaining, "attempt": attempt,
            "payload": {"action": action, "reason": reason, **extra}}


def _metrics(row):
    report = row["quality"]
    identity, content = report["identity"], report["content_check"]
    code, _ = _diagnose(report)
    return {"attempt": row["attempt"], "audio_sha256": row["audio_sha256"],
            "issue": code, "cer": content.get("cer"), "identity": identity["status"],
            "self_similarity": identity.get("self_similarity"), "margin": identity.get("margin")}


def compare_attempts(rows):
    """Only rank recordings from the same segment, re-evaluated with the same settings."""
    metrics = [_metrics(row) for row in rows]
    best = None
    eligible = [m for m in metrics if m["issue"] == "pass"]
    if eligible:
        best = max(eligible, key=lambda m: (m["self_similarity"],
                   m["margin"] if m["margin"] is not None else -2, -m["attempt"]))["attempt"]
    flags = []
    last = metrics[-1]
    if any(m["audio_sha256"] == last["audio_sha256"] for m in metrics[:-1]):
        flags.append("same_audio")
    if len(metrics) >= 2:
        prev = metrics[-2]
        if (last["cer"] is not None and prev["cer"] is not None and last["cer"] > prev["cer"]
                or last["issue"] == prev["issue"] == "voice_drift"
                and last["self_similarity"] < prev["self_similarity"]):
            flags.append("regression")
    return {"candidates": metrics, "best_passing_attempt": best, "flags": flags}


def decide_segment(row, history, segment, max_retries=MAX_RETRIES):
    comparison = compare_attempts([*history, row])
    ordered = sorted(segment["candidates"], key=lambda c: c["attempt"])
    direction = (ordered[0].get("instruction") or
                 (segment["input"].get("delivery") or {}).get("instruction") or "")
    used = {c.get("instruction") for c in ordered}
    used.update(r.get("instruction") for c in ordered for r in c.get("review_history", []))
    plan = plan_review(row["quality"], row["attempt"], direction=direction, used=used,
                       previous=comparison["flags"], max_retries=max_retries)
    plan["comparison"] = comparison
    # A reviewer may have rejected an otherwise passing clip for acting quality.
    # Never silently undo that choice by auto-selecting history.
    best = comparison["best_passing_attempt"]
    if best is not None and best != row["attempt"]:
        plan["stop_reason"] = "history_requires_listening"
        plan["payload"] = {"action": "manual", "reason": f"历史候选 {best} 通过双检且排名更高，请对比试听"}
    return plan
