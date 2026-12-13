"""Export a portable threshold explorer with measurements, not recordings."""
from base64 import b64encode
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "reports/calibration"


def main():
    groups = {}
    with (OUT / "trials.csv").open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            groups.setdefault(row["split"], []).append([float(row["score"]), float(row["margin"]),
                                                         row["kind"] == "same", row["hard_negative"] == "True"])
    metrics = json.loads((OUT / "metrics.json").read_bytes())
    html = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>韵诵千言 · 音色阈值实验</title>
<style>
*{box-sizing:border-box}body{max-width:1120px;margin:auto;padding:34px 5%;font:16px/1.65 'Microsoft YaHei',sans-serif;
background:#f5f4ef;color:#183635}h1{font:700 clamp(26px,4vw,40px) SimSun,serif;margin:12px 0}aside{color:#08796d;font-weight:bold}
p,footer{font-size:14px;color:#516662}section,details{margin:18px 0;padding:24px;background:white;border:1px solid #dce5e2;
border-radius:14px}button,select{font:inherit;padding:6px 12px;color:inherit;border-radius:8px;border:1px solid #cbd8d4;background:white}
nav,main{display:flex;gap:16px;flex-wrap:wrap;align-items:center}button{margin-left:auto;background:#126758;color:white}
button,summary,input,select{cursor:pointer}main{margin:22px 0}main label,article{flex:1;min-width:220px}
input{accent-color:#08796d}input[type=range]{display:block;width:100%;margin:12px 0}output{float:right;font-weight:bold}
article{background:#eef6f1;padding:15px 20px;border-radius:9px}article+article{background:#faf0e6}
strong{font-size:32px;display:block}small{font-size:14px}#explain{border-top:1px solid #dce5e2;padding-top:16px}
img{width:100%;height:auto}summary{color:#126758;font-weight:bold}footer{padding-bottom:24px}
</style><body><aside>韵诵千言　/　CAM++ 离线实验</aside><h1>调高阈值，哪些配音会被拦下？</h1>
<p>这里用已测得的分数重新计算判定。修改滑块不会更改线上配置。两项分数均须达标，且目标角色必须优于其他角色。</p>
<section><nav><select id="dataset" aria-label="数据组">
<option value="test">独立测试 · 原录音</option><option value="noise_20dB">加噪 · 20 dB</option>
<option value="noise_10dB">加噪 · 10 dB</option><option value="noise_5dB">加噪 · 5 dB</option>
<option value="noise_0dB">加噪 · 0 dB</option><option value="b_replay">B 的四角色样音</option>
<option value="calibration">标定组</option></select>
<label><input id="hard" type="checkbox"> 仅保留最难区分的异人配对</label>
<button id="reset">恢复标定值</button></nav>
<main><label>目标相似度下限<output id="sval"></output><input id="score" type="range" min="0" max="1" step="any"></label>
<label>角色区分余量下限<output id="mval"></output><input id="margin" type="range" min="0" max="1" step="any"></label></main>
<main aria-live="polite"><article>同人误拒率<strong id="fr"></strong><small id="frct"></small></article>
<article>异人误接收率<strong id="fa"></strong><small id="fact"></small></article></main>
<div id="explain"></div></section>
<p>试一试：切换到 0 dB，再缓慢降低目标相似度下限。观察相同说话人的通过情况，同时关注误放行风险。每条待测录音与多个参考角色比较，配对数量不等于独立录音数。</p>
<details><summary>查看固定阈值的实验图表</summary>FIGURES</details>
<footer>原始录音来自 AISHELL-3。加噪组沿用同一批测试录音。B 的样音来自同一句台词的四种配音。正式阈值还需在多章节、多情绪的项目录音上复核。</footer>
<script>
const data=DATA, limits=LIMITS;
const el=id=>document.getElementById(id);
function evaluate(rows,s,m,hard){
 let same=0,other=0,fr=0,fa=0;
 for(const [score,margin,match,difficult] of rows){
   if(hard&&!match&&!difficult)continue;
   const pass=score>=s&&margin>=m&&margin>0;
   if(match){same++;if(!pass)fr++}else{other++;if(pass)fa++}
 }
 return {same,other,fr,fa};
}
function draw(){
 const s=Number(el("score").value),m=Number(el("margin").value);
 const rows=data[el("dataset").value],hard=el("hard").checked;
 const r=evaluate(rows,s,m,hard),base=evaluate(rows,limits.self_min,limits.margin_min,hard);
 el("sval").textContent=s.toFixed(4);el("mval").textContent=m.toFixed(4);
 el("fr").textContent=(100*r.fr/r.same).toFixed(2)+"%";
 el("fa").textContent=(100*r.fa/r.other).toFixed(2)+"%";
 el("frct").textContent=r.same+" 组同人配对中，"+r.fr+" 组未通过";
 el("fact").textContent=r.other+" 组异人配对中，"+r.fa+" 组通过";
 const diff=x=>x===0?"不变":(x>0?"增加":"减少")+Math.abs(x)+" 组";
 el("explain").textContent="与本组标定值相比，误拒"+diff(r.fr-base.fr)+"，误接收"+diff(r.fa-base.fa)+"。";
}
function reset(){el("score").value=limits.self_min;el("margin").value=limits.margin_min;draw()}
document.addEventListener("input",draw);el("reset").onclick=reset;reset();
</script></body></html>"""
    figures = "".join('<img alt="' + name + '" src="data:image/png;base64,' +
                      b64encode((OUT / (name + ".png")).read_bytes()).decode() + '">'
                      for name in ["similarity_distribution", "roc", "noise_stress"])
    html = html.replace("FIGURES", figures).replace("DATA", json.dumps(groups, separators=(",", ":")))
    (OUT / "threshold_demo.html").write_text(html.replace("LIMITS", json.dumps(metrics["thresholds"])), encoding="utf8")


if __name__ == "__main__":
    main()
