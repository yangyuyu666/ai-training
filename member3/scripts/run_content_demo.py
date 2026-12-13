"""Create controlled listening examples from B's prerecorded sample. No TTS or network."""
import argparse
import base64
from html import escape
import json
from pathlib import Path
import sys

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from voice_quality.audio import read_audio
from voice_quality.cli import write_json
from voice_quality.content import check_content
from voice_quality.sensevoice import SenseVoice


def listening_report(results, target):
    """Local self-contained audition page. Only embed WAVs created by this script."""
    titles = {"original": "原始样音", "substitution": "单字替换", "truncated": "截短句尾", "repeated": "整句重复"}
    cards = []
    for n, entry in enumerate(results, 1):
        check = entry["content_check"]
        key = entry["id"]
        audio = base64.b64encode((target / (key + ".wav")).read_bytes()).decode("ascii")
        changes = []
        for diff in check["differences"]:
            old, new = escape(diff["expected"]), escape(diff["recognized"])
            if diff["type"] == "substitution":
                changes.append(f"预期「{old}」，识别为「{new}」")
            elif diff["type"] == "deletion":
                changes.append(f"转写缺少「{old}」")
            else:
                label = "疑似重复" if diff["possible_repeat"] else "转写多出"
                changes.append(f"{label}「{new}」")
        status = "ok" if check["status"] == "pass" else "warn"
        cards.append(f"""
        <section class="{status}">
          <header><h2><small>0{n}</small>{titles[key]}</h2><b>CER {check['cer']:.1%}</b></header>
          <p>{escape(entry['construction'])}</p>
          <audio controls preload="metadata" aria-label="{titles[key]}" src="data:audio/wav;base64,{audio}"></audio>
          <dl><dt>预期</dt><dd>{escape(check['expected_text'])}</dd>
              <dt>转写</dt><dd>{escape(check['transcript']) or '（空）'}</dd></dl>
          <div>{'<br>'.join(changes) or '规范化后文字一致'}</div>
        </section>""")
    template = """<!DOCTYPE html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>韵诵千言 · 台词校对试听</title>
<style>
*{box-sizing:border-box}body{background:#f6f4ee;color:#193534;margin:0 auto;padding:36px 5%;max-width:1180px;
font:16px/1.65 "Microsoft YaHei",sans-serif}h1,h2,p{margin:0}h1{font:700 clamp(30px,4vw,44px) SimSun,serif;
margin:12px 0}aside{color:#176960;font-weight:bold;letter-spacing:2px;font-size:14px}
p,footer{color:#576965;font-size:14px}main{display:grid;grid-template-columns:1fr 1fr;gap:18px;margin:25px 0}
section{background:#fff;border:1px solid #dbdfd9;padding:24px;border-radius:13px;min-width:0;overflow-wrap:anywhere}
header{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:6px}
h2{font-size:20px}small{color:#87948e;margin-right:12px;font:16px monospace}audio{width:100%;height:40px;margin-top:15px}
dl{display:grid;grid-template-columns:48px 1fr;gap:5px}dd{margin:0}dt{color:#61716d}
b{font:600 16px monospace}div{padding:10px 14px;border-radius:6px;font-size:15px}
.ok div{background:#e7f4ef}.ok b,.ok div{color:#0c624f}.warn div{background:#fff2df}.warn b,.warn div{color:#8e4314}
@media(max-width:800px){main{grid-template-columns:1fr}section{padding:18px}}
</style><body>
<aside>韵诵千言　/　SenseVoice 内容复核</aside>
<h1>台词校对试听</h1>
<p>第一段来自 B 的四角色合成样音。其余三段用于测试，分别改动预期文本或录音。点击播放，对照转写结果。</p>
<main>CARDS</main>
<footer>CER 为规范化后替换、删除和插入的字符总数除以原文字数。识别模型也可能出错，请试听确认后再决定是否重录。</footer>
<script>document.addEventListener('play', e=>document.querySelectorAll('audio').forEach(a=>{
if(a!==e.target)a.pause()}), true)</script></body></html>"""
    (ROOT / "reports/content_listening.html").write_text(template.replace("CARDS", "".join(cards)), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--member2", type=Path, default=ROOT.parent / "member2")
    demo = parser.parse_args().member2 / "demo"
    data = json.loads((demo / "baseline-results.json").read_text(encoding="utf-8-sig"))
    segment = data["segments"][0]
    expected = segment["input"]["text"]
    samples, rate = sf.read(demo / "four-voice-baseline.mp3", dtype="float32")
    clip = samples[:round(rate * segment["candidates"][0]["duration_seconds"])]
    if "骗我" not in expected:
        raise ValueError("This demo requires B's four-voice baseline script.")
    cases = [
        ("original", "原始第一段", expected, clip),
        ("substitution", "仅将预期文本的“骗”换为“瞒”，音频未改", expected.replace("骗我", "瞒我"), clip),
        ("truncated", "移除末尾约三分之一录音", expected, clip[:round(len(clip)*.68)]),
        ("repeated", "插入 250 毫秒静音后重复整句", expected,
         np.concatenate([clip, np.zeros(rate//4, dtype=np.float32), clip])),
    ]
    target = ROOT / ".cache/listening"
    target.mkdir(parents=True, exist_ok=True)
    recognizer = SenseVoice()
    results = []
    for key, modification, script, signal in cases:
        path = target / (key + ".wav")
        sf.write(path, signal, rate, subtype="PCM_16")
        waveform, info = read_audio(path)
        report = check_content(script, waveform, info, recognizer)
        if report["cer"] is None:
            raise RuntimeError(report)
        results.append({"id": key, "construction": modification,
                        "audio": path.relative_to(ROOT).as_posix(), "content_check": report})
        print(key, report["status"], report["cer"], report["counts"])
    write_json(ROOT / "reports/content_demo.json", {
        "source": "member2/demo/four-voice-baseline.mp3", "segment_id": segment["input"]["segment_id"],
        "purpose": "受控测试。人为改变预期台词或音频，不能据此断定原始合成存在错误。",
        "cases": results,
    })
    listening_report(results, target)


if __name__ == "__main__":
    main()
