"""Short probes inform human listening only, including after aggregation."""
from hashlib import sha256
from io import BytesIO

import httpx
import numpy as np
import pytest
import soundfile as sf

from voice_quality.audio import read_audio
from voice_quality.b_review import scan_job
from voice_quality.policy import plan_review
from voice_quality.report_store import ReportStore
from voice_quality.scoring import Thresholds
from voice_quality.short_context import ShortContext, assess_probe

LIMITS = Thresholds(.55, .1)
PROFILES = {"a": np.array([1., 0.]), "b": np.array([0., 1.])}


def row(n, short=False):
    c = dict(character_id="a", segment_id=f"s{n}", text=f"台词{n}", synthesis_text=f"台词{n}",
             voice_id="voice", voice_profile_version=1, reference_sha256="ref", script_version=2)
    q = dict(audio=dict(can_probe_short=short, has_enough_audio=not short, warnings=[]),
             identity={"status": "insufficient_audio" if short else "identity_pass"},
             content_check=dict(status="insufficient_audio" if short else "pass", cer=0))
    return dict(job_id="job", position=n, attempt=0, candidate=c, audio_sha256=f"hash{n}", quality=q)


class Model:
    metadata = {"fixture": True}

    def embed(self, path):
        return PROFILES[path], None, True

    def short_probe(self, path):
        return PROFILES[path]


def context():
    return ShortContext({"a": ["a"], "b": ["b"]}, Model(), LIMITS)


@pytest.mark.parametrize("case", ["text", "synthesis", "same_as_probe", "id", "hash", "ref", "retry",
                                  "version", "project", "job", "voice", "role", "profile", "future",
                                  "clipped", "manual", "changed", "flagged", "content", "short"])
def test_disallow_dependent_or_untrusted_history(case):
    pool = context()
    old, second, probe = row(0), row(1), row(2, True)
    c, q = second["candidate"], second["quality"]
    if case == "text":
        c["text"] = "台词0！"
    elif case == "synthesis":
        c["synthesis_text"] = "台词0"
    elif case == "same_as_probe":
        c["text"] = "台词2"
    elif case == "id":
        c["segment_id"] = "s0"
    elif case == "hash":
        second["audio_sha256"] = old["audio_sha256"]
    elif case == "ref":
        second["audio_sha256"] = "ref"
    elif case == "retry":
        second.update(position=0, attempt=1)
    elif case == "version":
        c["script_version"] = 1
    elif case == "project":
        c["project_id"] = "other"
    elif case == "job":
        second["job_id"] = "other"
    elif case == "voice":
        c["reference_sha256"] = "other"
    elif case == "role":
        c["character_id"] = "b"
    elif case == "profile":
        c["voice_profile_version"] = 2
    elif case == "future":
        second["position"] = 3
    elif case == "clipped":
        q["audio"]["warnings"] = ["possible_clipping"]
    elif case == "manual":
        second["suggestion"] = {"action": "manual"}
    elif case == "changed":
        q["script_changed"] = True
    elif case == "flagged":
        q["identity"]["status"] = "identity_flagged"
    elif case == "content":
        q["content_check"]["status"] = "needs_review"
    elif case == "short":
        second = row(1, True)
    pool.remember(old, "a")
    pool.remember(second, "a")
    pool.inspect(probe, "a")
    detail = probe["quality"]["short_context"]
    assert detail["status"] == "insufficient_context" and len(detail["anchors"]) <= 1
    assert "pooled_similarity" not in detail


def test_reference_conflict_veto_even_if_aggregate_would_pass():
    refs = {"a": [1, 0], "b": [0, 1]}
    detail = assess_probe([.65, .76], "a", refs, [[.84, .54], [.83, .56]], LIMITS)
    assert detail["reference_margin"] < 0 and detail["pooled_margin"] > LIMITS.margin_min
    assert detail["status"] == "role_conflict"


def test_tiny_clip_never_gets_a_score_and_pool_is_bounded():
    pool = context()
    for i in range(9):
        pool.remember(row(i), "a")
    probe = row(9, True)
    probe["quality"]["audio"]["can_probe_short"] = False
    pool.inspect(probe, "a")
    assert probe["quality"]["short_context"]["status"] == "unusable_probe"
    good = row(10, True)
    pool.inspect(good, "a")
    assert [a["position"] for a in good["quality"]["short_context"]["anchors"]] == [8, 7, 6, 5, 4]
    assert plan_review(good["quality"])["payload"]["action"] == "manual"


def wav(seconds, hz):
    stream = BytesIO()
    sf.write(stream, .12 * np.sin(np.arange(24000 * seconds) * hz), 24000, format="WAV", subtype="PCM_16")
    return stream.getvalue()


@pytest.mark.parametrize("state", ["review", "accepted"])
@pytest.mark.parametrize("speaker,expected", [("a", "consistent"), ("b", "role_conflict")])
def test_scan_uses_only_independent_history_and_archives_diagnostics(tmp_path, state, speaker, expected):
    refs = {"a": wav(3, .1), "b": wav(3, .2)}
    clips = [wav(2, .3), wav(3, .4), wav(1, .5)]
    texts = ["他朝前走", "四周安静", "你来啦"]
    job = dict(job_id="j", state="awaiting_review", cancel_requested=False, segments=[])
    for pos, character in enumerate(["a", "a", "a", "b"]):
        digest = sha256(refs[character]).hexdigest()
        item = dict(character_id=character, voice_id=character, segment_id=f"s{pos}",
                    text=texts[pos] if pos < 3 else "等待")
        candidate = dict(**item, synthesis_text=item["text"], reference_sha256=digest, script_version=1,
                         voice_profile_version=1, attempt=0)
        job["segments"].append(dict(position=pos, attempt=0, state=[state, state, "review", "pending"][pos],
            input=dict(**item, voice_snapshot=[1, digest, "transcript"]), candidates=[candidate] if pos < 3 else []))

    def respond(req):
        assert req.method == "GET"
        path = req.url.path
        if path == "/jobs/j":
            return httpx.Response(200, json=job)
        if path == "/voices":
            return httpx.Response(200, json=[dict(voice_id=k, version=1) for k in refs])
        if path.startswith("/voices/"):
            return httpx.Response(200, content=refs[path.split("/")[2]])
        return httpx.Response(200, content=clips[int(path.split("/")[4])])

    class Fake(Model):
        def transcribe(self, waveform):
            return {2: texts[0], 3: texts[1], 1: texts[2]}[len(waveform) // 16000]

        def embed(self, path):
            key = "b" if path.read_bytes() == refs["b"] else "a"
            return PROFILES[key], read_audio(path)[1], False

        def short_probe(self, path):
            assert path.read_bytes() == clips[2]
            return PROFILES[speaker]

    with httpx.Client(base_url="http://testserver", transport=httpx.MockTransport(respond)) as client:
        result = scan_job(client, "j", Fake(), LIMITS, recognizer=Fake())
    assert len(result["results"]) == (1 if state == "accepted" else 3)
    last = result["results"][-1]
    assert last["quality"]["identity"]["self_similarity"] is None
    detail = last["quality"]["short_context"]
    assert detail["status"] == expected and detail["diagnostic_only"]
    assert last["suggestion"]["action"] == "manual"
    assert (last["decision"]["issue"] == "role_confusion") == (speaker == "b")
    store = ReportStore(tmp_path / "report.db")
    store.ingest(result)
    assert store.segments("j")["items"][2]["short_context_status"] == expected
    assert store.history("j", 2)["attempts"][0]["quality"]["short_context"] == detail
