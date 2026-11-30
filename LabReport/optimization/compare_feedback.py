"""Compare generic and slow-input refinement using an archived ENAMEL run."""

import argparse
import csv
import hashlib
import json
import os
import statistics
from pathlib import Path

from openai import APIError
from run_comparison import (
    Benchmark, LAB_REPORT, api_generator, build_solution, extract_code,
    load_problems, save_json, stats,
)

HERE = Path(__file__).resolve().parent


def read_json(path):
    return json.loads(path.read_bytes())


def generic_prompt(code):
    return (
        "Good job! You generated the correct solution. Now let's optimize its time performance.\n"
        f"Here is your current solution:\n```python\n{code}\n```\n\n"
        "Optimize its time performance while preserving correctness, the function name and its API. "
        "Return a complete implementation inside a Python code block."
    )


def run_task(problem, record, settings, output, generate, benchmark=None):
    task = problem["task_id"]
    codes = record["codes"]
    baseline = codes.get("repair") or codes["baseline"]
    start = codes["rd0"] if record["rd1_start"] == "rd0" else baseline
    if benchmark is None:
        benchmark = Benchmark(problem, settings)
    if {k: [c.case_id for c in v] for k, v in benchmark.pools.items()} != record["cases"]:
        raise ValueError(f"{task}: rebuilt input IDs differ from archive")

    cache = output / (task.replace("/", "_") + "_generic.json")
    prompt = generic_prompt(start)
    if cache.exists():
        saved = read_json(cache)
        if saved["prompt"] != prompt:
            raise ValueError(f"{task}: cached prompt differs; use a new output folder")
        generic = saved["code"]
    else:
        reply = extract_code(generate(task, "generic", prompt))
        generic = build_solution(problem["prompt"], reply, problem["entry_point"]) if reply.strip() else ""
        save_json(cache, {"prompt": prompt, "code": generic})

    common = []
    for name, code in (("baseline", baseline), ("rd0", codes["rd0"])):
        checked = benchmark.validate(code)
        if checked["status"] == "ok":
            common.append((checked["seconds"], name, code))

    row = {"task_id": task, "start": record["rd1_start"]}
    arms = [("generic", generic), ("feedback", codes["rd1_large"])]
    if int(task.split("/")[-1]) % 2:
        arms.reverse()
    for arm, code in arms:
        checked = benchmark.validate(code)
        options = common.copy()
        if checked["status"] == "ok":
            options.append((checked["seconds"], "refined", code))
        row[arm + "_candidate"] = checked["status"]
        if options:
            _, name, final = min(options, key=lambda item: item[0])
            evaluated = stats(benchmark.run(final, "evaluation_large"))
        else:
            name = ""
            evaluated = {"seconds": None, "status": "no_correct_version"}
        row[arm + "_source"] = name
        row[arm + "_status"] = evaluated["status"]
        row[arm + "_seconds"] = evaluated["seconds"]
    generic_time, feedback_time = row["generic_seconds"], row["feedback_seconds"]
    row["generic_over_feedback"] = generic_time / feedback_time if generic_time and feedback_time else None
    return row


def report(rows, output, threshold):
    if not rows:
        return
    path = output / "results.csv"
    pending = path.with_suffix(".tmp")
    with pending.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    pending.replace(path)
    valid = [row for row in rows if row["generic_over_feedback"] is not None]
    wins = sum(r["feedback_seconds"] <= (1-threshold)*r["generic_seconds"] for r in valid)
    losses = sum(r["generic_seconds"] <= (1-threshold)*r["feedback_seconds"] for r in valid)
    ratio = statistics.median(r["generic_over_feedback"] for r in valid) if valid else None
    summary = dict(completed=len(rows), paired=len(valid), feedback_wins=wins, generic_wins=losses,
                   within_threshold=len(valid)-wins-losses, median_generic_over_feedback=ratio,
                   generic_candidate_passes=sum(r["generic_candidate"] == "ok" for r in rows),
                   feedback_candidate_passes=sum(r["feedback_candidate"] == "ok" for r in rows))
    save_json(output / "summary.json", summary)
    print(json.dumps(summary), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True, help="original results folder with settings.json and tasks/")
    parser.add_argument("--output", type=Path, default=HERE / "zhao_feedback_results")
    parser.add_argument("--check", action="store_true", help="check archive and dataset without model calls or measurements")
    parser.add_argument("--limit-new", type=int, help="process at most this many unfinished tasks")
    args = parser.parse_args()
    if args.limit_new is not None and args.limit_new < 1:
        parser.error("--limit-new must be positive")

    settings = read_json(args.archive / "settings.json")
    data = (LAB_REPORT / "enamel" / "enamel.csv").read_bytes()
    digests = {hashlib.sha256(b).hexdigest() for b in (data, data.replace(b"\r\n", b"\n"))}
    if settings["mode"] != "api" or settings["dataset_sha256"] not in digests:
        parser.error("archive mode or ENAMEL dataset differs")
    if os.getenv("MODEL_NAME", settings["model"]) != settings["model"] or float(os.getenv("TEMPERATURE", settings["temperature"])) != settings["temperature"]:
        parser.error("set MODEL_NAME and TEMPERATURE to match the archive settings")
    if args.output.resolve() == args.archive.resolve():
        parser.error("use a separate output folder for this experiment")
    problems = load_problems(settings["task_ids"])
    records = {}
    fingerprints = {}
    for problem in problems:
        task = problem["task_id"]
        raw = (args.archive / "tasks" / (task.replace("/", "_") + ".json")).read_bytes()
        record = json.loads(raw)
        if record["task_id"] != task or record["feedback"]["large"]["status"] != "ok" or "rd1_large" not in record["codes"]:
            parser.error(f"{task}: missing archived large-input refinement")
        records[task] = record
        fingerprints[task] = hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()
    print(f"Archive checked: {len(records)} tasks, {settings['model']}, {settings['repeats']} timing repeats.", flush=True)
    if args.check:
        return
    manifest = dict(method="generic-vs-archived-large-v1", settings=settings, records=fingerprints,
                    generic_prompt_template=generic_prompt("{code}"))
    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    settings_path = output / "settings.json"
    if settings_path.exists():
        if read_json(settings_path) != manifest:
            parser.error("output was created with different settings or candidates")
    elif any(output.iterdir()):
        parser.error("choose an empty output folder")
    else:
        save_json(settings_path, manifest)
    rows = []
    new = 0
    generate = None
    for index, problem in enumerate(problems, 1):
        task = problem["task_id"]
        result = output / (task.replace("/", "_") + ".json")
        if result.exists():
            rows.append(read_json(result))
            continue
        if args.limit_new is not None and new >= args.limit_new:
            continue
        print(f"[{index}/{len(records)}] {task}", flush=True)
        if generate is None:
            generate = api_generator(settings["model"], settings["temperature"])
        try:
            row = run_task(problem, records[task], settings, output, generate)
        except APIError as exc:
            raise SystemExit(f"DeepSeek {type(exc).__name__} HTTP {getattr(exc, 'status_code', '')}. Rerun the same command to continue.") from None
        save_json(result, row)
        rows.append(row)
        new += 1
        report(rows, output, settings["threshold"])
    report(rows, output, settings["threshold"])
    print(output.resolve())


if __name__ == "__main__":
    main()
