"""Fixed held-out short-probe experiment, no fitting or submission."""
from collections import Counter, defaultdict
from base64 import b64encode
from dataclasses import asdict
from html import escape
from io import BytesIO
from pathlib import Path
import json
import sys
from tempfile import TemporaryDirectory

import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.run_calibration import save_csv
from voice_quality.audio import SAMPLE_RATE, read_audio
from voice_quality.calibration import check_split, load_preview
from voice_quality.cli import write_json
from voice_quality.embedder import CampPlusEmbedder, file_sha256
from voice_quality.scoring import score_identity
from voice_quality.short_context import assess_probe

OUTPUT = ROOT / "reports/short_context"
DATA = ROOT / "data/raw/aishell3"
DURATIONS = (.9, 1.2, 1.6)
NAMES = {"same": "目标说话人", "wrong": "其他已知角色", "outsider": "未登记说话人",
         "natural": "自然短句（单列）"}


def checked(row):
    path = (DATA / row["path"]).resolve()
    if not path.is_relative_to(DATA.resolve()) or file_sha256(path) != row["sha256"]:
        raise ValueError("Source recording changed: " + row["path"])
    return path


def enroll(rows, model, limits):
    profiles = {r["speaker"]: model.embed(checked(r))[0] for r in rows if r["role"] == "reference"}
    history = defaultdict(list)
    probes, outsiders = [], []
    for row in rows:
        role = row["speaker"]
        if row["role"] == "probe":
            if len(history[role]) < 2:
                vector = model.embed(checked(row))[0]
                if score_identity(vector, profiles, role, limits)["status"] != "identity_pass":
                    raise ValueError("Fixed enrollment recording failed the identity check")
                history[role].append(vector)
            else:
                probes.append((row, DURATIONS[len(probes) % 3], "same"))
        elif row["role"] == "outsider":
            outsiders.append((row, DURATIONS[len(outsiders) % 3], "outsider"))
    return profiles, history, probes + outsiders


def probe_audio(row, duration):
    audio, _ = read_audio(checked(row))
    if duration is None:
        return audio
    length = round(SAMPLE_RATE * duration)
    start = (len(audio) - length) // 2
    return audio[start:start + length]


def trials(probes, model, profiles, history, limits, temp):
    results = []
    for row, duration, kind in probes:
        path = temp / "crop.wav"
        sf.write(path, probe_audio(row, duration), SAMPLE_RATE, subtype="FLOAT")
        _, info = read_audio(path)
        speaker = row["speaker"]
        if not info.can_probe_short:
            results.append(dict(path=row["path"], duration=info.duration_seconds, kind=kind,
                                speaker=speaker, target=speaker if kind != "outsider" else "",
                                single=False, contextual=False, status="unusable_probe",
                                reference_similarity=None, pooled_similarity=None, reference_margin=None,
                                pooled_margin=None))
            continue
        vector = model.short_probe(path)
        scores = score_identity(vector, profiles, next(iter(profiles)), limits)["reference_scores"]
        rival = max((k for k in profiles if k != speaker), key=scores.get)
        claims = [(kind, rival if kind == "outsider" else speaker)]
        if kind == "same":
            claims.append(("wrong", rival))
        for label, target in claims:
            detail = assess_probe(vector, target, profiles, history[target], limits)
            single = (detail["reference_similarity"] >= limits.self_min and
                      detail["reference_margin"] >= limits.margin_min)
            results.append(dict(path=row["path"], duration=info.duration_seconds, kind=label,
                                speaker=speaker, target=target, single=single,
                                contextual=detail["status"] == "consistent", status=detail["status"],
                                **{k: detail[k] for k in ("reference_similarity", "pooled_similarity",
                                                        "reference_margin", "pooled_margin")}))
    return results


def report(results, limits):
    lines = ["# C8 短句声纹辅助复核实验", "",
             "统计的是声纹证据支持某项角色声明的次数。所有短句仍由人工复核，自动通过数和自动重试数均为 0。", "",
             "| 声明类型 | 次数 | 单参考支持 | 多句支持 | 提示角色冲突 | 其他待查 |",
             "|---|---:|---:|---:|---:|---:|"]
    summary = {}
    for kind, name in NAMES.items():
        group = [r for r in results if r["kind"] == kind]
        statuses = Counter(r["status"] for r in group)
        one = sum(r["single"] for r in group)
        n, supported, conflicts = len(group), statuses["consistent"], statuses["role_conflict"]
        lines.append(f"| {name} | {n} | {one} | {supported} | {conflicts} | {n-supported-conflicts} |")
        summary[kind] = dict(count=n, single_support=one, multi_support=supported, statuses=dict(statuses))
    same, wrong, outsiders = (summary[k] for k in ("same", "wrong", "outsider"))
    delta = same["multi_support"] - same["single_support"]
    lines += ["", f"在 {same['count']} 条已知角色裁剪短句上，多句支持数相较单参考变化 {delta:+d} 条。"
              f"错误角色声明中有 {wrong['multi_support']} 条获得支持，未登记说话人中有 {outsiders['multi_support']} 条获得支持。"
              "后两类的支持均为错误支持。原单句策略对所有这些短句都不给音色分数。", "",
              "## 样本与方法", "",
              "- 使用 AISHELL-3 原有 test 划分。12 名角色各 1 条参考音和前 2 条完整探测录音建立角色声纹，后 3 条各取中心 0.9、1.2、1.6 秒。历史录音按数据集标签和原音色门槛筛选，本实验未测 ASR。",
              "- 同一裁剪音频分别声明正确角色和单参考分数最高的错误角色。错误角色一行与正确角色一行共享音频，不应相加当作独立录音量。另取 4 名未登记说话人的 20 条录音，逐条声明最接近的角色。",
              "- 自然短句只用原短句组中具备独立测试参考和历史录音、且文本未与标定或测试集重复的说话人。样本太少，单独列出。",
              f"- 沿用长句实验阈值，相似度至少 {limits.self_min:.6f}、角色差值至少 {limits.margin_min:.6f}，未根据这些短句调参。多句判断将目标参考与两条历史声纹等权聚合，保留单参考的竞争角色差值约束。",
              "- 真实上线时只有音色和内容同时通过的长句才能提供辅助证据。短句结果不更新角色声纹。总长不足 0.8 秒、有效活动不足 0.5 秒或疑似削波时不给辅助分数。",
              "- 裁剪朗读与自然短句、情绪合成存在差异。此处不能估计真实自动放行准确率，也不能证明减少了人工复核量。", "",
              "[逐条记录](trials.csv) · [实验配置与汇总](summary.json)", ""]
    return summary, "\n".join(lines)


def listening_demo(results, summary, records, limits):
    """Local-only examples and a filterable list of all claims."""
    labels = {"consistent": "支持", "uncertain": "证据不足", "role_conflict": "角色冲突",
              "unusable_probe": "音频不足"}
    examples = []
    for example in results:
        if example["kind"] != "same" or example["single"]:
            continue
        speaker = example["speaker"]
        source = next(r for r in records if r["path"] == example["path"])
        history = [r for r in records if r["split"] == "test" and r["speaker"] == speaker]
        ref = next(r for r in history if r["role"] == "reference")
        anchors = [r for r in history if r["role"] == "probe"][:2]
        players = []
        for label, record in zip(("短句", "参考音", "历史一", "历史二"), [source, ref, *anchors]):
            wav = BytesIO()
            samples = probe_audio(record, example["duration"] if record is source else None)
            sf.write(wav, samples, SAMPLE_RATE, format="WAV", subtype="PCM_16")
            players.append(f'<label>{label}<audio controls preload="none" src="data:audio/wav;base64,'
                           f'{b64encode(wav.getvalue()).decode()}"></audio></label>')
        examples.append(f'<details {"open" if not examples else ""}><summary>{escape(speaker)}　'
                        f'{example["duration"]:.1f} 秒　单参考 {example["reference_similarity"]:.3f} → '
                        f'多句 {example["pooled_similarity"]:.3f}　{labels[example["status"]]}</summary>'
                        f'<div>{"".join(players)}</div></details>')
    def metric(value):
        return "—" if value is None else f"{value:.3f}"
    lines = []
    for item in results:
        lines.append(f'<tr data-group="{item["kind"]}"><td>{NAMES[item["kind"]]}</td>'
                     f'<td>{escape(Path(item["path"]).stem)}</td><td>{escape(item["target"])}</td>'
                     f'<td>{item["duration"]:.2f}</td><td>{metric(item["reference_similarity"])}</td>'
                     f'<td>{metric(item["pooled_similarity"])}</td><td>{metric(item["pooled_margin"])}</td>'
                     f'<td>{labels[item["status"]]}</td></tr>')
    same = summary["same"]
    controls = "".join(f'<option value="{k}">{v} · {summary[k]["count"]}</option>' for k, v in NAMES.items())
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1"><title>短句声纹辅助复核</title>
    <style>
    body{{background:#f4f5ef;color:#173638;font:16px/1.65 "Microsoft YaHei",sans-serif;margin:0}}
    main{{width:min(1080px,93%);margin:34px auto}}header{{background:#103c3c;color:white;padding:26px;border-radius:18px}}
    h1,h2{{font-family:SimSun,serif;line-height:1.4}}h1{{font-size:clamp(24px,4vw,38px);margin:12px 0}}
    h2{{margin-top:28px}}p{{margin:8px 0}}summary,select{{cursor:pointer}}summary{{font-weight:bold}}
    details,section{{background:white;padding:16px;border-radius:12px;margin:12px 0}}
    details div{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin-top:18px}}
    label{{display:flex;gap:8px;align-items:center;white-space:nowrap}}audio{{width:100%;min-width:0}}
    section{{overflow:auto}}table{{width:100%;white-space:nowrap;border-collapse:collapse;font-size:14px}}
    td,th{{padding:9px;text-align:left;border-bottom:1px solid #e9eeea}}th{{color:#225f5a}}
    select{{padding:8px;background:white;color:inherit;border-radius:8px;font:inherit}}
    @media(max-width:700px){{details div{{grid-template-columns:1fr}}}}
    </style><main><header>韵诵千言　/　C8　/　AISHELL-3 受控实验
    <h1>短句像谁？加入两条历史录音再听</h1>
    <p>在 {same["count"]} 条裁剪短句中，支持正确角色的数量从 {same["single_support"]} 条变为 {same["multi_support"]} 条。所有短句仍需人工复核。</p></header>
    <h2>单参考证据不足的样本</h2>
    <p>展开对听当前短句、参考音和同角色历史录音。短句本身没有加入角色声纹。</p>
    {''.join(examples)}
    <h2>逐条检查角色声明</h2>
    <p>实验相似度门槛为 {limits.self_min:.4f}，目标与最接近的其他角色至少相差 {limits.margin_min:.4f}。原始参考音与多句结果都要检查角色差值。分数为余弦相似度。</p>
    <label>筛选样本<select id="group"><option value="">全部 · {len(results)}</option>{controls}</select></label>
    <section><table><thead><tr><th>类型</th><th>录音</th><th>声明角色</th><th>秒</th><th>单参考</th><th>多句</th><th>多句差值</th><th>辅助意见</th></tr></thead>
    <tbody>{''.join(lines)}</tbody></table></section>
    <p>错误角色和目标角色共享同一组裁剪录音。自然短句来自单一说话人，独立列出。错误角色或未登记说话人获得支持属于误判。结果只用于组内研究。</p></main>
    <script>document.querySelector('#group').onchange=e=>document.querySelectorAll('tbody tr').forEach(r=>r.hidden=!!e.target.value&&r.dataset.group!==e.target.value);
    document.addEventListener('play',e=>document.querySelectorAll('audio').forEach(a=>{{if(a!==e.target)a.pause()}}),true)</script></html>"""


def main():
    records = json.loads((ROOT / "data/aishell3_calibration.json").read_text(encoding="utf-8-sig"))["records"]
    check_split(records)
    model = CampPlusEmbedder()
    config = json.loads((ROOT / "reports/calibration/thresholds.json").read_text(encoding="utf8"))
    limits = load_preview(config, model.metadata)
    test = [r for r in records if r["split"] == "test"]
    if len({r["text_hash"] for r in test}) != len(test):
        raise ValueError("Repeated transcript in test set")
    profiles, history, probes = enroll(test, model, limits)
    seen = {r["text_hash"] for r in records if r["split"] != "short"}
    for r in records:
        if r["split"] == "short" and r["speaker"] in profiles and r["text_hash"] not in seen:
            probes.append((r, None, "natural"))
            seen.add(r["text_hash"])
    with TemporaryDirectory() as tmp:
        results = trials(probes, model, profiles, history, limits, Path(tmp))
    summary, md = report(results, limits)
    OUTPUT.mkdir(exist_ok=True, parents=True)
    save_csv(OUTPUT / "trials.csv", results)
    write_json(OUTPUT / "summary.json", dict(diagnostic_only=True, thresholds=asdict(limits),
                                           model=model.metadata, recordings=len(probes), groups=summary))
    (OUTPUT / "实验报告.md").write_text(md, encoding="utf-8")
    demo = ROOT / "reports/live/short-context/短句对照.html"
    demo.parent.mkdir(exist_ok=True, parents=True)
    demo.write_text(listening_demo(results, summary, records, limits), encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    main()
