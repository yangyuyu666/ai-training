"""Protocol checks without GPU, network or model weights."""

from hashlib import sha256
from io import BytesIO
import json

import httpx
import numpy as np
import pytest
import soundfile as sf

from voice_quality.audio import read_audio
from voice_quality.b_review import decision, review_one, scan_job
from voice_quality.scoring import Thresholds


def wav(rate=24000, seconds=3):
    data = BytesIO()
    sf.write(data, np.sin(np.arange(seconds * rate) * .12) * .12, rate, format="WAV", subtype="PCM_16")
    return data.getvalue()


class Fixed:
    metadata = {"test": True}

    def embed(self, path):
        return np.array([1., 0.]), read_audio(path)[1], False


@pytest.fixture()
def backend():
    reference = wav(22050)
    digest = sha256(reference).hexdigest()
    fields = {"character_id": "role", "segment_id": "seg", "voice_id": "voice", "text": "原文"}
    candidate = {**fields, "script_version": "v1", "voice_profile_version": 1,
                 "reference_sha256": digest, "synthesis_text": "读音", "attempt": 1}
    segment = {"position": 0, "state": "review", "attempt": 1,
               "input": {**fields, "voice_snapshot": [1, digest, "transcript"]},
               "candidates": [{**candidate, "attempt": 0}, candidate]}
    job = {"job_id": "job", "state": "awaiting_review", "segments": [segment], "cancel_requested": False}
    state = {"job": job, "seg": segment, "reference": reference, "version": 1, "audio": wav(),
             "requests": [], "posts": [], "conflict": False}

    def process(req):
        path = req.url.path
        state["requests"].append((req.method, path))
        if path == "/jobs/job":
            return httpx.Response(200, json=job)
        if path == "/voices":
            return httpx.Response(200, json=[{"voice_id": "voice", "version": state["version"]}])
        if path == "/voices/voice/preview":
            return httpx.Response(200, content=state["reference"])
        if path == "/jobs/job/segments/0/candidates/1":
            return httpx.Response(200, content=state["audio"])
        if path == "/jobs/job/segments/0/candidates/0":
            return httpx.Response(200, content=state.get("old_audio", wav(seconds=4)))
        if path == "/jobs/job/segments/0/review/1" and req.method == "POST":
            state["posts"].append(json.loads(req.content))
            if state["conflict"]:
                segment.update(state="pending", attempt=2)
                return httpx.Response(409)
            return httpx.Response(200, json={"job_id": "job"})
        pytest.fail(str(req))

    with httpx.Client(base_url="http://testserver", transport=httpx.MockTransport(process)) as client:
        yield client, state


def test_only_active_attempt_and_no_automatic_pass(backend):
    client, state = backend
    scan = scan_job(client, "job", Fixed(), Thresholds(.4, 0))
    row, = scan["results"]
    assert row["quality"]["identity"]["status"] == "identity_pass"
    assert row["quality"]["expected_text"] == "原文"
    assert row["candidate"]["synthesis_text"] == "读音"
    assert row["quality"]["content_check"] == {"status": "not_run", "cer": None}
    assert row["suggestion"]["action"] == "manual"
    before = len(state["requests"])
    assert review_one(client, scan, 0, 1, "retry", "太快", speed=.9)["status"] == "preview"
    assert len(state["requests"]) == before and not state["posts"]


@pytest.mark.parametrize("problem", ["version", "hash", "candidate", "format", "script", "missing"])
def test_mismatches_never_submit(backend, problem):
    client, state = backend
    if problem == "version":
        state["version"] = 2
    elif problem == "hash":
        state["reference"] = wav(16000)
    elif problem == "candidate":
        state["seg"]["candidates"][1]["voice_profile_version"] = 3
    elif problem == "script":
        state["seg"]["candidates"][1]["script_version"] = "v2"
    elif problem == "missing":
        state["seg"]["candidates"].pop()
    else:
        state["audio"] = wav(16000)
    scan = scan_job(client, "job", Fixed())
    assert "error" in scan["results"][0]
    with pytest.raises(ValueError):
        review_one(client, scan, 0, 1, "accept", "ok", submit=True)
    assert not state["posts"]


def test_short_candidate(backend):
    client, state = backend
    state["audio"] = wav(seconds=1)
    row, = scan_job(client, "job", Fixed())["results"]
    assert row["quality"]["identity"]["status"] == "insufficient_audio"
    assert row["suggestion"]["action"] == "manual"


def test_asr_checks_synthesis_text_and_retains_original_script_diff(backend):
    class Recognizer:
        metadata = {"test": True}

        def transcribe(self, waveform):
            assert len(waveform) == 3 * 16000
            return "读音"

    client, state = backend
    row, = scan_job(client, "job", Fixed(), Thresholds(.4, 0), recognizer=Recognizer())["results"]
    content = row["quality"]["content_check"]
    assert content["normalized_expected"] == "读音" and content["cer"] == 0
    assert row["quality"]["script_check"]["counts"]["substitution"] == 2
    assert row["decision"]["issue"] == "script_changed"
    assert row["suggestion"]["action"] == "manual" and not state["posts"]


def test_stale_review_refresh_without_repost(backend):
    client, state = backend
    scan = scan_job(client, "job", Fixed())
    state["conflict"] = True
    receipt = review_one(client, scan, 0, 1, "retry", "太快", speed=.9, submit=True)
    assert receipt["status"] == "conflict" and receipt["current_attempt"] == 2
    assert state["requests"][-1] == ("GET", "/jobs/job")
    assert state["posts"] == [{"action": "retry", "reason": "太快", "speed": .9}]


@pytest.mark.parametrize("change", ["cancel", "accepted", "audio", "preview", "attempt", "version"])
def test_revalidate_before_post(backend, change):
    client, state = backend
    scan = scan_job(client, "job", Fixed())
    if change == "cancel":
        state["job"]["cancel_requested"] = True
    elif change == "accepted":
        state["seg"]["state"] = "accepted"
    elif change == "audio":
        state["audio"] = wav(seconds=4)
    elif change == "preview":
        state["reference"] = wav()
    elif change == "attempt":
        state["seg"]["attempt"] = 2
    else:
        state["version"] = 5
    with pytest.raises(ValueError):
        review_one(client, scan, 0, 1, "accept", "ok", submit=True)
    assert not state["posts"]


def test_nonreview_job_requires_no_audio(backend):
    client, state = backend
    state["seg"]["state"] = "pending"
    assert not scan_job(client, "job", Fixed())["results"]
    assert len(state["requests"]) == 1


def test_retry_settings_and_budget():
    assert decision("retry", "快", 2, speed=.9)["action"] == "manual"
    for kwargs in ({}, {"speed": .3}, {"instruction": " "}, {"speed": .9, "instruction": "慢"}):
        with pytest.raises(ValueError):
            decision("retry", "快", 1, **kwargs)
    with pytest.raises(ValueError):
        decision("accept", "ok", 0, speed=.9)
    assert decision("retry", "多音字", 0, synthesis_text="改读音")["synthesis_text"] == "改读音"


def test_historical_candidate_must_match_before_acceptance(backend):
    client, state = backend
    scan = scan_job(client, "job", Fixed(), include_history=True)
    audit = {"job_id": "job", "rounds": [scan]}
    state["seg"]["state"] = "manual"
    state["old_audio"] = wav(seconds=5)
    with pytest.raises(ValueError, match="audio changed"):
        review_one(client, audit, 0, 1, "accept", "试听选旧版", selected_attempt=0, submit=True)
    assert not state["posts"]
    state["old_audio"] = wav(seconds=4)
    review_one(client, audit, 0, 1, "accept", "试听选旧版", selected_attempt=0, submit=True)
    assert state["posts"] == [{"action": "accept", "reason": "试听选旧版", "selected_attempt": 0}]
    with pytest.raises(ValueError):
        decision("manual", "待复核", 1, selected_attempt=0)
