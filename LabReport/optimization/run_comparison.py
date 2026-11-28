"""Paired PerfCodeGen experiment for ENAMEL input-scale feedback."""

import argparse
import hashlib
import json
import os
import reprlib
import statistics
import sys
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from threading import Lock

from openai import APIError, OpenAI

from examples import EXAMPLES, demo_candidate
from inputs import DEFAULT_SEED, DEFAULT_TASK_IDS, generate_pools, load_problems
from measurement import measure, reference
from report import write_results

OPTIMIZATION_DIR = Path(__file__).resolve().parent
LAB_REPORT = OPTIMIZATION_DIR.parent
sys.path.insert(0, str(LAB_REPORT))
from run_experiment_enamel import build_generic_prompt, build_solution, extract_code

SCALES = ("small", "large")
PREVIEW = reprlib.Repr()
PREVIEW.maxlist = 8
PREVIEW.maxtuple = 8
PREVIEW.maxstring = 160
MEASUREMENT_LOCK = Lock()


def input_preview(case):
    shapes = []
    for value in case.args:
        if isinstance(value, (str, bytes, list, tuple, set, frozenset, dict)):
            shapes.append(f"{type(value).__name__}(len={len(value)})")
        else:
            shapes.append(type(value).__name__)
    shape_text = ", ".join(shapes)
    return f"Size parameter: {case.size}; argument shapes: {shape_text}\nPreview: {PREVIEW.repr(case.args)}"


def feedback_prompt(code, case):
    return (
        "Good job! You generated the correct solution. Now let's optimize its time performance.\n"
        f"Here is your current solution:\n```python\n{code}\n```\n\n"
        "The following input took the most time among the cases we tested. "
        "An ellipsis marks an abbreviated preview, not an input literal.\n"
        f"{input_preview(case)}\n\n"
        "Optimize for inputs like this while preserving correctness, the function name and its API. "
        "Return a complete implementation inside a Python code block."
    )


def stats(result):
    times = result.times_s
    return {
        "status": result.status,
        "seconds": statistics.mean(times) if result.status == "ok" and times else None,
        "detail": result.error,
    }


class Benchmark:
    def __init__(self, problem, settings):
        self.problem = problem
        self.repeats = settings["repeats"]
        self.timeout = settings["timeout"]
        self.reference = {}
        self.cache = {}
        with MEASUREMENT_LOCK:
            self.pools = generate_pools(
                problem, count=settings["cases"], seed=settings["seed"],
                small_level=settings["small_level"], large_level=settings["large_level"],
            )
            for pool, cases in self.pools.items():
                if not cases:
                    raise ValueError(f"{pool}: no inputs")
                repeats = self.repeats if pool.startswith("evaluation_") else 0
                result = reference(problem, [case.args for case in cases], n_reps=repeats, timeout=self.timeout)
                if result.status != "ok":
                    raise ValueError(f"{pool}: expert solution {result.status}: {result.error}")
                self.reference[pool] = result

    def run(self, code, pool, *, timed=True):
        key = (code, pool, timed)
        if key not in self.cache:
            with MEASUREMENT_LOCK:
                self.cache[key] = measure(
                    self.problem, code, [case.args for case in self.pools[pool]],
                    self.reference[pool].answers, n_reps=self.repeats if timed else 0,
                    timeout=self.timeout,
                )
        return self.cache[key]

    def validate(self, code):
        if not code:
            return {"status": "empty", "seconds": None, "detail": "model returned no code"}
        for pool in ("correctness", "selection_small"):
            result = self.run(code, pool, timed=False)
            if result.status != "ok":
                outcome = stats(result)
                outcome["detail"] = f"{pool}: {outcome['detail'] or outcome['status']}"
                return outcome
        outcome = stats(self.run(code, "selection_large"))
        if outcome["status"] != "ok":
            outcome["detail"] = f"selection_large: {outcome['detail'] or outcome['status']}"
        return outcome


def initial_prompt(problem):
    return (
        f"{problem['prompt']}\n"
        "# 请补全这个函数（保留函数名和签名），只输出代码，用 ```python 代码块包裹，不要解释。\n"
    )


def repair_prompt(problem, code):
    return (
        f"下面的代码没有通过测试。题目：\n{problem['prompt']}\n"
        f"有问题的代码：\n{code}\n请修正并只输出完整的 Python 代码块。"
    )


def empty_rows(problem, settings, status, detail):
    sizes = problem["input_levels"]
    return [
        {
            "task_id": problem["task_id"], "feedback_scale": feedback, "evaluation_scale": evaluation,
            "feedback_size": sizes[settings[f"{feedback}_level"]],
            "evaluation_size": sizes[settings[f"{evaluation}_level"]],
            "feedback_status": "skipped", "baseline_status": status,
            "rd1_status": "skipped", "final_status": "skipped", "detail": detail,
        }
        for feedback in SCALES for evaluation in SCALES
    ]


def run_task(problem, settings, generator, stage_directory):
    task_id = problem["task_id"]
    record = {"task_id": task_id, "codes": {}, "validation": {}, "feedback": {}}
    try:
        benchmark = Benchmark(problem, settings)
    except (ValueError, TypeError, RuntimeError, OSError) as exc:
        record["rows"] = empty_rows(problem, settings, "input_error", str(exc))
        return record

    record["cases"] = {key: [case.case_id for case in pool] for key, pool in benchmark.pools.items()}

    def generate(stage, prompt):
        path = stage_directory / f"{stage}.json"
        prompt_fingerprint = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        saved = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        if saved.get("prompt_sha256") == prompt_fingerprint:
            code = saved["code"]
            print(f"  {task_id} [{stage}, cached]", flush=True)
        else:
            print(f"  {task_id} [{stage}]", flush=True)
            candidate = extract_code(generator(task_id, stage, prompt))
            code = build_solution(problem["prompt"], candidate, problem["entry_point"]) if candidate.strip() else ""
            stage_directory.mkdir(parents=True, exist_ok=True)
            save_json(path, {"prompt_sha256": prompt_fingerprint, "code": code})
        record["codes"][stage] = code
        return code

    base = generate("baseline", initial_prompt(problem))
    base_correct = base and benchmark.run(base, "correctness", timed=False).status == "ok"
    if not base_correct:
        base = generate("repair", repair_prompt(problem, base))
        checked = benchmark.run(base, "correctness", timed=False) if base else None
        if not checked or checked.status != "ok":
            status = checked.status if checked else "empty"
            detail = (checked.error if checked else None) or "baseline failed the common correctness cases"
            record["rows"] = empty_rows(problem, settings, status, detail)
            return record

    rd0 = generate("rd0", build_generic_prompt(base))
    base_validation = benchmark.validate(base)
    rd0_validation = benchmark.validate(rd0)
    record["validation"].update(baseline=base_validation, rd0=rd0_validation)

    # Upstream supplies rd0 to the feedback prompt when it works. The initial
    # solution remains an eligible fallback even when that rd0 is slower.
    start = rd0 if rd0_validation["status"] == "ok" else base
    record["rd1_start"] = "rd0" if rd0_validation["status"] == "ok" else "baseline"
    eligible = [
        (validation["seconds"], source, code)
        for source, code, validation in (("baseline", base, base_validation), ("rd0", rd0, rd0_validation))
        if validation["status"] == "ok"
    ]
    fallback = min(eligible, key=lambda item: item[0], default=None)

    rows = []
    for scale in SCALES:
        pool = f"feedback_{scale}"
        profile = benchmark.run(start, pool)
        feedback = {"status": profile.status, "detail": profile.error}
        record["feedback"][scale] = feedback
        validation = {"status": "skipped", "seconds": None, "detail": None}
        final = fallback
        if profile.status == "ok":
            index = max(range(len(profile.times_s)), key=profile.times_s.__getitem__)
            case = benchmark.pools[pool][index]
            feedback.update(case=case.case_id, seconds=profile.times_s[index], preview=input_preview(case))
            rd1 = generate(f"rd1_{scale}", feedback_prompt(start, case))
            validation = benchmark.validate(rd1)
            if validation["status"] == "ok" and (not final or validation["seconds"] < final[0]):
                final = (validation["seconds"], "rd1", rd1)
        record["validation"][f"rd1_{scale}"] = validation

        for evaluation in SCALES:
            pool = f"evaluation_{evaluation}"
            baseline = stats(benchmark.run(base, pool))
            outcome = stats(benchmark.run(final[2], pool)) if final else {
                "status": "skipped", "seconds": None, "detail": "no candidate passed selection",
            }
            details = [feedback["detail"], validation["detail"], baseline["detail"], outcome["detail"]]
            rows.append({
                "task_id": task_id, "feedback_scale": scale, "evaluation_scale": evaluation,
                "feedback_size": benchmark.pools[f"feedback_{scale}"][0].size,
                "evaluation_size": benchmark.pools[pool][0].size,
                "feedback_case": feedback.get("case"), "feedback_seconds": feedback.get("seconds"),
                "feedback_status": feedback["status"], "baseline_status": baseline["status"],
                "baseline_seconds": baseline["seconds"], "rd1_status": validation["status"],
                "rd1_validation_seconds": validation["seconds"], "final_source": final[1] if final else None,
                "final_status": outcome["status"], "final_seconds": outcome["seconds"],
                "reference_seconds": stats(benchmark.reference[pool])["seconds"],
                "detail": "; ".join(dict.fromkeys(detail for detail in details if detail)),
            })
    record["rows"] = rows
    return record


def save_json(path, data):
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pending.replace(path)


def api_generator(model, temperature):
    key = os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise ValueError("Configure DEEPSEEK_API_KEY in LabReport/.env before the API experiment.")
    client = OpenAI(
        api_key=key, base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        timeout=120, max_retries=1,
    )

    def generate(task_id, stage, prompt):
        response = client.chat.completions.create(
            model=model, temperature=temperature, messages=[{"role": "user", "content": prompt}],
        )
        return (response.choices[0].message.content or "") if response.choices else ""

    return generate


def run_pending(pending, settings, generator, jobs, stage_root, on_record):
    """Overlap API waits while the measurement lock serializes local workers."""
    if not pending:
        return False
    queue = iter(pending)
    service_failed = False
    worker_count = min(jobs, len(pending))
    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        def submit(item):
            position, problem = item
            task_id = problem["task_id"]
            print(f"[{position}/{len(settings['task_ids'])}] {task_id}", flush=True)
            stage_directory = stage_root / task_id.replace('/', '_')
            return executor.submit(run_task, problem, settings, generator, stage_directory)

        active = {submit(next(queue)) for _ in range(worker_count)}
        while active:
            finished, active = wait(active, return_when=FIRST_COMPLETED)
            for future in finished:
                try:
                    record = future.result()
                except APIError as exc:
                    service_failed = True
                    status = f" HTTP {exc.status_code}" if getattr(exc, "status_code", None) else ""
                    print(f"DeepSeek request failed: {type(exc).__name__}{status}.", file=sys.stderr)
                else:
                    on_record(record)

            if not service_failed:
                for _ in finished:
                    item = next(queue, None)
                    if item is not None:
                        active.add(submit(item))
    return service_failed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true", help="run offline smoke with hand-written candidates")
    mode.add_argument("--check-inputs", action="store_true", help="verify pools and expert answers without model calls")
    parser.add_argument("--tasks", nargs="+", help="task IDs or numbers, e.g. --tasks 0 5 HumanEval/22")
    parser.add_argument("--small-level", type=int, default=0)
    parser.add_argument("--large-level", type=int, default=2)
    parser.add_argument("--cases", type=int, default=3, help="desired inputs per pool")
    parser.add_argument("--repeats", type=int, default=12)
    parser.add_argument("--timeout", type=float, default=120, help="seconds per candidate worker")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--threshold", type=float, default=0.05, help="relative time change used in summary counts")
    parser.add_argument("--output", type=Path, help="run output folder")
    parser.add_argument("--resume", action="store_true", help="continue a run using the same settings")
    parser.add_argument("--limit-new", type=int, help="maximum new tasks this invocation")
    parser.add_argument("--jobs", type=int, default=1, help="maximum concurrent tasks; local measurements stay serial")
    args = parser.parse_args()

    if not 0 <= args.small_level < args.large_level <= 3:
        parser.error("require 0 <= small level < large level <= 3")
    if args.repeats < 3 or args.cases < 1 or args.timeout <= 0 or not 0 <= args.threshold < 1:
        parser.error("require repeats >= 3, cases >= 1, timeout > 0, and 0 <= threshold < 1")
    if args.limit_new is not None and args.limit_new < 1:
        parser.error("--limit-new must be positive")
    if args.jobs < 1:
        parser.error("--jobs must be positive")

    task_ids = args.tasks or (list(EXAMPLES) if args.demo else DEFAULT_TASK_IDS)
    task_ids = list(dict.fromkeys(f"HumanEval/{key}" if key.isdigit() else key for key in task_ids))
    if args.demo and any(task_id not in EXAMPLES for task_id in task_ids):
        parser.error(f"--demo supports {', '.join(EXAMPLES)}")

    settings = {
        "mode": "demo" if args.demo else "api", "task_ids": task_ids,
        "small_level": args.small_level, "large_level": args.large_level, "cases": args.cases,
        "repeats": args.repeats, "timeout": args.timeout, "seed": args.seed, "threshold": args.threshold,
        "model": None if args.demo else os.environ.get("MODEL_NAME", "deepseek-flash"),
        "temperature": None if args.demo else float(os.environ.get("TEMPERATURE", "0")),
        "dataset_sha256": hashlib.sha256((LAB_REPORT / "enamel" / "enamel.csv").read_bytes()).hexdigest(),
    }
    try:
        problems = load_problems(task_ids)
    except (ValueError, KeyError) as exc:
        parser.error(str(exc))

    if args.check_inputs:
        failures = 0
        for problem in problems:
            try:
                benchmark = Benchmark(problem, settings)
                counts = ", ".join(f"{pool}={len(cases)}" for pool, cases in benchmark.pools.items())
                print(f"{problem['task_id']}: {counts}", flush=True)
            except (ValueError, TypeError, RuntimeError, OSError) as exc:
                failures += 1
                print(f"{problem['task_id']}: {exc}", flush=True)
        return int(failures > 0)

    try:
        generator = demo_candidate if args.demo else api_generator(settings["model"], settings["temperature"])
    except ValueError as exc:
        parser.error(str(exc))

    output = (args.output or OPTIMIZATION_DIR / ("demo_results" if args.demo else "results")).resolve()
    output.mkdir(parents=True, exist_ok=True)
    manifest = output / "settings.json"
    if args.resume:
        if not manifest.is_file() or json.loads(manifest.read_text(encoding="utf-8")) != settings:
            parser.error("resume requires an existing run with identical settings")
    elif any(output.iterdir()):
        parser.error("output folder is not empty. Use --resume or choose a different --output.")
    else:
        save_json(manifest, settings)

    checkpoints = output / "tasks"
    checkpoints.mkdir(exist_ok=True)
    completed = {}
    pending = []

    def checkpoint_path(task_id):
        return checkpoints / f"{task_id.replace('/', '_')}.json"

    for index, problem in enumerate(problems, start=1):
        task_id = problem["task_id"]
        checkpoint = checkpoint_path(task_id)
        if checkpoint.exists():
            completed[task_id] = json.loads(checkpoint.read_text(encoding="utf-8"))
        elif args.limit_new is None or len(pending) < args.limit_new:
            pending.append((index, problem))

    def update_report():
        rows = [row for task_id in task_ids if task_id in completed for row in completed[task_id]["rows"]]
        write_results(output, rows, settings)

    def on_record(record):
        task_id = record["task_id"]
        save_json(checkpoint_path(task_id), record)
        completed[task_id] = record
        update_report()
        print(f"  [saved {len(completed)}/{len(problems)}] {task_id}", flush=True)

    update_report()
    failed = run_pending(pending, settings, generator, args.jobs, checkpoints / "stages", on_record)
    print(f"Results: {output} ({len(completed)}/{len(problems)} tasks)", flush=True)
    if failed:
        print("Resume after resolving the service error.", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
