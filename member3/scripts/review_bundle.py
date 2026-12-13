"""Review the team's 《迟到》 exports. The handoff contains no audio or local paths."""
import argparse
from base64 import b64encode
import csv
from html import escape
import json
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from voice_quality.bundle import review_bundle, summarize
from voice_quality.calibration import load_preview
from voice_quality.embedder import CampPlusEmbedder
from voice_quality.policy import plan_review
from voice_quality.report_store import AUDIO_DIR, ReportStore
from voice_quality.sensevoice import SenseVoice

WORKSPACE = ROOT.parents[1]
OUTPUT = ROOT / "reports/live/chidao"
ACTIONS = {"manual": "人工复核", "accept": "建议通过", "retry": "建议重试"}


def flatten(row, roles):
    candidate, q = row["candidate"], row["quality"]
    content, identity = q["content_check"], q["identity"]
    fields = ("job_id", "position", "attempt", "script_version", "project_id", "chapter_id",
              "segment_id", "role", "character_id", "voice_id", "voice_profile_version", "text",
              "synthesis_text", "instruction", "emotion", "intensity", "speed", "audio_file",
              "sha256", "reference_sha256", "cache_hit", "duration_seconds")
    data = {k: candidate[k] for k in fields}
    data.update(energy_active_seconds=q["audio"]["energy_active_seconds"],
                identity_status=identity["status"], self_similarity=identity["self_similarity"],
                short_context_status=q.get("short_context", {}).get("status"),
                pooled_similarity=q.get("short_context", {}).get("pooled_similarity"),
                margin=identity["margin"], content_status=content["status"],
                diagnostic_only=content.get("diagnostic_only", False), transcript=content.get("transcript"),
                cer=content["cer"], issue=row["decision"]["issue"], action=row["suggestion"]["action"],
                reason=row["suggestion"]["reason"], adjustment=row["suggestion"].get("instruction"))
    for role in roles:
        data["score_" + role["voice_id"]] = identity.get("reference_scores", {}).get(role["character_id"])
    return data


def metric(value, spec=".4f"):
    return "—" if value is None else format(value, spec)


def label(d):
    return f'V{d["script_version"]} · P{d["position"]} · A{d["attempt"]}'


def markdown(data, stats, limits):
    counts = stats["unique_suggestions"]
    lines = [
        "# 《迟到》两版配音质检回传", "",
        f'两版共 {len(data)} 条候选记录，缓存命中 {stats["cache_hits"]} 次。'
        f'按 WAV 的 SHA-256 去重后有 {stats["unique_audio"]} 段录音，'
        f'建议通过 {counts["accept"]} 段、人工复核 {counts["manual"]} 段、重试 {counts["retry"]} 段。',
        "这两项历史任务已完成。下表为 C 独立测量的建议，未采用 B 的模拟审核结果，也没有提交任何决定。", "",
        "| 版本 · 位置 · 尝试 | 角色 | 秒 | 缓存 | 目标相似度 | 与最接近其他角色的差值 | SenseVoice 转写 | CER | 建议 |",
        "|---|---|---:|---|---:|---:|---|---:|---|"]
    for d in data:
        lines.append(f'| {label(d)} | {d["role"]} | {d["duration_seconds"]:.2f} | '
                     f'{"命中" if d["cache_hit"] else "未命中"} | {metric(d["self_similarity"])} | '
                     f'{metric(d["margin"])} | {d["transcript"] or "—"} | {metric(d["cer"], ".0%")} | '
                     f'{ACTIONS[d["action"]]} |')
    lines.extend(["", "## 如何复核", "",
        "A 的第二版仅修改位置 1 的朗读指令。位置 0、2、3 的 WAV 哈希与第一版一致。"
        "第一版的 0.9 倍速重录已经存在于 B 的包中，不能算作 C 触发的重试。",
        "张三三条均不足 2 秒，音色相似度和差值留空。请对照参考音听声线，"
        "再听首版“才来”是否清晰、降速版是否自然、第二版是否重读“才”。转写出入也可能是识别误差。",
        f"CAM++ 使用 AISHELL-3 实验阈值，目标余弦相似度至少 {limits.self_min:.6f}，"
        f"与最接近的其他角色之差至少 {limits.margin_min:.6f}。分数不代表概率，不能证明情绪达标。",
        "总时长不足 2 秒或能量活动不足 1 秒时不判音色。短句的诊断转写和字符错误率（CER）只供试听定位。"
        "CER 的分母为规范化后的 synthesis_text 字数。转写一致也不能证明重音正确。", "",
        "## 接口对接", "",
        "- 以 job_id、position、attempt 定位。位置和尝试号从 0 开始。"
        "两个 job-v*.json 分别保留全部候选，candidate 为 B 清单字段，chapter_id 沿用 A 的 scene.json。",
        "- quality.identity.reference_scores 按角色 ID 列出各角色分数，quality.content_check 记录识别差异。"
        "suggestion 是建议，decision.comparison 仅比较同一任务同一位置已出现的候选。",
        "- actions.json 包含通过、人工和重试三种请求体示例。重试为构造的漏读示例，不计入统计。"
        "短句、串角嫌疑、文本改动、重试耗尽均转人工。明确连续漏读、重复或单独音色漂移时可只改 instruction，最多两轮。",
        "- 在线联调需 B 另建 require_review=true 的任务并提供可达地址和 job_id。"
        "GET /jobs/{job_id} 后仅处理 review 状态的当前候选。核对声音档案及哈希后，"
        "向 POST /jobs/{job_id}/segments/{position}/review/{attempt} 提交单条决定，"
        "重试后重新获取新候选。遇到 409 先刷新，禁止重放旧决定。", ""])
    return "\n".join(lines)


def listening(data, audio, stats, reference):
    groups = {}
    for d in data:
        groups.setdefault(d["sha256"], []).append(d)
    cards = []
    for digest, copies in sorted(groups.items(), key=lambda pair: pair[1][0]["position"] != 1):
        d = copies[0]
        source = b64encode(audio[digest]).decode("ascii")
        labels = " / ".join(map(label, copies))
        score = metric(d["self_similarity"]) if d["self_similarity"] is not None else "证据不足"
        tip = "仅供试听定位" if d["diagnostic_only"] else "按合成文本核对"
        cards.append(f"""<article><div class="tag">{labels}</div>
        <h3>{escape(d["role"])}　{escape(d["synthesis_text"])}</h3>
        <p>{escape(d["instruction"])} · {d["speed"]:g} 倍速 · {d["duration_seconds"]:.2f} 秒</p>
        <audio controls preload="none" aria-label="{labels}" src="data:audio/wav;base64,{source}"></audio>
        <p>转写　<strong>{escape(d["transcript"] or "暂无")}</strong></p>
        <p>CER　{metric(d["cer"], ".0%")}　{tip}</p>
        <p>音色相似度　{score}</p>
        <b class="{d["action"]}">{ACTIONS[d["action"]]}</b></article>""")
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1"><title>韵诵千言 · 迟到质检试听</title>
    <style>
    *{{box-sizing:border-box}} body{{margin:0;color:#163033;background:#f3f3ec;font:16px/1.6 'Microsoft YaHei',sans-serif}}
    main{{width:min(1160px,93%);margin:40px auto}} h1,h2,h3{{font-family:SimSun,serif;line-height:1.3}}
    h1{{font-size:clamp(30px,5vw,50px);margin:12px 0}} h2{{margin:32px 0 8px}} h3{{font-size:21px}}
    .grid{{display:grid;grid-template-columns:repeat(3, minmax(0,1fr));gap:16px;margin:16px 0}}
    article{{background:white;padding:22px;border-radius:16px;border:1px solid #dfe1da}}
    .tag,footer{{color:#496462;font-size:14px}} p{{margin:8px 0;font-size:15px}}audio{{width:100%;margin:8px 0}}
    b{{display:inline-block;padding:3px 12px;border-radius:18px;background:#def2e9;color:#115849;margin-top:10px}}
    .manual,.retry{{background:#fff0d8;color:#914316}}@media(max-width:910px){{.grid{{grid-template-columns:1fr}}}}
    </style><main><div class="tag">韵诵千言　 /　C 模块　 /　内部试听</div>
    <h1>《迟到》两版配音对听</h1>
    <p>共 {stats["records"]} 条候选，按音频哈希合并后为 {len(groups)} 段。点击播放会暂停上一段。P 表示片段位置，A 表示尝试号，均从 0 开始。</p>
    <h2>张三说的“才来”清楚吗？</h2>
    <details><summary>展开试听张三的参考音，核对声线</summary>
    <audio controls preload="none" aria-label="张三的参考音" src="data:audio/wav;base64,{b64encode(reference).decode('ascii')}"></audio></details>
    <p>先听首版有没有多余的音节，再比较降速后的自然度和新版“才”字的重音。三段都太短，转写差异需要人耳确认。</p>
    <section class="grid">{''.join(cards[:3])}</section>
    <h2>旁白与李四</h2><p>两版复用了相同录音。每张卡片列出两个版本的定位信息。</p>
    <section class="grid">{''.join(cards[3:])}</section>
    <footer>音色按 CAM++ 实验阈值预判。CER 为转写与规范化合成文本之间的字符错误率。这里只展示建议，未向 B 回写。录音仅供组内联调。</footer></main>
    <script>document.addEventListener('play',e=>document.querySelectorAll('audio').forEach(a=>{{if(a!==e.target)a.pause()}}),true)</script></html>"""


def export(scene, scans, audio, limits, output, handoff, reference):
    rows = [r for s in scans for r in s["results"]]
    data = [flatten(r, scene["roles"]) for r in rows]
    stats = summarize(rows)
    output.mkdir(parents=True, exist_ok=True)
    files = []
    def save(name, obj):
        path = output / name
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        files.append(path)
    save("summary.json", dict(**stats, scene=scene, offline_snapshot=True, submitted=0,
                              thresholds=vars(limits), thresholds_source="experimental_only"))
    for scan in scans:
        save(f'job-v{scan["script_version"]}.json', scan)
    example = {"identity": {"status": "identity_pass"},
               "content_check": {"status": "needs_review", "differences": [{"type": "deletion", "expected": "推开"}]}}
    save("actions.json", {"offline_examples_only": True,
                          "measured": [next(r["suggestion"] for r in rows if r["suggestion"]["action"] == act)
                                       for act in ("accept", "manual") if any(d["action"] == act for d in data)],
                          "synthetic_omission": plan_review(example, direction="叙述中带出怒气与动作感")["payload"]})
    with (output / "results.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(data[0]))
        writer.writeheader()
        for d in data:
            writer.writerow({k: "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
                             else v for k, v in d.items()})
    (output / "README.md").write_text(markdown(data, stats, limits), encoding="utf-8")
    (output / "试听对比.html").write_text(listening(data, audio, stats, reference), encoding="utf-8")
    with ZipFile(handoff, "w", ZIP_DEFLATED) as z:
        for path in [*files, output / "results.csv", output / "README.md"]:
            z.write(path, path.name)
    return stats


def check_scene(scans):
    # The listening layout and notes describe this fixed exercise only.
    if len(scans) != 2 or [s["script_version"] for s in scans] != [1, 2]:
        raise ValueError("Expected the two versions of 迟到")
    first, second = [[r["candidate"] for r in scan["results"]] for scan in scans]
    if ([r["role"] for r in first] != ["旁白", "张三", "张三", "旁白", "李四"]
            or [r["position"] for r in first] != [0, 1, 1, 2, 3]
            or [r["cache_hit"] for r in second] != [True, False, True, True]
            or first[2]["speed"] != .9
            or any(r["duration_seconds"] >= 2 for r in (first[1], first[2], second[1]))
            or len({r["sha256"] for r in first + second}) != 6):
        raise ValueError("Unexpected 迟到 candidates, adapt the listening notes before exporting")
    for i, (old, new) in enumerate(zip([first[0], first[1], *first[3:]], second)):
        if (any(old[k] != new[k] for k in ("segment_id", "character_id", "text", "emotion", "intensity"))
                or (i == 1) != (old["instruction"] != new["instruction"])
                or (i == 1) != (old["sha256"] != new["sha256"])):
            raise ValueError("Expected only the delivery instruction at position 1 to change")
    return first[1]["character_id"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--a", type=Path, default=WORKSPACE / "A模块联调包_发BCD.zip")
    parser.add_argument("--b", type=Path, default=WORKSPACE / "B模块质检联调包_发C_2619228.zip")
    args = parser.parse_args()
    model = CampPlusEmbedder()
    config = json.loads((ROOT / "reports/calibration/thresholds.json").read_text(encoding="utf-8"))
    limits = load_preview(config, model.metadata)
    scene, scans, audio, refs = review_bundle(args.a, args.b, model, SenseVoice(), limits)
    target = check_scene(scans)
    archive = ReportStore(ROOT / ".quality/chidao.sqlite3")
    for scan in scans:
        archive.ingest(scan)
    AUDIO_DIR.mkdir(exist_ok=True, parents=True)
    for digest, data in audio.items():
        (AUDIO_DIR / (digest + ".wav")).write_bytes(data)
    print(export(scene, scans, audio, limits, OUTPUT, WORKSPACE / "C模块_迟到两版质检回传_发AB.zip", refs[target]))


if __name__ == "__main__":
    main()
