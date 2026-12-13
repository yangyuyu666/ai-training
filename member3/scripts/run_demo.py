"""Reproduce a labeled CAM++ smoke test and create real reports, without A/B."""

from __future__ import annotations

from datetime import datetime, timezone
from importlib.metadata import version
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from voice_quality.cli import write_json
from voice_quality.embedder import CampPlusEmbedder
from voice_quality.evaluator import evaluate_segment
from voice_quality.scoring import cosine_similarity


def main() -> None:
    start = time.perf_counter()
    embedder = CampPlusEmbedder()
    names = ("speaker1_a_cn_16k.wav", "speaker1_b_cn_16k.wav", "speaker2_a_cn_16k.wav")
    vectors, audio = {}, {}
    for name in names:
        vector, info, cached = embedder.embed(ROOT / "data/raw" / name)
        vectors[name] = vector
        audio[name] = {**info.to_dict(), "cache_hit": cached}
    pairs = [
        {"label": "same_speaker_different_text", "files": [names[0], names[1]]},
        {"label": "different_speakers", "files": [names[0], names[2]]},
    ]
    for pair in pairs:
        first, second = pair["files"]
        pair["cosine_similarity"] = cosine_similarity(vectors[first], vectors[second])
    report = evaluate_segment(
        audio_path=ROOT / "data/raw" / names[1],
        character_id="speaker1",
        references={"speaker1": [ROOT / "data/raw" / names[0]],
                    "speaker2": [ROOT / "data/raw" / names[2]]},
        embedder=embedder,
        segment_id="official_demo_speaker1_b",
        voice_profile_version="official-examples-v1.0.0",
    )
    write_json(ROOT / "reports/quality_report.json", report)
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "purpose": "Labeled official-example smoke test, not threshold calibration or general accuracy evaluation.",
        "model": embedder.metadata,
        "environment": {"python": sys.version.split()[0], **{name: version(name) for name in
            ("numpy", "scipy", "soundfile", "kaldi-native-fbank", "torch")}},
        "pairs": pairs,
        "audio": audio,
        "same_speaker_score_greater_than_different_speaker_score": pairs[0]["cosine_similarity"] > pairs[1]["cosine_similarity"],
        "elapsed_seconds": time.perf_counter() - start,
        "thresholds_calibrated": False,
        "asr_run": False,
    }
    write_json(ROOT / "reports/demo_summary.json", summary)
    text = f"""# CAM++ 独立推理实测

生成时间（UTC）：{summary['generated_at']}

模型 `{embedder.metadata['model_id']}`，版本 `{embedder.metadata['model_revision']}`，运行设备 `{embedder.device}`。

| 比较 | 实际余弦相似度 |
|---|---:|
| 同一说话人、不同台词 | {pairs[0]['cosine_similarity']:.6f} |
| 不同说话人 | {pairs[1]['cosine_similarity']:.6f} |

使用官方模型卡提供的三条有说话人标签的示例音频。这里仅验证推理链路及同人/异人比较，不据此确定通过阈值或报告识别准确率。

角色报告状态为 `{report['identity']['status']}`，与其他角色的区分余量为 `{report['identity']['margin']:.6f}`。内容复核状态为 `not_run`。

完整记录见 `demo_summary.json`、`quality_report.json`，文件来源和校验和见 `../data/download_manifest.json`。
"""
    (ROOT / "reports/实测结果.md").write_text(text, encoding="utf-8")
    print(json.dumps({"pairs": pairs, "identity_status": report["identity"]["status"],
                      "margin": report["identity"]["margin"], "reports": str(ROOT / "reports")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
