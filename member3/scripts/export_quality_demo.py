"""Export member D's JSON examples and a portable listening report from the read API."""
from base64 import b64encode
from html import escape
import json
from pathlib import Path
import sys

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from voice_quality.report_api import PREFIX, create_app
from voice_quality.cli import write_json

OUT = ROOT / "reports/api_examples"


def export():
    audit = json.loads((ROOT / "reports/auto_review.json").read_text(encoding="utf-8"))
    job = audit["job_id"]
    route = f"{PREFIX}/{job}"
    with TestClient(create_app(ROOT / ".quality/demo.sqlite3")) as api:
        def get(path):
            return api.get(path).raise_for_status().json()

        info = get(route)
        if info["mode"] != "replay":
            raise ValueError("Only replay data may be exported by this script")
        write_json(OUT / "openapi.json", get("/openapi.json"))
        write_json(OUT / "job.json", info)
        segments = get(route + "/segments")
        write_json(OUT / "segments.json", segments)
        write_json(OUT / "manual.json", get(route + "/segments?state=manual"))
        write_json(OUT / "compare.json", get(route + "/segments/0/compare"))
        sections = []
        labels = {"accept": "通过", "manual": "转人工", "retry": "重试"}
        for item in segments["items"]:
            pos = item["position"]
            record = get(route + f"/segments/{pos}")
            write_json(OUT / f"segment_{pos}.json", record)
            cards = []
            reviews = {r["attempt"]: r["payload"] for r in record["reviews"] if r["status"] == "submitted"}
            for row in record["attempts"]:
                n = row["attempt"]
                audio = api.get(row["audio_url"]).raise_for_status().content
                audio_src = "data:audio/wav;base64," + b64encode(audio).decode()
                check = row["quality"]["content_check"]
                voice = row["quality"]["identity"]
                review = reviews[n]
                step = "首版" if n == 0 else f"第 {n} 次重试"
                extra = ("<p>下一版指令 · " + escape(review["instruction"]) + "</p>"
                         if "instruction" in review else "")
                cards.append(f"""
                  <article><header><strong>{step}</strong>
                    <b class="{review['action']}">{labels[review['action']]}</b></header>
                    <audio controls preload="metadata" src="{audio_src}" aria-label="片段 {pos} {step}"></audio>
                    <dl><dt>字符错误率</dt><dd>{check['cer']:.2%}</dd>
                        <dt>音色相似度</dt><dd>{voice['self_similarity']:.3f}</dd>
                        <dt>角色区分余量</dt><dd>{voice['margin']:+.3f}</dd></dl>
                    <small>语音转写</small><p>{escape(check['transcript'])}</p>
                    <div>{escape(review['reason'])}{extra}</div>
                  </article>""")
            state = "已通过" if item["state"] == "accepted" else "待人工复核"
            scenario = escape(audit["experiment"]["scenarios"][pos])
            sections.append(f"""
            <details data-state="{item['state']}" {'open' if not pos else ''}>
              <summary><span>0{pos+1}</span>　{scenario} <em>{state} · {len(cards)} 版</em></summary>
              <p>{escape(item['character_id'])}　原文　{escape(item['text'])}</p>
              <main>{''.join(cards)}</main></details>""")
    summary = "　 /　 ".join(f"{info[key]} {name}" for key, name in [
        ("segment_count", "个片段"), ("attempt_count", "个候选"), ("retry_count", "次重试"),
        ("accepted_count", "段通过"), ("manual_count", "段待人工复核")])
    html = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>韵诵千言 · 质检记录</title>
<style>
*{box-sizing:border-box}body{max-width:1180px;margin:auto;background:#f5f4ef;color:#1c3733;
font:16px/1.65 'Microsoft YaHei',sans-serif;padding:42px 5%}
h1{font:700 clamp(28px,4vw,42px) SimSun,serif;margin:12px 0}
aside,span,small{color:#197061;font-weight:bold}aside{letter-spacing:2px}
p{margin:.4em 0;overflow-wrap:anywhere}footer,nav,small,em,details>p{font-size:14px}
footer,em,details>p{color:#536760;font-style:normal}em{float:right}
nav{display:flex;gap:8px;flex-wrap:wrap;margin:24px 0 16px}
button{font:inherit;border:1px solid #cdd9d4;background:white;color:inherit;border-radius:18px;padding:6px 16px}
button[aria-pressed=true]{background:#12594d;color:white}button,summary{cursor:pointer}
details{background:#fff;border:1px solid #d6dfda;border-radius:12px;margin:12px 0;padding:18px 22px}
summary{font-weight:600}details>p{padding:10px 0}
main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(260px,100%),1fr));gap:16px}
article{padding:18px;background:#fafbf9;border:1px solid #e1e7e3;border-radius:10px}
header{display:flex;align-items:center;justify-content:space-between}
b{font-size:14px;border-radius:6px;padding:3px 10px}.accept{background:#d9eee3;color:#17634e}
.retry{background:#e5ecfc;color:#30578a}.manual{background:#fff0d9;color:#994f12}
audio{width:100%;height:42px;margin:16px 0 0}dl{display:grid;grid-template-columns:1fr auto;font-size:14px;gap:6px}
dd{font-variant-numeric:tabular-nums;font-weight:600}
div{font-size:14px;color:#536760;border-top:1px solid #dce4df;padding-top:12px;margin-top:12px}
footer{margin-top:20px}@media(max-width:620px){em{float:none;display:block;margin:4px 0 0 22px}}
</style><body><aside>韵诵千言　/　隔离演练</aside>
<h1>配音质检与重试记录</h1><p>SUMMARY</p>
<nav><button data-filter="all" aria-pressed="true">全部片段</button>
<button data-filter="manual" aria-pressed="false">待人工复核</button>
<button data-filter="accepted" aria-pressed="false">已通过</button></nav>
SECTIONS
<footer>使用 B 的预录样音构造四种情形。CAM++ 与 SenseVoice 实际参与检测，重试音频为预设录音。
角色区分余量为目标分数减去最高其他角色分数，负值表示更接近其他角色。实际重录效果需另行验证。</footer>
<script>
document.addEventListener('play', e=>document.querySelectorAll('audio').forEach(a=>{if(a!==e.target)a.pause()}),true);
document.querySelectorAll('button').forEach(b=>b.onclick=()=>{
  document.querySelectorAll('button').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));
  document.querySelectorAll('audio').forEach(a=>a.pause());
  document.querySelectorAll('details').forEach(d=>{
    d.hidden=b.dataset.filter!=='all' && d.dataset.state!==b.dataset.filter;
    d.open=!d.hidden;
  });
});
</script></body></html>"""
    target = ROOT / "reports/quality_review.html"
    target.write_text(html.replace("SUMMARY", summary).replace("SECTIONS", "".join(sections)), encoding="utf-8")
    print("Wrote", target.name, "and API examples")


if __name__ == "__main__":
    export()
