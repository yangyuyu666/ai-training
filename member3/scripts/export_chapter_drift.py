"""Export a self-contained local listening exercise, keeping embeddings out of the page."""
from base64 import b64encode
from hashlib import sha256
from html import escape
from io import BytesIO
from pathlib import Path
import json
import sys

import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from voice_quality.audio import read_audio
from voice_quality.report_store import AUDIO_DIR, ReportStore

REPORTS = ROOT / "reports/chapter_drift"
PAGE = ROOT / "reports/live/chapter-drift/跨章声纹对听.html"
LABELS = {"baseline": "建立基准", "role_conflict": "疑似串角", "watch": "观察偏移",
          "persistent_drift": "持续漂移", "recovered": "恢复稳定", "stable": "稳定",
          "isolated_anomaly": "单句异常", "review": "需复核", "insufficient": "证据不足"}
LINES = {"eligible": "基准样本", "role_conflict": "更像其他角色", "shift": "偏离基准",
         "consistent": "与基准一致", "flagged": "需复核"}
TEXT = [
    "两句独立录音都通过音色检查。固定这一章的声纹作为比较基准。",
    "第二句故意换成另一位已登记的说话人。请对照两句，检查声线是否突然变化。",
    "两句均换成同一位未登记说话人。首次出现整章偏移，先提示观察。",
    "继续使用上章的未登记说话人，换成两句新录音。连续两章出现偏移，建议复核。",
    "恢复原来的说话人。第 3、4 章的异常录音没有加入基准。",
    "主动更换声音绑定。以新参考音重新建档，跨绑定的分数不直接比较。",
]
COLOR = {"role_conflict": "#aa530f", "watch": "#aa530f", "persistent_drift": "#b43d37"}


def label(c):
    return "换声重建" if c["reset_reason"] == "voice_changed" else LABELS[c["status"]]


def preview(store, c, line):
    details = store.history(c["job_id"], line["position"])
    item = next(r for r in details["attempts"] if r["attempt"] == line["attempt"])
    path = AUDIO_DIR / (item["audio_sha256"] + ".wav")
    if sha256(path.read_bytes()).hexdigest() != item["audio_sha256"]:
        raise ValueError("Candidate audio was changed")
    samples, sr = read_audio(path)
    audio = BytesIO()
    sf.write(audio, samples, sr.sample_rate, subtype="PCM_16", format="WAV")
    src = b64encode(audio.getvalue()).decode("ascii")
    number = line["position"] + 1
    return f"""<div><b>第 {number} 句　{LINES[line['status']]}</b>
    <p>与参考音相似度　{line['reference_similarity']:.3f}</p>
    <audio controls preload="none" aria-label="第 {c['ordinal']} 章第 {number} 句"
    src="data:audio/wav;base64,{src}"></audio></div>"""


def chart(chapters):
    svg = ['<svg viewBox="0 0 930 255" role="img" aria-label="每章目标角色的参考音相似度中位数">']
    def y(score):
        return 205 - score * 180
    for tick in (0, .25, .5, .75, 1):
        svg.append(f'<path d="M55 {y(tick)}H905" stroke="#dde5e0"/>'
                   f'<text x="26" y="{y(tick)+5}">{tick:g}</text>')
    previous = None
    for i, c in enumerate(chapters):
        x, value = 122 + i * 141, c["median_reference"]
        color = COLOR.get(c["status"], "#127361")
        if previous and not c["reset_reason"]:
            svg.append(f'<path d="M{previous} L{x} {y(value)}" stroke="#829a94" stroke-width="3"/>')
        if c["reset_reason"]:
            svg.append(f'<path d="M{x-70} 18V210" stroke="#8d9998" stroke-dasharray="4 5"/>')
        previous = f"{x} {y(value)}"
        svg.append(f'<circle cx="{x}" cy="{y(value)}" r="7" fill="{color}"/>'
                   f'<text x="{x}" y="{y(value)-15}" fill="{color}" font-weight="bold">{value:.3f}</text>'
                   f'<text x="{x}" y="234" fill="{color}">{i+1} · {label(c)}</text>')
    return "".join(svg) + "</svg>"


def main():
    result = json.loads((REPORTS / "timeline.json").read_text(encoding="utf-8"))
    store = ReportStore(ROOT / ".quality/drift-demo.sqlite3")
    chapters = result["chapters"]
    controls = result["controls"]
    stable = sum(c["status"] == "stable" for c in controls.values())
    cards = []
    lines = ["# C9 跨章音色漂移演练", "", result["note"], "",
             "| 章节 | 章内相似度中位数 | 判断 | 待复核位置（从 0 开始） |",
             "|---:|---:|---|---|"]
    for c, explanation in zip(chapters, TEXT, strict=True):
        n = c["ordinal"]
        scores = c["median_reference"]
        positions = "、".join(map(str, c["review_positions"])) or "无"
        lines.append(f"| {n} | {scores:.4f} | {label(c)} | {positions} |")
        audio = "".join(preview(store, c, item) for item in c["lines"])
        cards.append(f"""<details {'open' if n == 2 else ''}><summary>第 {n} 章　<span style="color:{COLOR.get(c['status'], '#127361')}">{label(c)}</span></summary>
        <p>{escape(explanation)}</p><section>{audio}</section></details>""")
    lines += ["", "中位数只统计可用、去重且没有更像其他角色的片段。第 2 章的异常句单独提示。换声后不再连接前一章的趋势。", "",
              f"同人对照共有 {len(controls)} 名测试说话人，其中 {stable} 组的第二章判为稳定。"
              "每人用一条录音作为参考，前两条建立基准，余下三条作为下一章。对照和演练取自同一测试集，不能合并为独立统计。", "",
              "这是有限样本的流程检查。明显更换说话人与同一声线逐渐变化不同，仍需真实多章情绪合成样本验证灵敏度和误报率。",
              "", "[完整记录](timeline.json) · [本地试听页](../live/chapter-drift/跨章声纹对听.html)", ""]
    (REPORTS / "实验报告.md").write_text("\n".join(lines), encoding="utf-8")
    html = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1"><title>韵诵千言 · 跨章声纹对听</title>
    <style>
    *{{box-sizing:border-box}} body{{margin:0;background:#f4f4ed;color:#173c39;font:16px/1.65 'Microsoft YaHei',sans-serif}}
    main{{margin:36px auto;width:min(990px,93%)}}header{{padding:24px 32px;background:#133e3a;color:white;border-radius:18px}}
    h1,h2{{font-family:SimSun,serif;line-height:1.4}}h1{{font-size:clamp(28px,4vw,42px);margin:12px 0}}h2{{margin:26px 0 10px}}
    figure,details{{background:white;margin:12px 0;border-radius:16px;padding:18px 24px}}figure{{overflow:auto}}
    svg{{width:100%;min-width:680px;text-anchor:middle;font:15px 'Microsoft YaHei',sans-serif}}
    p{{margin:8px 0}}figcaption,footer{{font-size:14px;color:#516861}}summary{{cursor:pointer;font-weight:bold;font-size:18px}}
    section{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}}
    section div{{padding:18px;background:#f2f6f3;border-radius:14px}}audio{{width:100%}}
    footer{{padding:15px 0}}@media(max-width:720px){{section{{grid-template-columns:1fr}}figure,details,header{{padding:16px}}}}
    </style><main><header>韵诵千言　/　C9　/　组内试听
    <h1>跨了几章，还是同一个声音吗？</h1>
    <p>六章受控演练使用 AISHELL-3 的真实录音，角色和章节由脚本安排。第 2 章有一次串角，第 3、4 章连续换入未登记说话人。</p></header>
    <h2>每章与参考音的相似度</h2>
    <figure>{chart(chapters)}<figcaption>显示章内有效片段的余弦相似度中位数。串角单独标记，不计入中位数。虚线右侧更换了参考音。</figcaption></figure>
    <h2>逐章对听</h2><p>点击章节标题展开。可先听第 1 章，再对比第 2 章两句。开始播放时会自动暂停上一段。</p>
    {''.join(cards)}
    <footer>同人对照中 {stable} / {len(controls)} 组判为稳定。实验使用明显换人模拟漂移，没有测量真实合成音色的细微变化。所有提示仅供复核。</footer></main>
    <script>document.addEventListener('play',e=>document.querySelectorAll('audio').forEach(a=>{{if(a!==e.target)a.pause()}}),true)</script></html>"""
    PAGE.parent.mkdir(parents=True, exist_ok=True)
    PAGE.write_text(html, encoding="utf-8")


if __name__ == "__main__":
    main()
