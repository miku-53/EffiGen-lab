"""Build the EffiLearner generation comparison from locally measured results."""
import csv
import json
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "effilearner_generation_results"
REPORT = ROOT / "汇报"


def main():
    with (RESULTS / "results.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    paired = []
    for row in rows:
        tid = row["task_id"]
        result = json.loads((RESULTS / f"{tid}.json").read_bytes())
        assert result["task_id"] == int(tid)
        for label in ("original", "new"):
            record = result[label]
            assert (row[f"{label}_passed"] == "True") == record["passed"]
            if record["passed"]:
                assert float(row[f"{label}_seconds"]) == record["evaluation"]["seconds"]
                assert float(row[f"{label}_peak_bytes"]) == record["evaluation"]["peak_python_bytes"]
        if row["original_over_new"]:
            old = float(row["original_seconds"])
            new = float(row["new_seconds"])
            change = float(row["new_peak_bytes"]) - float(row["original_peak_bytes"])
            paired.append((tid, old, new, change))
    assert len({r["task_id"] for r in rows}) == len(rows)
    passed = [sum(r[f"{label}_passed"] == "True" for r in rows) for label in ("original", "new")]
    faster = [r for r in paired if r[2] <= .95 * r[1]]
    slower = [r for r in paired if r[1] <= .95 * r[2]]
    small = len(paired) - len(faster) - len(slower)
    less = sum(r[3] < 0 for r in paired)
    more = sum(r[3] > 0 for r in paired)
    equal = len(paired) - less - more
    both = sum(r[3] < 0 for r in faster)
    safe = sum(r[3] <= 0 for r in faster)
    ratio = median(old / new for _, old, new, _ in paired)
    coverage = len(json.loads((RESULTS / "settings.json").read_bytes())["tasks"])
    font_names = {font.name for font in font_manager.fontManager.ttflist}
    for family in ("Microsoft YaHei", "Noto Sans CJK SC", "SimHei"):
        if family in font_names:
            plt.rcParams["font.family"] = family
            break
    fig, axes = plt.subplots(1, 3, figsize=(11.5, 3.8), layout="constrained")
    fig.suptitle(f"EffiLearner 生成阶段优化 · {len(rows)} 题实测", fontsize=17, weight="bold")
    blue, green, gray = "#365C86", "#208276", "#B4BFC9"
    panels = [
        ("正确性通过", ["原改稿", "新改稿"], passed, [blue, green]),
        (f"耗时胜负 · {len(paired)} 对", ["新改稿胜", "差异小", "原改稿胜"], [len(faster), small, len(slower)], [green, gray, blue]),
        (f"新改稿的内存变化 · {len(paired)} 对", ["下降", "持平", "增加"], [less, equal, more], [green, gray, blue]),
    ]
    for ax, (title, labels, values, colors) in zip(axes, panels):
        bars = ax.bar(labels, values, color=colors, width=.58)
        ax.bar_label(bars, padding=3)
        ax.set_ylim(0, 1.19 * max(values))
        ax.set_title(title, fontsize=11)
        ax.set_ylabel("题数")
        ax.set_axisbelow(True)
        ax.grid(axis="y", alpha=.22)
        ax.spines[["top", "right", "left"]].set_visible(False)
        ax.tick_params(length=0)
    REPORT.mkdir(exist_ok=True)
    fig.savefig(REPORT / "EffiLearner_生成优化对照.png", dpi=230, facecolor="white")
    plt.close(fig)
    report = f"""# EffiLearner 生成优化的阶段结果

共测完 **{len(rows)}/{coverage} 道可运行题**。新改稿通过 {passed[1]} 道，原改稿通过 {passed[0]} 道。两份改稿均通过且有有效测量的 {len(paired)} 道题中，中位耗时比（原改稿 ÷ 新改稿）为 **{ratio:.3f}×**。典型提速幅度较小，题目之间差异明显。

![正确性、耗时胜负与内存变化](EffiLearner_生成优化对照.png)

| 指标 | 题数 |
|---|---:|
| 新改稿耗时减少至少 5% | {len(faster)} |
| 原改稿耗时减少至少 5% | {len(slower)} |
| 双方差异未达到 5% | {small} |
| 新改稿的 Python 分配峰值下降 / 持平 / 增加 | {less} / {equal} / {more} |
| 新改稿提速至少 5% 且内存峰值下降 | {both} |
| 新改稿提速至少 5% 且内存峰值未增加 | {safe} |

## 已实施的生成优化

两种方法从同一份原复现初稿出发。新方法向 DeepSeek 提供逐行热点、开发用例上关闭追踪后的实测耗时、Python 分配峰值，以及资源改善目标。模型据此生成新改稿。原改稿来自此前的 EffiLearner 复现，两份改稿在这轮用同样的正确性用例和独立评测输入重测。[运行说明](../EffiLearner_生成优化运行说明.md) · [逐题 CSV](../effilearner_generation_results/results.csv)

## 建议的下一版方案

1. **先校验再选稿。** 同时保留原改稿、新改稿和初稿。任何候选未通过正确性验证就淘汰。用开发用例选版本，独立评测用例用于报告效果。
2. **保留有明确收益的改稿。** 在选择集采用时间或内存改善至少 5%、另一项未变差的规则。对接近阈值、或微秒级波动明显的题，交换计时顺序复测后再决定。两条资源指标都未达标时，保留通过测试的原版本。
3. **用剩余题检验这条规则。** 这 100 题用于形成方案。后续先固定提示和选稿阈值，再在尚未完成的题上验证，报告正确性、耗时胜负和内存增减。原改稿和新改稿在不同时间生成，这个阶段结果同时受到生成随机性和历史模型状态影响。

现有图表展示直接比较两份改稿的实测。上述选稿方案需要独立验证。
"""
    (REPORT / "EffiLearner_生成优化100题分析.md").write_text(report, encoding="utf-8")


if __name__ == "__main__":
    main()