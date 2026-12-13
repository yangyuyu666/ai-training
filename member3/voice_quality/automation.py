"""Bounded review loop for one B job. No network writes unless explicitly enabled."""
from __future__ import annotations

import math
import time

import httpx

from .b_review import review_one, scan_job
from .policy import MAX_RETRIES, VERSION


def run_reviews(client, job_id, embedder, recognizer, thresholds=None, *, submit=False,
                poll_seconds=3.0, timeout_seconds=900, max_retries=MAX_RETRIES, checkpoint=None):
    if submit and (thresholds is None or thresholds.margin_min < 0 or thresholds.self_min <= 0):
        raise ValueError("Submission requires a positive --self-min and nonnegative --margin-min.")
    if recognizer is None:
        raise ValueError("Automatic review requires content recognition")
    if any(not math.isfinite(v) or v <= 0 for v in (poll_seconds, timeout_seconds)):
        raise ValueError("Polling interval and timeout must be positive")
    if type(max_retries) is not int or not 0 <= max_retries <= MAX_RETRIES:
        raise ValueError("max_retries must be 0, 1 or 2")
    result = {"policy_version": VERSION, "job_id": job_id, "base_url": str(client.base_url).rstrip("/"),
              "submit": submit, "max_retries": max_retries, "status": "running",
              "rounds": [], "receipts": [], "retry_count": 0}
    seen = set()
    deadline = time.monotonic() + timeout_seconds

    def save(status):
        result["status"] = status
        if checkpoint:
            checkpoint(result)
        return result

    while time.monotonic() < deadline:
        try:
            scan = scan_job(client, job_id, embedder, thresholds, recognizer=recognizer,
                            include_history=True, max_retries=max_retries)
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            result["error"] = str(exc)
            return save("input_error")
        result["job_state"] = scan["state"]
        result["segments"] = scan["segment_states"]
        if scan["cancel_requested"] or scan["state"] in ("cancelled", "failed", "completed", "manual_review"):
            return save("cancelled" if scan["cancel_requested"] else scan["state"])
        if scan["results"] or not submit:
            result["rounds"].append(scan)
        if scan.get("reference_errors") or any("error" in r or any(
                candidate["quality"]["content_check"]["status"] == "asr_error"
                for candidate in [r, *r.get("history", [])]) for r in scan["results"]):
            return save("input_error")
        if not submit:
            return save("preview")
        for row in scan["results"]:
            if time.monotonic() >= deadline:
                return save("timeout")
            key = (row["position"], row["attempt"])
            if key in seen:
                return save("unchanged_after_submit")
            seen.add(key)
            result["pending"] = {"position": key[0], "attempt": key[1], "payload": row["suggestion"]}
            save("submitting")
            try:
                receipt = review_one(client, scan, *key, **row["suggestion"], submit=True, source=VERSION)
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                # A timeout can occur after B has already committed. Never replay a POST here.
                result["error"] = str(exc)
                return save("submission_error")
            result.pop("pending")
            result["receipts"].append(receipt)
            if receipt["status"] != "submitted":
                return save(receipt["status"])
            if receipt["payload"]["action"] == "retry":
                result["retry_count"] += 1
            save("running")
        if not scan["results"]:
            time.sleep(max(0, min(poll_seconds, deadline - time.monotonic())))
    return save("timeout")
