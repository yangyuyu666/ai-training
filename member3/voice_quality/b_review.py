"""B's review API. Read-only inspection and explicit, single-candidate decisions."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

import httpx
import soundfile as sf

from .audio import read_audio
from .evaluator import evaluate_segment
from .policy import MAX_RETRIES, decide_segment, plan_review
from .scoring import decide_retry
from .short_context import ShortContext


def _id(value):
    if not isinstance(value, str) or not value.strip() or value in (".", "..") or "/" in value or "\\" in value:
        raise ValueError("Invalid API identifier")
    return quote(value, safe="")


def _job(client, job_id):
    job = client.get(f"/jobs/{_id(job_id)}").raise_for_status().json()
    if job["job_id"] != job_id or not isinstance(job["segments"], list):
        raise ValueError("Unexpected job response")
    for pos, segment in enumerate(job["segments"]):
        if segment["position"] != pos or type(segment["attempt"]) is not int or segment["attempt"] < 0:
            raise ValueError("Invalid position or attempt")
    return job


def _download(client, route):
    with client.stream("GET", route) as response:
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_bytes(65536):
            if len(data) + len(chunk) > 32 * 1024 * 1024:
                raise ValueError("Audio download exceeds 32 MiB")
            data.extend(chunk)
    return data


def _profiles(job):
    # Even a pending segment has an immutable voice_snapshot in B's input.
    result = {}
    for segment in job["segments"]:
        item = segment["input"]
        role = item["character_id"]
        profile = (item["voice_id"], *item["voice_snapshot"][:2])
        if not role or len(profile) != 3 or result.setdefault(role, profile) != profile:
            raise ValueError("Missing or conflicting voice snapshot for a character")
    return result


def _candidate(job, pos, attempt=None):
    if type(pos) is not int or not 0 <= pos < len(job["segments"]):
        raise ValueError("Position outside job")
    segment = job["segments"][pos]
    attempt = segment["attempt"] if attempt is None else attempt
    matches = [c for c in segment["candidates"] if c["attempt"] == attempt]
    if len(matches) != 1:
        raise ValueError("Expected exactly one current candidate")
    current = matches[0]
    for key in ("project_id", "chapter_id", "script_version"):
        if job.get(key) is not None and current.get(key, job[key]) != job[key]:
            raise ValueError(f"Candidate {key} differs from job")
    item = segment["input"]
    for key in ("segment_id", "character_id", "voice_id", "text"):
        if current[key] != item[key]:
            raise ValueError(f"Candidate {key} differs from input")
    if [current["voice_profile_version"], current["reference_sha256"]] != item["voice_snapshot"][:2]:
        raise ValueError("Candidate does not match voice snapshot")
    if any(c["script_version"] != current["script_version"]
           for s in job["segments"] for c in s["candidates"]):
        raise ValueError("Inconsistent script_version in job")
    result = {k: current[k] for k in ("segment_id", "character_id", "voice_id", "voice_profile_version",
                                      "reference_sha256", "script_version", "text", "synthesis_text", "attempt")}
    for key in ("project_id", "chapter_id", "speed", "emotion", "instruction", "cache_hit"):
        if key in current or key in job:
            result[key] = current.get(key, job.get(key))
    return result


def _versions(client):
    return {v["voice_id"]: v["version"] for v in client.get("/voices").raise_for_status().json()}


def _preview(client, versions, profile):
    voice, version, digest = profile
    if versions.get(voice) != version:
        raise ValueError(f"Voice version changed: {voice}")
    audio = _download(client, f"/voices/{_id(voice)}/preview")
    if sha256(audio).hexdigest() != digest:
        raise ValueError(f"Reference SHA-256 mismatch: {voice}")
    return audio


def _audio_route(job_id, pos, attempt):
    return f"/jobs/{_id(job_id)}/segments/{pos}/candidates/{attempt}"


def _suggest(report):
    return plan_review(report, report.get("retry_suggestion", {}).get("retries_completed", 0))["payload"]


def scan_job(client, job_id, embedder, thresholds=None, *, recognizer=None,
             include_history=False, max_retries=MAX_RETRIES):
    job = _job(client, job_id)
    pending = [s for s in job["segments"] if s["state"] == "review"]
    result = {"base_url": str(client.base_url).rstrip("/"), "job_id": job_id, "state": job["state"],
              "cancel_requested": job["cancel_requested"], "read_only": True, "results": []}
    result.update({key: job[key] for key in ("project_id", "chapter_id", "script_version") if key in job})
    result["segment_states"] = [{"position": s["position"], "attempt": s["attempt"], "state": s["state"]}
                                for s in job["segments"]]
    if not pending or job["cancel_requested"]:
        return result
    profiles = _profiles(job)
    versions = _versions(client)
    with TemporaryDirectory() as tmp:
        references, errors = {}, {}
        for index, (role, profile) in enumerate(profiles.items()):
            try:
                path = Path(tmp) / f"reference-{index}.wav"
                path.write_bytes(_preview(client, versions, profile))
                _, info = read_audio(path)
                if not info.has_enough_audio or "possible_clipping" in info.warnings:
                    raise ValueError(f"Insufficient or clipped reference: {profile[0]}")
                references[role] = [path]
            except (httpx.HTTPError, ValueError, RuntimeError) as exc:
                errors[role] = str(exc)
        result["reference_errors"] = errors
        context = ShortContext(references, embedder, thresholds)
        loaded = set()

        def local_path(row):
            return Path(tmp) / (row["audio_sha256"] + ".wav")

        def measure(pos, attempt):
            route = _audio_route(job_id, pos, attempt)
            entry = {"job_id": job_id, "position": pos, "attempt": attempt, "audio_url": result["base_url"] + route}
            current = _candidate(job, pos, attempt)
            entry["candidate"] = current
            target = current["character_id"]
            if target in errors:
                raise ValueError(errors[target])
            data = _download(client, route)
            entry["audio_sha256"] = sha256(data).hexdigest()
            path = local_path(entry) if thresholds and recognizer is not None else Path(tmp) / "candidate.wav"
            path.write_bytes(data)
            info = sf.info(path)
            if (info.format, info.samplerate, info.channels, info.subtype) != ("WAV", 24000, 1, "PCM_16"):
                raise ValueError("Expected a 24 kHz mono PCM16 WAV")
            report = evaluate_segment(
                audio_path=path, character_id=target, references=references, embedder=embedder,
                segment_id=current["segment_id"], expected_text=current["text"],
                synthesis_text=current["synthesis_text"],
                voice_profile_version=current["voice_profile_version"],
                thresholds=thresholds, retries_completed=attempt, recognizer=recognizer,
            )
            report["audio"]["path"] = route
            for role, details in report["reference_audio"].items():
                details[0]["path"] = f"/voices/{_id(profiles[role][0])}/preview"
                details[0]["sha256"] = profiles[role][2]
            entry["quality"] = report
            return entry

        def inspect_short(entry):
            quality = entry["quality"]
            if errors or quality["identity"]["status"] != "insufficient_audio":
                return
            # Only recheck selected earlier takes when the short clip could use them.
            if (quality["audio"]["can_probe_short"] and thresholds and recognizer is not None
                    and len(references) >= 2):
                earlier = [s for s in job["segments"][:entry["position"]] if s["state"] == "accepted"
                           and s["input"]["character_id"] == quality["character_id"]]
                for prior in earlier[-8:]:
                    pos = prior["position"]
                    if pos in loaded:
                        continue
                    loaded.add(pos)
                    try:
                        anchor = measure(pos, prior["attempt"])
                        context.remember(anchor, local_path(anchor))
                    except (ValueError, KeyError, OSError, RuntimeError, httpx.HTTPError):
                        result.setdefault("skipped_context_positions", []).append(pos)
            context.inspect(entry, local_path(entry))

        for segment in pending:
            pos, attempt = segment["position"], segment["attempt"]
            entry = {"position": pos, "attempt": attempt}
            result["results"].append(entry)
            try:
                if attempt > MAX_RETRIES:
                    raise ValueError("Unexpected attempt beyond B retry limit")
                history = [measure(pos, n) for n in range(attempt)] if include_history else []
                entry.update(measure(pos, attempt))
                entry["history"] = history
                inspect_short(entry)
                plan = decide_segment(entry, history, segment, max_retries)
                if errors or (attempt and not include_history):
                    plan["stop_reason"] = "incomplete_evidence"
                    plan["payload"] = {"action": "manual", "reason": "参考或历史候选不完整，请人工复核"}
                entry["decision"] = plan
                entry["suggestion"] = plan["payload"]
                entry["quality"]["retry_suggestion"] = decide_retry(entry["quality"], attempt, max_retries, plan=plan)
                context.remember(entry, local_path(entry))
            except (ValueError, KeyError, OSError, RuntimeError, httpx.HTTPError) as exc:
                entry["error"] = str(exc)
                entry["suggestion"] = {"action": "manual", "reason": "输入或推理异常，请先排查"}
    return result


def decision(action, reason, attempt, *, speed=None, instruction=None, synthesis_text=None, selected_attempt=None):
    if action not in ("accept", "retry", "manual") or not reason.strip():
        raise ValueError("A valid action and a nonempty reason are required")
    tweaks = {k: v for k, v in dict(speed=speed, instruction=instruction,
                                    synthesis_text=synthesis_text).items() if v is not None}
    if action == "retry" and attempt >= 2:
        return {"action": "manual", "reason": "已达两次重试上限，请人工复核"}
    if len(tweaks) != int(action == "retry"):
        raise ValueError("Only retry takes exactly one adjustment")
    if speed is not None and not 0.5 <= speed <= 2:
        raise ValueError("speed must be in [0.5, 2.0]")
    if any(isinstance(v, str) and not v.strip() for v in tweaks.values()):
        raise ValueError("Empty adjustment")
    if selected_attempt is not None:
        if action != "accept" or type(selected_attempt) is not int or not 0 <= selected_attempt <= attempt:
            raise ValueError("Only accept can select an existing candidate")
        tweaks["selected_attempt"] = selected_attempt
    return {"action": action, "reason": reason.strip(), **tweaks}


def review_one(client, scan, position, attempt, action, reason, *, submit=False, source="operator", **changes):
    """Revalidate source material before sending exactly one decision."""
    if scan.get("offline_snapshot") or scan.get("base_url", "").startswith("offline:"):
        raise ValueError("Offline snapshots cannot be submitted to B")
    if "rounds" in scan:
        matches = [s for s in scan["rounds"] if s["job_id"] == scan["job_id"] and
                   any((r["position"], r["attempt"]) == (position, attempt) for r in s["results"])]
        if not matches:
            raise ValueError("No matching candidate in this automatic review report")
        scan = matches[-1]
    if scan["base_url"] != str(client.base_url).rstrip("/"):
        raise ValueError("Report belongs to a different B service")
    rows = [r for r in scan["results"] if (r["position"], r["attempt"]) == (position, attempt)]
    if len(rows) != 1 or "quality" not in rows[0] or "error" in rows[0]:
        raise ValueError("No valid scan for this position and attempt")
    row = rows[0]
    job_id = scan["job_id"]
    payload = decision(action, reason, attempt, **changes)
    selected = payload.get("selected_attempt", attempt)
    chosen = next((item for item in [row, *row.get("history", [])] if item["attempt"] == selected), None)
    if chosen is None:
        raise ValueError("Selected candidate was not evaluated. Scan with history first.")
    output = {"job_id": job_id, "base_url": scan["base_url"], "position": position, "attempt": attempt,
              "source": source, "payload": payload, "status": "preview"}
    if not submit:
        return output
    job = _job(client, job_id)
    if not 0 <= position < len(job["segments"]):
        raise ValueError("Unknown position")
    segment = job["segments"][position]
    allowed = segment["state"] == "review" or (
        source == "operator" and segment["state"] == "manual" and action == "accept")
    if (job["cancel_requested"] or job["state"] in ("cancelled", "failed", "completed")
            or not allowed or segment["attempt"] != attempt):
        raise ValueError("Stale review or cancelled job. Scan again.")
    current = row["candidate"]
    versions, profiles = _versions(client), _profiles(job)
    roles = profiles if source != "operator" else [current["character_id"]]
    for role in roles:
        _preview(client, versions, profiles[role])
    for snapshot in ([row, chosen] if selected != attempt else [row]):
        n = snapshot["attempt"]
        if _candidate(job, position, n) != snapshot["candidate"]:
            raise ValueError("Candidate metadata changed. Scan again.")
        audio = _download(client, _audio_route(job_id, position, n))
        if sha256(audio).hexdigest() != snapshot["audio_sha256"]:
            raise ValueError("Candidate audio changed. Scan again.")
    response = client.post(f"/jobs/{_id(job_id)}/segments/{position}/review/{attempt}", json=payload)
    if response.status_code == 409:
        latest = _job(client, job_id)["segments"][position]
        output.update(status="conflict", current_state=latest["state"], current_attempt=latest["attempt"])
    else:
        response.raise_for_status()
        output.update(status="submitted", response=response.json())
    return output
