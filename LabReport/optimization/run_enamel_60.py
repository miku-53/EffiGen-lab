"""Run a paired generic vs measured-input ENAMEL comparison on 60 fixed tasks."""
import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from openai import APIError
import compare_feedback as paired
from run_comparison import (
    Benchmark, LAB_REPORT, api_generator, build_generic_prompt, build_solution, extract_code,
    feedback_prompt, initial_prompt, load_problems, repair_prompt, save_json,
)

HERE = Path(__file__).resolve().parent
IDS = list(range(30)) + [30 + round(i * 133 / 29) for i in range(30)]
OUT = HERE / "enamel_60"


def fresh(problem, settings, bench, stages, generate):
    task = problem["task_id"]

    def request(stage, prompt):
        path = stages / (stage + ".json")
        if path.exists():
            saved = paired.read_json(path)
            if saved["prompt"] == prompt:
                return saved["code"]
        text = extract_code(generate(task, stage, prompt))
        code = build_solution(problem["prompt"], text, problem["entry_point"]) if text.strip() else ""
        save_json(path, dict(prompt=prompt, code=code))
        return code

    base = request("baseline", initial_prompt(problem))
    if not base or bench.run(base, "correctness", timed=False).status != "ok":
        base = request("repair", repair_prompt(problem, base))
        if not base or bench.run(base, "correctness", timed=False).status != "ok":
            raise ValueError("baseline_failed")
    rd0 = request("rd0", build_generic_prompt(base))
    start_name = "rd0" if bench.validate(rd0)["status"] == "ok" else "baseline"
    codes = {"rd0": rd0, "baseline": base}
    start = codes[start_name]
    profile = bench.run(start, "feedback_large")
    if profile.status != "ok":
        raise ValueError("profile_" + profile.status)
    case = bench.pools["feedback_large"][max(range(len(profile.times_s)), key=profile.times_s.__getitem__)]
    codes["rd1_large"] = request("feedback", feedback_prompt(start, case))
    return dict(task_id=task, rd1_start=start_name, codes=codes,
                feedback={"large":{"case":case.case_id, "seconds":max(profile.times_s)}},
                cases={k:[c.case_id for c in v] for k,v in bench.pools.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=HERE / "enamel_30_archive")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("jobs must be positive")
    settings = paired.read_json(args.archive / "settings.json")
    raw = (LAB_REPORT / "enamel" / "enamel.csv").read_bytes()
    if settings["dataset_sha256"] not in {hashlib.sha256(s).hexdigest() for s in (raw,raw.replace(b"\r\n",b"\n"))}:
        parser.error("dataset differs from archive")
    tasks = [f"HumanEval/{i}" for i in IDS]
    if settings["mode"] != "api" or settings["task_ids"] != tasks[:30]:
        parser.error("expected the original API run for tasks 0-29")
    problems = load_problems(tasks)
    archived = {}
    fingerprints = {}
    for key in IDS[:30]:
        path = args.archive / "tasks" / f"HumanEval_{key}.json"
        content = path.read_bytes()
        fingerprints[str(key)] = hashlib.sha256(content.replace(b"\r\n",b"\n")).hexdigest()
        record = json.loads(content)
        if record["task_id"] != f"HumanEval/{key}" or "rd1_large" not in record["codes"]:
            parser.error(f"incomplete archive for {key}")
        archived[record["task_id"]] = record
    OUT.mkdir(exist_ok=True)
    manifest = dict(settings, task_ids=tasks, archive_sha256=fingerprints, comparison="generic_vs_slowest_large_v1")
    config = OUT / "settings.json"
    if config.exists() and paired.read_json(config) != manifest:
        parser.error("output settings differ")
    save_json(config, manifest)
    generator = api_generator(settings["model"], settings["temperature"])
    def process(problem):
        task = problem["task_id"]
        stage = OUT / task.replace("/", "_")
        stage.mkdir(exist_ok=True)
        result = stage / "pair.json"
        if result.exists():
            return paired.read_json(result)
        print(f"{task} started", flush=True)
        try:
            bench = Benchmark(problem, settings)
            record = archived.get(task)
            if record is None:
                source = stage / "shared.json"
                if source.exists():
                    record = paired.read_json(source)
                else:
                    record = fresh(problem, settings, bench, stage, generator)
                    save_json(source, record)
            row = paired.run_task(problem, record, settings, stage, generator, benchmark=bench)
        except (ValueError, TypeError, RuntimeError) as exc:
            row = dict(task_id=task, start="", generic_candidate="skipped", feedback_candidate="skipped",
                       generic_source="", feedback_source="", generic_status="skipped", feedback_status="skipped",
                       generic_seconds=None, feedback_seconds=None, generic_over_feedback=None, detail=str(exc))
        row.setdefault("detail","")
        save_json(result, row)
        return row
    def checkpoints():
        completed = {}
        for task in tasks:
            path = OUT / task.replace("/", "_") / "pair.json"
            if path.exists():
                completed[task] = paired.read_json(path)
        return completed

    rows = checkpoints()
    pending = [p for p in problems if p["task_id"] not in rows]
    try:
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = [pool.submit(process, p) for p in pending]
            for future in as_completed(futures):
                try:
                    row = future.result()
                except APIError as exc:
                    for f in futures:
                        f.cancel()
                    raise SystemExit(f"DeepSeek {type(exc).__name__} HTTP {getattr(exc,'status_code','')}. Rerun to resume.") from None
                rows[row["task_id"]] = row
                paired.report([rows[t] for t in tasks if t in rows], OUT, settings["threshold"])
    finally:
        paired.report(list(checkpoints().values()), OUT, settings["threshold"])
    print(OUT, flush=True)


if __name__ == "__main__":
    main()