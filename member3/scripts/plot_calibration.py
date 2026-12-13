"""Create presentation-sized figures from exported measurements without running CAM++."""
import argparse
import csv
import json
from pathlib import Path

import matplotlib as mpl
mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.ticker import PercentFormatter
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DARK, GREEN, BLUE, ORANGE = "#183635", "#08796D", "#435D95", "#B65B2A"
MUTED, GRID, PAPER = "#4E6463", "#DDE6E3", "#FCFCF9"


def figure(title, subtitle, n):
    fig = plt.figure(figsize=(12.8, 7.2), facecolor=PAPER)
    fig.text(.064, .925, "韵诵千言    /    CAM++ 音色标定", fontsize=13, color=GREEN, weight="bold")
    fig.text(.937, .925, f"实验图表   {n:02d}", ha="right", fontsize=12, color=MUTED)
    fig.text(.064, .826, title, fontsize=25, color=DARK, weight="bold")
    fig.text(.064, .762, subtitle, fontsize=13, color=MUTED)
    return fig


def axes(fig, rect):
    ax = fig.add_axes(rect, facecolor=PAPER)
    ax.spines[["top", "left", "right"]].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.grid(axis="y", color=GRID, lw=.85)
    ax.set_axisbelow(True)
    ax.tick_params(length=0, pad=8, labelsize=11, colors=MUTED)
    return ax


def save(fig, out, name, footer):
    fig.text(.064, .054, footer, fontsize=11, color=MUTED)
    fig.savefig(out / (name + ".png"), dpi=150)
    preview = ROOT / ".cache/calibration"
    preview.mkdir(parents=True, exist_ok=True)
    fig.savefig(preview / (name + ".png"), dpi=70)
    plt.close(fig)


def distribution(out, metrics, pairs):
    cut = metrics["thresholds"]["self_min"]
    test = [r for r in pairs if r["split"] == "test"]
    a, b = [[float(r["score"]) for r in test if (r["kind"] == "same") == same] for same in (False, True)]
    fig = figure("同人和异人配对的相似度分布",
                 f"独立测试集   ·   异人最高 {max(a):.3f}     同人最低 {min(b):.3f}     标定组确定的相似度阈值 {cut:.3f}", 1)
    ax = axes(fig, [.10, .225, .835, .46])
    bins = np.arange(-1, 1.001, .04)
    for sample, label, color in ((a, "异人", BLUE), (b, "同人", GREEN)):
        ax.hist(sample, bins=bins, weights=np.ones(len(sample))/len(sample), rwidth=.92,
                color=color, label=f"{label}  ·  {len(sample)} 对", alpha=.92)
    ax.set_xlim(min(-.24, min(a + b)-.05), 1)
    ax.set_ylim(0, ax.get_ylim()[1]*1.18)
    ax.set_xlabel("CAM++ 余弦相似度", labelpad=10)
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.axvline(cut, ls="--", lw=2, color=ORANGE)
    ax.text(cut-.016, .91, f"阈值 {cut:.3f}", color=ORANGE, ha="right", transform=ax.get_xaxis_transform())
    ax.legend(frameon=False, loc="upper left", fontsize=12)
    save(fig, out, "similarity_distribution", "每组柱高按本组配对总数归一化。多组配对共享同一条录音，不能视作相互独立的样本。")


def roc(out, metrics, points):
    groups = metrics["sets"]
    fig = figure("ROC 曲线与固定阈值下的通过率",
                 "每条待测录音只保留得分最高的错误角色作为困难负例。曲线仅使用目标相似度，不叠加角色区分余量。", 2)
    full = axes(fig, [.11, .225, .345, .455])
    zoom = axes(fig, [.60, .225, .328, .455])
    for ax in (full, zoom):
        ax.set_xlabel("异人误接收率", labelpad=9)
        ax.set_ylabel("同人通过率", labelpad=7)
        ax.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
        ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
        ax.plot([0, 1], [0, 1], ls=":", color="#95A8A4")
        for name, label, color in [("test", "原录音", GREEN), ("noise_0dB", "0 dB 加噪", ORANGE)]:
            vals = [r for r in points if r["split"] == name and r["subset"] == "hard"]
            xs, ys = ([float(r[k]) for r in vals] for k in ("fpr", "tpr"))
            ax.plot(xs, ys, color=color, lw=2.8, label=f"{label}    AUC {groups[name]['hard_roc_auc']:.4f}")
            fixed = groups[name]["hard_similarity_only"]
            ax.scatter(fixed["far"], 1-fixed["frr"], s=84, color=color, edgecolor=PAPER, zorder=5)
    full.set(xlim=(-.03, 1.02), ylim=(-.02, 1.04))
    full.legend(loc="lower right", frameon=False, fontsize=10)
    zoom.set(xlim=(-.003, .082), ylim=(.89, 1.006))
    zoom.set_xticks(np.arange(0,.081,.02))
    zoom.set_yticks(np.arange(.90,1.001,.02))
    zoom.text(.96, .10, "左上角局部放大", color=MUTED, ha="right", transform=zoom.transAxes)
    save(fig, out, "roc", "圆点表示固定相似度阈值下的结果。AUC 衡量分数排序，不能替代实际阈值下的误拒率。")


def noise(out, metrics):
    keys = ["test", "noise_20dB", "noise_10dB", "noise_5dB", "noise_0dB"]
    groups = [metrics["sets"][k]["combined"] for k in keys]
    fig = figure("噪声对同人误拒率的影响",
                 "参考录音与两项阈值保持不变。只在测试录音中加入白噪声，信噪比越低，噪声越强。", 3)
    ax = axes(fig, [.10, .215, .835, .465])
    x = np.arange(len(keys))
    y = [g["frr"] for g in groups]
    ax.bar(x, y, width=.54, color=[GREEN]*4+[ORANGE], zorder=3)
    ax.set_ylim(0, max(.30, max(y) + .12))
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.set_xticks(x, ["原录音", "20 dB", "10 dB", "5 dB", "0 dB"])
    for i, (value, g) in enumerate(zip(y, groups)):
        ax.text(i, value+.016, f"{value:.1%}  ({g['false_rejects']}/{g['same']})", ha="center",
                fontsize=12, color=DARK, weight="bold")
    save(fig, out, "noise_stress", "同人误拒率表示被拦下的正确配音占全部同人配对的比例。加噪数据复用同一测试集，仅用于压力测试。")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, default=ROOT / "reports/calibration")
    out = p.parse_args().output
    available = {f.name for f in font_manager.fontManager.ttflist}
    face = next((name for name in ("Microsoft YaHei", "Noto Sans CJK SC", "SimHei", "PingFang SC")
                 if name in available), None)
    if not face:
        raise RuntimeError("Install a Chinese font such as Noto Sans CJK SC")
    mpl.rcParams.update({"font.family": face, "font.size": 12, "axes.unicode_minus": False,
                         "axes.labelcolor": DARK, "text.color": DARK})
    metrics = json.loads((out / "metrics.json").read_bytes())
    with (out / "trials.csv").open(encoding="utf-8-sig") as f:
        distribution(out, metrics, list(csv.DictReader(f)))
    if "noise_0dB" in metrics["sets"]:
        with (out / "roc.csv").open(encoding="utf-8-sig") as f:
            roc(out, metrics, list(csv.DictReader(f)))
        noise(out, metrics)


if __name__ == "__main__":
    main()
