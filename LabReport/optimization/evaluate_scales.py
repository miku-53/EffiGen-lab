"""Retest archived HumanEval/8 candidates across all four ENAMEL levels."""

import argparse
import json
from pathlib import Path
from statistics import mean

from inputs import generate_pools, load_problems
from measurement import TIMING_RUNS, measure, reference


TASK_ID = "HumanEval/8"
DEFAULT_RESULTS = Path(__file__).resolve().parent / "results"


def archived_candidates(directory):
    record_path = directory / "tasks" / "HumanEval_8.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    if record["task_id"] != TASK_ID:
        raise ValueError(f"Unexpected task ID in {record_path}")
    codes = record["codes"]
    candidates = {"baseline": codes.get("repair") or codes["baseline"]}
    sources = {}
    for scale in ("small", "large"):
        rows = [row for row in record["rows"] if row["feedback_scale"] == scale]
        sources_for_scale = {row["final_source"] for row in rows}
        if len(sources_for_scale) != 1 or any(row["final_status"] != "ok" for row in rows):
            raise ValueError(f"No single validated final candidate for {scale} feedback")
        source = sources_for_scale.pop()
        sources[scale] = source
        if source == "baseline":
            candidates[scale] = candidates["baseline"]
        else:
            candidates[scale] = codes[f"rd1_{scale}" if source == "rd1" else source]
    if not all(candidates.values()):
        raise ValueError("The archived candidate source is incomplete")
    return candidates, sources


def evaluate(problem, candidates, settings):
    case_count = settings["cases"]
    timeout = settings["timeout"]
    seed = f"{settings['seed']}/cross-scale"
    results = []
    for low, high in ((0, 1), (2, 3)):
        pools = generate_pools(problem, count=case_count, seed=seed, small_level=low, large_level=high)
        for scale in ("small", "large"):
            pool = pools[f"evaluation_{scale}"]
            inputs = [case.args for case in pool]
            expected = reference(problem, inputs, n_reps=0, timeout=timeout)
            if expected.status != "ok":
                raise RuntimeError(f"Level {pool[0].level} reference failed: {expected.error}")
            timings = {}
            order = list(candidates)
            offset = pool[0].level % len(order)
            for name in order[offset:] + order[:offset]:
                result = measure(problem, candidates[name], inputs, expected.answers, n_reps=TIMING_RUNS, timeout=timeout)
                if result.status != "ok":
                    raise RuntimeError(f"Level {pool[0].level}, {name}: {result.status}, {result.error}")
                timings[name] = mean(result.times_s)
            results.append((pool[0].level, pool[0].size, timings))
            print(f"{TASK_ID} level {pool[0].level} n={pool[0].size}: evaluated {len(pool)} cases", flush=True)
    return results


def render_report(problem, results, sources, settings):
    rows = [
        f"# {TASK_ID} {problem['entry_point']} 跨输入规模效果",
        "",
        f"模型为 `{settings['model']}`。沿用主实验归档的初始解和两组最终解"
        f"（小输入反馈采用 `{sources['small']}`，大输入反馈采用 `{sources['large']}`）。"
        f"使用与主实验不同的随机种子，每档生成 {settings['cases']} 个独立评测输入，三份代码使用同一组用例。"
        f"每个用例进程内计时 {TIMING_RUNS} 次，去掉最快和最慢各一次，汇总为该档平均耗时。",
        "",
        "| ENAMEL 档位 | 列表元素数 | 初始解（ms） | 小输入反馈终解（ms） | 大输入反馈终解（ms） | 初始 ÷ 小反馈 | 初始 ÷ 大反馈 | 小反馈 ÷ 大反馈 |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    feedback_ratios = []
    for level, size, timings in results:
        baseline, small, large = (timings[name] for name in ("baseline", "small", "large"))
        feedback_ratio = small / large
        feedback_ratios.append(feedback_ratio)
        rows.append(
            f"| {level} | {size:,} | {baseline * 1000:.4f} | {small * 1000:.4f} | {large * 1000:.4f} |"
            f" {baseline / small:.3f}× | {baseline / large:.3f}× | {feedback_ratio:.3f}× |"
        )
    increasing = all(a <= b for a, b in zip(feedback_ratios, feedback_ratios[1:]))
    trend = "逐档上升" if increasing else "随规模波动"
    rows.extend([
        "",
        f"本题大输入反馈组相对小输入反馈组的速度比{trend}，"
        f"在 {results[0][1]:,} 个元素时为 {feedback_ratios[0]:.3f}×，"
        f"在 {results[-1][1]:,} 个元素时为 {feedback_ratios[-1]:.3f}×。",
        "",
    ])
    return "\n".join(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=DEFAULT_RESULTS, help="directory with the API run checkpoint")
    args = parser.parse_args()
    settings = json.loads((args.results / "settings.json").read_text(encoding="utf-8"))
    if settings["mode"] != "api":
        parser.error("the checkpoint must be from a real API comparison")
    candidates, sources = archived_candidates(args.results)
    problem = load_problems([TASK_ID])[0]
    results = evaluate(problem, candidates, settings)
    output = args.results / "跨输入规模.md"
    output.write_text(render_report(problem, results, sources, settings), encoding="utf-8")
    print(output.resolve())


if __name__ == "__main__":
    main()
