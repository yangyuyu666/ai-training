"""Windows-only integration check. Run B's real queue against an isolated audio fixture."""
import argparse
from base64 import b64encode
from copy import deepcopy
from html import escape
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from fastapi.testclient import TestClient
import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from voice_quality.automation import run_reviews
from voice_quality.b_review import review_one, scan_job
from voice_quality.bundle import validate
from voice_quality.calibration import load_preview
from voice_quality.cli import write_json
from voice_quality.embedder import CampPlusEmbedder, file_sha256
from voice_quality.report_store import AUDIO_DIR, ReportStore
from voice_quality.sensevoice import SenseVoice
from scripts.run_b_replay import replay_patch, wait_for_review
from scripts.review_bundle import WORKSPACE

OUT = ROOT / "reports/live/chidao-replay"
NOTE = "本地临时 B 服务，合成器回放已有 WAV。阈值只用于隔离演练。操作员动作由脚本模拟，未向团队服务发送请求。"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def load_fixture(a_path, b_path, folder):
    with ZipFile(a_path) as a, ZipFile(b_path) as b:
        scene, _, rows, refs = validate(a, b, folder)
        scripts = [json.loads(a.read(f"demo/job-v{v}.json").decode("utf-8-sig")) for v in (1, 2)]
    profiles, clips = {}, {}
    for row in rows:
        ref = refs[row["character_id"]][0]
        profiles[row["voice_id"]] = dict(reference_wav=ref.name, transcript=row["reference_transcript"],
                                          version=row["voice_profile_version"])
        clips[(row["script_version"], row["position"], row["attempt"])] = row
    write_json(folder / "voices.json", profiles)
    return scene, scripts, clips


def double_line(data):
    samples, rate = sf.read(BytesIO(data), dtype="int16")
    result = BytesIO()
    sf.write(result, np.concatenate((samples, np.zeros(rate // 4, dtype="int16"), samples)),
             rate, format="WAV", subtype="PCM_16")
    return result.getvalue()


def replay_engine(clips, folder, injected_id):
    """Lookup by the actual requested inputs. No B review metadata affects C's decisions."""
    records = {(r["segment_id"], r["instruction"], r["speed"]): r for r in clips.values()}
    original = clips[1, 2, 0]

    class Replay:
        def __init__(self, profiles, model_dir):
            self.profiles = profiles

        def synthesize_segment(self, segment, output_dir, *, speed):
            sid = segment["segment_id"]
            direction = segment["delivery"]["instruction"]
            if sid == injected_id:
                row = original
                require(speed == 1, "Unexpected speed correction")
            else:
                row = records[sid, direction, speed]
            require(segment["text"] == row["synthesis_text"] and segment["character_id"] == row["voice_id"],
                    "Unexpected replay binding or text")
            data = (folder / (row["sha256"] + ".wav")).read_bytes()
            if sid == injected_id and direction == original["instruction"]:
                data = double_line(data)
            output_dir.mkdir(parents=True)
            path = output_dir / (sid + ".wav")
            path.write_bytes(data)
            return dict(**segment, instruction=direction, speed=speed, voice_profile_version=row["voice_profile_version"],
                        reference_sha256=row["reference_sha256"], audio_path=str(path), sample_rate=24000,
                        duration_seconds=sf.info(path).duration, elapsed_seconds=0, peak_cuda_mib=None)
    return Replay


def setup_ffmpeg(folder):
    if shutil.which("ffmpeg"):
        return os.environ["PATH"]
    import imageio_ffmpeg
    shutil.copyfile(imageio_ffmpeg.get_ffmpeg_exe(), folder / "ffmpeg.exe")
    return str(folder) + os.pathsep + os.environ["PATH"]


def check_sequence(data, tracks):
    """Verify the actual selected takes in order even after B applies loudness normalization."""
    waveform, rate = sf.read(BytesIO(data), dtype="float64")
    cursor, scores = 0, []
    for clip in tracks:
        original, source_rate = sf.read(BytesIO(clip), dtype="float64")
        require(source_rate == rate == 24000, "Unexpected sample rate")
        part = waveform[cursor:cursor+len(original)]
        require(len(part) == len(original), "Truncated export")
        norm = np.linalg.norm(original) * np.linalg.norm(part)
        score = float(np.dot(original, part) / norm) if norm else 0.0
        require(score > .9, f"Export differs from selected take at position {len(scores)}: {score:.4f}")
        scores.append(score)
        cursor += len(original) + rate // 4
    return scores


def preview_audio(tracks, fmt):
    samples = []
    for track in tracks:
        if samples:
            samples.append(np.zeros(6000, dtype="int16"))
        samples.append(sf.read(BytesIO(track), dtype="int16")[0])
    buffer = BytesIO()
    sf.write(buffer, np.concatenate(samples), 24000, format=fmt.upper())
    return buffer.getvalue()


def export_audio(client, job_id, name, seconds, tracks, output, *, preview=False):
    exports = {}
    for fmt in ("wav", "mp3"):
        data = (preview_audio(tracks, fmt) if preview else
                client.get(f"/jobs/{job_id}/export/{fmt}").raise_for_status().content)
        info = sf.info(BytesIO(data))
        require(info.format.lower() == fmt and info.samplerate == 24000 and info.channels == 1
                and abs(info.duration - seconds) < .1, "Unexpected chapter format or duration")
        filename = name + "." + fmt
        (output / filename).write_bytes(data)
        exports[filename] = dict(source="soundfile_preview" if preview else "b_export",
                                 seconds=info.duration, sha256=sha256(data).hexdigest(),
                                 selected_take_correlations=check_sequence(data, tracks))
    return exports


def listening_page(runs, output):
    def player(title, data):
        return (f'<audio controls preload="none" aria-label="{escape(title)}" '
                f'src="data:audio/wav;base64,{b64encode(data).decode()}"></audio>')

    def track(item):
        data = (AUDIO_DIR / (item["sha256"] + ".wav")).read_bytes()
        require(sha256(data).hexdigest() == item["sha256"], "Replay cache changed")
        return player(item["transcript"], data)

    v1, v2, fault = runs
    source = ("本地拼接预览，未使用 B 的 FFmpeg 编码。" if v1["exports"]["v1.wav"]["source"] == "soundfile_preview"
              else "两版均由本地 B 的导出接口合并。")
    before, after = fault["checks"][2], fault["checks"][-1]
    cards = []
    for label, status, item in [("初次候选 · 注入重复", "建议重试", before), ("重试候选 · 回放原录音", "复检通过", after)]:
        cards.append(f"""<article><small>{label}</small><h3>{escape(item['transcript'])}</h3>
        {track(item)}<p>字符错误率 <b>{item['cer']:.0%}</b>　音色相似度 {item['similarity']:.4f}</p>
        <strong>{status}</strong></article>""")
    chapters = []
    for run, title in [(v1, "第一版 · 张三降速至 0.9 倍"), (v2, "第二版 · 指令要求重读“才”")]:
        name = run["name"] + ".wav"
        chapters.append(f"""<article><h3>{title}</h3>
          {player(title, (output / name).read_bytes())}
          <p>全章 {run['exports'][name]['seconds']:.2f} 秒　·　命中 {len(run['cache_positions'])} 段缓存</p></article>""")
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>韵诵千言 · 重试演练</title>
    <style>
    *{{box-sizing:border-box}}body{{background:#f4f4ed;color:#143c39;margin:0;font:16px/1.65 "Microsoft YaHei",sans-serif}}
    main{{width:min(1000px,92%);margin:42px auto}}header{{background:#113f3b;color:white;padding:26px 32px;border-radius:20px}}
    h1,h2,h3{{font-family:SimSun,serif;line-height:1.4}}h1{{font-size:clamp(25px,4vw,42px);margin:14px 0}}
    h2{{margin:30px 0 10px}}h3{{font-size:20px;margin:10px 0}}small{{font-size:14px;letter-spacing:1px}}
    section{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin:12px 0}}
    article{{background:white;padding:22px;border-radius:16px;border:1px solid #d8e0db}}audio{{width:100%}}
    p{{margin:8px 0}}strong{{color:#126253}}.compare article:first-child strong{{color:#a75110}}
    footer{{border-top:1px solid #cdd4d1;margin-top:28px;padding:16px 0;font-size:14px}}
    @media(max-width:760px){{section{{grid-template-columns:1fr}}header{{padding:20px}}}}
    </style><main><header><small>韵诵千言　/　《迟到》　/　组内联调</small>
    <h1>四句台词，只重试重复的一句</h1>
    <p>演练在第三句人为加入一次重复。C 检出重复后，向本地 B 队列提交一次朗读指令调整。其余三句沿用缓存。</p></header>
    <h2>听听第三句的差别</h2>
    <p>目标台词为“李四低下头，小声说：”。重试时回放已有的干净录音，用于验证审核、重试和复检流程。此处没有运行新一轮 CosyVoice 推理。</p>
    <section class="compare">{''.join(cards)}</section>
    <p>发给本地 B 的新指令　“{escape(fault['retry_instruction'])}”</p>
    <h2>原始两版全章对听</h2><p>{source}张三的短句不足 2 秒，仍需真人试听。第一版降速和两版人工放行均为模拟操作。</p>
    <section>{''.join(chapters)}</section>
    <footer>音色相似度是余弦分数，判断使用实验阈值。字符错误率按规范化合成文本计算。音频仅供本组内部联调。</footer></main>
    <script>document.addEventListener('play',e=>document.querySelectorAll('audio').forEach(a=>{{if(a!==e.target)a.pause()}}),true)</script></html>"""


def archive_candidates(client, job, clips, injected):
    expected = {}
    for s in job["segments"]:
        pos = s["position"]
        for c in s["candidates"]:
            n = c["attempt"]
            data = client.get(c["url"]).raise_for_status().content
            digest = sha256(data).hexdigest()
            if injected and pos == 2 and n == 0:
                require(not c["cache_hit"] and digest != clips[1, 2, 0]["sha256"], "Missing repeat injection")
            else:
                key = (1, pos, 0) if injected else (c["script_version"], pos, n)
                require(digest == clips[key]["sha256"], "Mismatch between B and source WAV")
            AUDIO_DIR.mkdir(exist_ok=True, parents=True)
            (AUDIO_DIR / (digest + ".wav")).write_bytes(data)
            expected[pos, n] = digest
    return expected


def exercise(client, script, name, clips, model, asr, limits, store, *, output=OUT, preview=False):
    require(isinstance(client, TestClient) and str(client.base_url).rstrip("/") == "http://testserver",
            "This exercise accepts only the in-process B client")
    injected = name == "repeat"
    job_id = client.post("/jobs", json=script).raise_for_status().json()["job_id"]
    require(client.post("/jobs", json=script).raise_for_status().json()["job_id"] == job_id,
            "Repeated submission created another job")
    initial = wait_for_review(client, job_id)
    require(all(s["state"] == "review" for s in initial["segments"]), "Expected four review items")
    version = script["script_version"]
    audit_path = output / (name + ".json")
    events = []
    if name == "v1":
        # B only permits retry while the candidate is still awaiting review.
        first = scan_job(client, job_id, model, limits, recognizer=asr, include_history=True)
        require(first["results"][1]["suggestion"]["action"] == "manual", "Short audio must be held")
        receipt = review_one(client, first, 1, 0, "retry", "模拟操作员指定降速，对照 B 的已有录音",
                             speed=.9, submit=True, source="operator")
        require(receipt["status"] == "submitted", "Speed retry was rejected")
        events.extend([first, receipt])
        wait_for_review(client, job_id)
    audit = run_reviews(client, job_id, model, asr, limits, submit=True, poll_seconds=.1, timeout_seconds=90)
    events.append(audit)
    require(audit["status"] == "manual_review", "Unexpected automatic stop: " + str(audit.get("error", audit["status"])))
    measured = [r for scan in audit["rounds"] for r in scan["results"]]
    actions = [(r["position"], r["attempt"], r["suggestion"]["action"]) for r in measured]
    expected = [(0, 0, "accept"), (1, int(name == "v1"), "manual"),
                (2, 0, "retry" if injected else "accept"), (3, 0, "accept")]
    if injected:
        expected.append((2, 1, "accept"))
        before, after = measured[2], measured[4]
        require(before["decision"]["issue"] == "repetition" and
                set(before["suggestion"]) == {"action", "reason", "instruction"} and
                after["candidate"]["instruction"] == before["suggestion"]["instruction"]
                and after["history"][0]["audio_sha256"] == before["audio_sha256"],
                "Correction did not reach B or the initial candidate was lost")
    require(actions == expected and audit["retry_count"] == int(injected), f"Unexpected decisions: {actions}")
    require(client.get(f"/jobs/{job_id}/export/wav").status_code == 409, "Manual review must block export")
    # Simulate the final human step ONLY in this temporary queue. No real listener verdict.
    if not injected:
        accept = review_one(client, audit, 1, int(name == "v1"), "accept", "模拟人工放行，仅验证导出接口",
                            source="operator", submit=True)
        require(accept["status"] == "submitted", "Manual resolution failed")
        events.append(accept)
    job = client.get(f"/jobs/{job_id}").raise_for_status().json()
    require(job["state"] == ("manual_review" if injected else "completed"), "Unexpected B terminal state")
    hashes = archive_candidates(client, job, clips, injected)
    require(all(hashes[r["position"], r["attempt"]] == r["audio_sha256"] for r in measured),
            "Reviewed audio changed")
    hits = [s["position"] for s in job["segments"] if s["candidates"][0]["cache_hit"]]
    require(hits == {"v1": [], "v2": [0, 2, 3], "repeat": [0, 1, 3]}[name], "Unexpected cache reuse")
    exports = {}
    if not injected:
        seconds = sum(s["candidates"][s["attempt"]]["duration_seconds"] for s in job["segments"]) + .75
        tracks = [(AUDIO_DIR / (hashes[s["position"], s["attempt"]] + ".wav")).read_bytes()
                  for s in job["segments"]]
        exports = export_audio(client, job_id, name, seconds, tracks, output, preview=preview)
    for event in events:
        store.ingest(event)
    checks = [dict(position=r["position"], attempt=r["attempt"], issue=r["decision"]["issue"],
                   action=r["suggestion"]["action"], sha256=r["audio_sha256"],
                   transcript=r["quality"]["content_check"].get("transcript"),
                   cer=r["quality"]["content_check"]["cer"], similarity=r["quality"]["identity"]["self_similarity"])
              for r in measured]
    summary = dict(name=name, job_id=job_id, version=version, cache_positions=hits, checks=checks,
                   auto_retry_count=audit["retry_count"], simulated_speed_retry=name == "v1",
                   retry_instruction=measured[2]["suggestion"].get("instruction"),
                   simulated_accept=not injected, export_blocked_before_resolution=True,
                   final_state=job["state"], exports=exports)
    write_json(audit_path, dict(note=NOTE, summary=summary, events=events, final_job=job))
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview-only", action="store_true", help="Join local tracks without testing B encoding")
    parser.add_argument("--member2", type=Path, default=ROOT.parent / "member2")
    parser.add_argument("--a", type=Path, default=WORKSPACE / "A模块联调包_发BCD.zip")
    parser.add_argument("--b", type=Path, default=WORKSPACE / "B模块质检联调包_发C_2619228.zip")
    args = parser.parse_args()
    output = ROOT / "reports/live/chidao-preview" if args.preview_only else OUT
    source = args.member2.resolve()
    if not (source / "voice_backend/service.py").is_file():
        parser.error("Point --member2 at the B source directory")
    sys.path.insert(0, str(source))
    from voice_backend import service

    output.mkdir(exist_ok=True, parents=True)
    model, asr = CampPlusEmbedder(), SenseVoice()
    config = json.loads((ROOT / "reports/calibration/thresholds.json").read_text(encoding="utf-8"))
    limits = load_preview(config, model.metadata)
    store = ReportStore(ROOT / ".quality/chidao-replay.sqlite3")
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        scene, scripts, clips = load_fixture(args.a, args.b, folder)
        fault = deepcopy(scripts[0])
        fault["script_version"] = "test-repeat"
        fault["segments"][2]["segment_id"] += "-test-repeat"
        replay = replay_engine(clips, folder, fault["segments"][2]["segment_id"])
        with (
            patch.object(service, "DATA", folder / "jobs"),
            patch.object(service, "MODEL", Path("isolated-chidao-replay")),
            patch.object(service, "PROFILES", folder / "voices.json"),
            replay_patch(service, replay),
            patch.dict(os.environ, PATH=os.environ["PATH"] if args.preview_only else setup_ffmpeg(folder)),
            TestClient(service.app) as client,
        ):
            for role in scene["roles"]:
                url = f'/projects/{scene["project_id"]}/bindings/{role["character_id"]}'
                client.put(url, json={"voice_id": role["voice_id"]}).raise_for_status()
            results = []
            for name, script in zip(("v1", "v2", "repeat"), [*scripts, fault]):
                result = exercise(client, script, name, clips, model, asr, limits, store,
                                  output=output, preview=args.preview_only)
                results.append(result)
                print(name, result["final_state"], result["auto_retry_count"], result["cache_positions"])
    write_json(output / "summary.json", dict(note=NOTE, service_sha256=file_sha256(Path(service.__file__)),
                                          thresholds=vars(limits), runs=results))
    (output / "重试演练.html").write_text(listening_page(results, output), encoding="utf-8")


if __name__ == "__main__":
    main()
