"""Read A/B two-version exports without extracting paths or replaying B's reviews."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import soundfile as sf

from .audio import read_audio
from .b_review import _candidate
from .evaluator import evaluate_segment
from .policy import MAX_RETRIES, decide_segment
from .scoring import decide_retry
from .short_context import ShortContext


def _read(archive, name):
    if archive.getinfo(name).file_size > 32 * 1024 * 1024:
        raise ValueError(f"Bundle member too large: {name}")
    return archive.read(name)


def _json(archive, name):
    return json.loads(_read(archive, name).decode("utf-8-sig"))


def _check(condition, message):
    if not condition:
        raise ValueError(message)


def _wav(archive, name, digest, tmp):
    data = _read(archive, name)
    _check(sha256(data).hexdigest() == digest, f"SHA-256 mismatch: {name}")
    path = tmp / (digest + ".wav")
    if not path.exists():
        path.write_bytes(data)
    return path


def validate(a, b, tmp):
    """Cross-check every locator before allowing any measurements."""
    for archive in (a, b):
        _check(len(set(archive.namelist())) == len(archive.namelist()), "Duplicate ZIP member")
    scene = _json(a, "demo/scene.json")
    _check(scene == _json(b, "scene.json"), "A/B scene mismatch")
    roles = {r["character_id"]: r for r in scene["roles"]}
    _check(len(roles) == len(scene["roles"]), "Duplicate character")
    manifest = _json(b, "manifest.json")
    index = {(r["job_id"], r["position"], r["attempt"]): r for r in manifest}
    _check(len(index) == len(manifest), "Duplicate candidate locator")
    jobs, records, refs, previous, cached = [], [], {}, {}, set()
    _check(scene["since_version"] < scene["script_version"], "Invalid version order")
    for v in (scene["since_version"], scene["script_version"]):
        _check(type(v) is int and v > 0, "Invalid version")
        script = _json(a, f"demo/job-v{v}.json")
        job = _json(b, f"snapshots/job-v{v}.json")
        _check(script["project_id"] == job["project_id"] == scene["project_id"]
               and job.get("chapter_id") in (None, scene["chapter_id"])
               and script["script_version"] == job["script_version"] == v
               and job["state"] == "completed" and script["require_review"] is True,
               f"Project, chapter, version or job state mismatch at v{v}")
        current = {s["segment_id"]: s for s in script["segments"]}
        _check(len(current) == len(job["segments"]) == len(script["segments"]) > 0,
               "Missing or duplicate segment")
        if jobs:
            changed = {sid for sid in current if previous.get(sid) != current[sid]}
            _check(changed == set(scene["changed_segment_ids"])
                   and previous.keys() - current.keys() == set(scene["invalidated_segment_ids"]),
                   "A version changes do not match scene")
        previous = current
        hits = total = 0
        for pos, seg in enumerate(job["segments"]):
            item = seg["input"]
            original = script["segments"][pos]
            role = roles[item["character_id"]]
            _check(seg["position"] == pos and role["voice_id"] == item["voice_id"]
                   and all(item[k] == val for k, val in original.items()), f"Script mismatch v{v} p{pos}")
            _check(0 <= seg["attempt"] <= MAX_RETRIES and len(seg["candidates"]) == seg["attempt"] + 1,
                   "Incomplete retry sequence")
            for n in range(seg["attempt"] + 1):
                locator = (job["job_id"], pos, n)
                row = index.pop(locator, None)
                _check(row is not None, f"Missing candidate {locator}")
                _candidate(job, pos, n)
                cand = next(c for c in seg["candidates"] if c["attempt"] == n)
                _check(row["chapter_id"] == scene["chapter_id"] and row["role"] == role["name"]
                       and all(row[k] == val for k, val in cand.items()
                               if k not in {"url", "review", "review_history"}), f"Manifest mismatch {locator}")
                if n == 0:
                    _check(row["instruction"] == original["delivery"]["instruction"],
                           f"Initial instruction mismatch {locator}")
                transcript = json.dumps(row["reference_transcript"], ensure_ascii=False).encode()
                _check(sha256(transcript).hexdigest() == item["voice_snapshot"][2],
                       "Reference transcript mismatch")
                ref = _wav(b, row["reference_file"], row["reference_sha256"], tmp)
                key = row["character_id"]
                _check(refs.setdefault(key, [ref]) == [ref], "Voice changed between versions")
                path = _wav(b, row["audio_file"], row["sha256"], tmp)
                info = sf.info(path)
                _check((info.format, info.samplerate, info.channels, info.subtype) == ("WAV", 24000, 1, "PCM_16")
                       and info.samplerate == row["sample_rate"]
                       and abs(info.duration - row["duration_seconds"]) <= .005, f"Invalid WAV {locator}")
                cache_key = tuple(row[k] for k in ("sha256", "voice_id", "reference_sha256", "synthesis_text",
                                                  "instruction", "speed", "model"))
                if row["cache_hit"]:
                    _check(cache_key in cached, f"Unverified cache hit {locator}")
                    hits += 1
                cached.add(cache_key)
                total += 1
                records.append(row)
        _check(job["metrics"]["cache_hits"] == hits and job["metrics"]["generated_candidates"] == total - hits,
               "B generation counts differ")
        jobs.append(job)
    _check(not index, "Unexpected manifest entries")
    for key, (path,) in refs.items():
        _, info = read_audio(path)
        _check(info.has_enough_audio and "possible_clipping" not in info.warnings, f"Unusable reference {key}")
    return scene, jobs, records, refs


def review_bundle(a_path, b_path, embedder, recognizer, thresholds):
    with TemporaryDirectory() as folder, ZipFile(a_path) as a, ZipFile(b_path) as b:
        tmp = Path(folder)
        scene, jobs, records, refs = validate(a, b, tmp)
        scans = []
        names = {r["character_id"]: r["reference_file"] for r in records}
        measurements, audio = {}, {}
        for job in jobs:
            context = ShortContext(refs, embedder, thresholds)
            scan = dict(job_id=job["job_id"], project_id=scene["project_id"], chapter_id=scene["chapter_id"],
                        script_version=job["script_version"], state="archived", offline_snapshot=True,
                        read_only=True, base_url="offline://bundle", results=[], segment_states=[],
                        thresholds_source="experimental_only", source_state=job["state"])
            scans.append(scan)
            for seg in job["segments"]:
                pos = seg["position"]
                scan["segment_states"].append(dict(position=pos, attempt=seg["attempt"], state="archived"))
                history = []
                candidates = [r for r in records if r["job_id"] == job["job_id"] and r["position"] == pos]
                for r in candidates:
                    digest, n = r["sha256"], r["attempt"]
                    path = tmp / (digest + ".wav")
                    if digest not in audio:
                        audio[digest] = path.read_bytes()
                    key = (digest, r["segment_id"], r["character_id"], r["voice_profile_version"],
                           r["text"], r["synthesis_text"])
                    if key not in measurements:
                        measurements[key] = evaluate_segment(
                            audio_path=path, references=refs, embedder=embedder, recognizer=recognizer,
                            thresholds=thresholds, segment_id=r["segment_id"], character_id=r["character_id"],
                            voice_profile_version=r["voice_profile_version"], expected_text=r["text"],
                            synthesis_text=r["synthesis_text"], retries_completed=n)
                    quality = deepcopy(measurements[key])
                    quality["audio"]["path"] = r["audio_file"]
                    for role, details in quality["reference_audio"].items():
                        details[0].update(path=names[role], sha256=refs[role][0].stem)
                    row = dict(job_id=job["job_id"], position=pos, attempt=n, candidate=r,
                               segment_id=r["segment_id"], script_version=r["script_version"],
                               audio_sha256=digest, quality=quality)
                    # Only the measured prefix is visible. Ignore simulated decisions and later attempts.
                    context.inspect(row, path)
                    plan = decide_segment(row, history, {"input": seg["input"], "candidates": candidates[:n+1]})
                    quality["retry_suggestion"] = decide_retry(quality, n, plan=plan)
                    row.update(decision=plan, suggestion=plan["payload"])
                    scan["results"].append(row)
                    history.append(row)
                    if n == seg["attempt"]:
                        context.remember(row, path)
        return scene, scans, audio, {role: paths[0].read_bytes() for role, paths in refs.items()}


def summarize(rows):
    unique = {}
    for row in rows:
        unique.setdefault(row["audio_sha256"], row)
    def counts(group):
        counter = Counter(r["suggestion"]["action"] for r in group)
        return {key: counter[key] for key in ("accept", "manual", "retry")}
    return dict(records=len(rows), unique_audio=len(unique), cache_hits=sum(r["candidate"]["cache_hit"] for r in rows),
                suggestions=counts(rows), unique_suggestions=counts(unique.values()))
