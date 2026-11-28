"""Export per-task measurements and a paired feedback comparison."""

import csv
import math
from pathlib import Path
from statistics import median


SCALES = {"small": "小输入", "large": "大输入"}
FIELDS = (
    "task_id", "feedback_scale", "evaluation_scale", "feedback_size",
    "evaluation_size", "feedback_case", "feedback_seconds", "feedback_status",
    "baseline_status", "baseline_seconds", "rd1_status", "rd1_validation_seconds",
    "final_source", "final_status", "final_seconds", "reference_seconds", "detail",
)


def _seconds(row, phase):
    if row[f"{phase}_status"] != "ok":
        return None
    try:
        seconds = float(row[f"{phase}_seconds"])
    except (TypeError, ValueError):
        return None
    return seconds if seconds > 0 and math.isfinite(seconds) else None


def _faster(before, after, threshold):
    return after < before and (before - after) / before >= threshold


def _speedup(values):
    return f"{median(values):.3f}×" if values else "—"


def _summary(rows, settings):
    threshold = float(settings.get("threshold", 0.05))
    if not 0 <= threshold < 1:
        raise ValueError("threshold must be a proportion in [0, 1)")
    cutoff = f"{threshold:.1%}"
    task_ids = settings.get("task_ids") or sorted({row["task_id"] for row in rows})
    recorded_tasks = len({row["task_id"] for row in rows})
    is_demo = settings["mode"] == "demo"
    mode_label = "离线演示" if is_demo else "DeepSeek 实验"
    lines = ["# PerfCodeGen 小输入与大输入反馈对照", "", f"**{mode_label}**"]
    if is_demo:
        lines.extend(["", "离线演示使用预设代码验证输入生成、正确性检查和计时流程。"])
    else:
        lines.extend(["", f"模型 `{settings.get('model', '未记录')}`，请求参数 "
                          f"`temperature={settings.get('temperature', '未记录')}`，沿用 API 默认思考模式。"])
    lines.extend([
        "",
        f"已记录 {recorded_tasks}/{len(task_ids)} 道题。小输入档 `lid={settings.get('small_level', '?')}`，"
        f"大输入档 `lid={settings.get('large_level', '?')}`，"
        f"每用例计时 {settings.get('repeats', '?')} 轮。",
        f"明显变快指耗时下降至少 {cutoff}。中位加速按每题初始解耗时除以最终解耗时计算。"
        "两组的变快题数与中位加速均限于同题、同评测规模，"
        "且两组均成功生成反馈、优化前后都有有效计时的配对题。",
        "基线失败与最终失败按各组已记录题目计数。",
        "",
        "| 评测输入 | 反馈输入 | 已记录题 | 配对题 | 无反馈 | 基线失败 | 最终失败 | 明显变快 | 中位加速 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    findings = []
    for evaluation_scale, evaluation_label in SCALES.items():
        groups = {
            scale: {row["task_id"]: row for row in rows
                    if row["evaluation_scale"] == evaluation_scale and row["feedback_scale"] == scale}
            for scale in SCALES
        }
        timings = {
            scale: {task: (_seconds(row, "baseline"), _seconds(row, "final"))
                    for task, row in group.items()}
            for scale, group in groups.items()
        }
        paired = sorted(
            task for task in groups["small"].keys() & groups["large"].keys()
            if all(
                groups[scale][task]["feedback_status"] == "ok" and None not in timings[scale][task]
                for scale in SCALES
            )
        )
        improved = {}
        for scale, feedback_label in SCALES.items():
            improved[scale] = sum(_faster(*timings[scale][task], threshold) for task in paired)
            gains = [timings[scale][task][0] / timings[scale][task][1] for task in paired]
            baseline_failed = sum(before is None for before, _ in timings[scale].values())
            final_failed = sum(after is None for _, after in timings[scale].values())
            missing_feedback = sum(row["feedback_status"] != "ok" for row in groups[scale].values())
            better = improved[scale] if paired else "—"
            lines.append(
                f"| {evaluation_label} | {feedback_label} | {len(groups[scale])}/{len(task_ids)} | "
                f"{len(paired)} | {missing_feedback} | {baseline_failed} | {final_failed} | {better} | {_speedup(gains)} |"
            )
        if not paired:
            findings.append(f"{evaluation_label}评测暂无可比题，反馈差异待测。")
            continue
        findings.append(
            f"{evaluation_label}评测有 {len(paired)}/{len(task_ids)} 道题可以配对，"
            f"小输入反馈组有 {improved['small']} 道明显变快，大输入反馈组有 {improved['large']} 道。"
        )
        if evaluation_scale == "large":
            small = [timings["small"][task][1] for task in paired]
            large = [timings["large"][task][1] for task in paired]
            faster_large = sum(_faster(s, l, threshold) for s, l in zip(small, large))
            faster_small = sum(_faster(l, s, threshold) for s, l in zip(small, large))
            relative = _speedup([s / l for s, l in zip(small, large)])
            findings.append(
                f"在同一套大输入上，两组最终耗时的逐题比值（小输入反馈组 ÷ 大输入反馈组）"
                f"中位数为 {relative}。大输入反馈明显更快 {faster_large} 道，"
                f"小输入反馈明显更快 {faster_small} 道。"
            )
    if is_demo:
        findings.append("这些结果用于检查实验流程，模型对不同输入反馈的反应仍需通过 DeepSeek 实跑检验。")
    else:
        findings.append("这些结果反映本次题单、模型和计时条件下的表现。")
    lines.extend(["", "## 实测结论", "", "\n\n".join(findings), ""])
    return "\n".join(lines)


def write_results(output: Path, rows: list[dict], settings: dict):
    """Write machine-readable measurements and the same run's summary."""
    summary = _summary(rows, settings)
    output.mkdir(parents=True, exist_ok=True)
    temporary_csv = output / ".results.csv.tmp"
    temporary_summary = output / ".summary.md.tmp"
    with temporary_csv.open("w", encoding="utf-8-sig", newline="") as destination:
        writer = csv.DictWriter(destination, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    temporary_summary.write_text(summary, encoding="utf-8")
    temporary_csv.replace(output / "results.csv")
    temporary_summary.replace(output / "summary.md")
