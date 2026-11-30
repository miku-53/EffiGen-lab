"""Compare archived EffiLearner rewrites with rewrites given measured resource targets."""
import argparse
import csv
import hashlib
import json
import os
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EFFIBENCH = HERE.parent / "effibench"
sys.path.insert(0, str(EFFIBENCH))
from run_deepseek_300 import DATASET, DEFAULT_OUTPUT, ask, launch_worker, load_env, save_json

OUTPUT = HERE / "effilearner_generation_results"


def read_json(path):
    return json.loads(path.read_bytes())


def initial_code(folder, checkpoint):
    digest = checkpoint["versions"]["baseline"]["sha256"]
    for name in ("repair.json", "baseline.json"):
        path = folder / name
        if path.is_file():
            code = read_json(path)["code"]
            if hashlib.sha256(code.encode()).hexdigest() == digest:
                return code
    raise ValueError("Archived initial code does not match its recorded hash")


def improved_prompt(task, code, baseline):
    metrics = baseline["selection"]
    timing = ", ".join(
        f"case {i}: {statistics.mean(sorted(samples)[1:-1])*1e6:.2f} us"
        for i, samples in enumerate(metrics["samples_seconds"], 1)
    )
    return (
        f"{task['markdown_description']}\n\nImplement class Solution with signature "
        f"{task['entry_point']}({task['signature']}). Return complete Python code only.\n"
        f"Current correct implementation:\n{code}\n\n"
        f"Measured line feedback:\n{baseline['feedback']}\n\n"
        f"Untraced measurements on separate development inputs: {timing}.\n"
        f"Mean runtime: {metrics['seconds']*1e6:.2f} us. "
        f"Peak allocated Python bytes (median): {metrics['peak_python_bytes']} B.\n"
        "Prioritize the time hotspots by removing repeated work and the memory hotspots by "
        "avoiding unnecessary intermediate collections. Aim to reduce either runtime or peak "
        "allocation by at least 5% without increasing the other. Preserve behavior and signature. "
        "Do not hard-code examples or keep caches across calls. Return complete Python code only."
    )


def result_row(task_id, original, revised):
    row = {"task_id": task_id}
    for label, result in (("original", original), ("new", revised)):
        eval_result = result.get("evaluation", {})
        row[f"{label}_passed"] = result["passed"]
        row[f"{label}_seconds"] = eval_result.get("seconds")
        row[f"{label}_peak_bytes"] = eval_result.get("peak_python_bytes")
        row[f"{label}_error"] = result.get("error", "")
    old, new = row["original_seconds"], row["new_seconds"]
    row["original_over_new"] = old / new if old and new else None
    return row


def write_report(output, records, total):
    rows = [result_row(r["task_id"], r["original"], r["new"]) for r in records]
    if not rows:
        return
    temp = output / "results.tmp"
    with temp.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    temp.replace(output / "results.csv")
    valid = [r for r in rows if r["original_over_new"] is not None]
    faster = [r for r in valid if r["new_seconds"] <= .95*r["original_seconds"]]
    slower = [r for r in valid if r["original_seconds"] <= .95*r["new_seconds"]]
    summary = dict(total_eligible=total, recorded=len(rows), paired=len(valid),
                   original_passed=sum(r["original_passed"] for r in rows),
                   new_passed=sum(r["new_passed"] for r in rows),
                   new_faster_5pct=len(faster), original_faster_5pct=len(slower),
                   within_threshold=len(valid)-len(faster)-len(slower),
                   new_lower_peak=sum(r["new_peak_bytes"] < r["original_peak_bytes"] for r in valid),
                   new_higher_peak=sum(r["new_peak_bytes"] > r["original_peak_bytes"] for r in valid),
                   new_faster_and_lower_peak=sum(r["new_peak_bytes"] < r["original_peak_bytes"] for r in faster),
                   median_original_over_new=statistics.median(r["original_over_new"] for r in valid) if valid else None)
    save_json(output / "summary.json", summary)
    print(json.dumps(summary), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=int, nargs="+", help="specific archived EffiBench IDs")
    parser.add_argument("--limit-new", type=int, help="maximum unfinished tasks to process in this invocation")
    parser.add_argument("--check", action="store_true", help="verify archive and list coverage without model calls")
    parser.add_argument("--resume", action="store_true", help="continue after an interruption")
    args = parser.parse_args()
    if args.limit_new is not None and args.limit_new < 1:
        parser.error("--limit-new must be positive")
    settings = read_json(DEFAULT_OUTPUT / "settings.json")
    dataset_bytes = DATASET.read_bytes()
    digest = hashlib.sha256(dataset_bytes).hexdigest()
    if digest != settings["sha256"]:
        parser.error("dataset bytes differ from reproduction settings")
    tasks = {t["problem_idx"]: t for t in json.loads(dataset_bytes)}
    eligible = {}
    for tid in settings["tasks"]:
        path = DEFAULT_OUTPUT / f"{tid}.json"
        folder = DEFAULT_OUTPUT / f"code_{tid}"
        if not path.is_file() or not (folder / "optimized.json").is_file():
            continue
        checkpoint = read_json(path)
        baseline = checkpoint["versions"].get("baseline", {})
        if baseline.get("passed") and baseline.get("feedback"):
            code = initial_code(folder, checkpoint)
            old = read_json(folder / "optimized.json")["code"]
            old_hash = checkpoint["versions"].get("optimized", {}).get("sha256")
            if old_hash and hashlib.sha256(old.encode()).hexdigest() != old_hash:
                parser.error(f"Archived rewrite differs for {tid}")
            eligible[tid] = (code, old, baseline)
    ids = list(dict.fromkeys(args.tasks)) if args.tasks else list(eligible)
    if not ids or set(ids) - eligible.keys():
        parser.error("requested task lacks an archived baseline/profile/rewrite")
    print(f"Eligible: {len(eligible)}/{len(settings['tasks'])}; selected: {len(ids)}", flush=True)
    if args.check:
        for tid in ids:
            code, _, baseline = eligible[tid]
            improved_prompt(tasks[tid], code, baseline)
        print("Archived code and prompt inputs verified. No API calls.")
        return

    load_env()
    key = os.getenv("DEEPSEEK_API_KEY")
    if not key:
        parser.error("set DEEPSEEK_API_KEY in LabReport/.env")
    from openai import OpenAI
    client = OpenAI(api_key=key, base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
                    timeout=120, max_retries=1)
    output = OUTPUT if not args.tasks else OUTPUT / ("task_" + "_".join(map(str, ids)))
    output.mkdir(parents=True, exist_ok=True)
    manifest = {"method": "line_feedback_with_resource_targets_v1", "dataset_sha256": digest,
                "model": settings["model"], "temperature": settings["temperature"],
                "timeout": settings["timeout"], "tasks": ids}
    manifest_path = output / "settings.json"
    if manifest_path.exists():
        if not args.resume or read_json(manifest_path) != manifest:
            parser.error("existing experiment requires --resume with identical settings")
    elif args.resume:
        parser.error("no existing experiment to resume")
    else:
        save_json(manifest_path, manifest)

    records = {tid: read_json(path) for tid in ids if (path := output / f"{tid}.json").exists()}
    pending = [tid for tid in ids if tid not in records][:args.limit_new]
    for tid in pending:
        print(f"[{len(records)+1}/{len(ids)}] EffiBench/{tid}", flush=True)
        task = tasks[tid]
        code, old, baseline = eligible[tid]
        prompt = improved_prompt(task, code, baseline)
        candidate_path = output / f"candidate_{tid}.json"
        if candidate_path.exists() and read_json(candidate_path)["prompt"] != prompt:
            parser.error(f"cached prompt differs for {tid}")
        candidate = ask(client, manifest, prompt, candidate_path)
        versions = [("original", old), ("new", candidate)]
        if tid % 2:
            versions.reverse()
        result = {label: launch_worker(task, source, False, settings["timeout"])
                  for label, source in versions}
        records[tid] = dict(task_id=tid, **result)
        save_json(output / f"{tid}.json", records[tid])
        write_report(output, [records[i] for i in ids if i in records], len(ids))
    if not pending:
        write_report(output, [records[i] for i in ids if i in records], len(ids))
    print(output)


if __name__ == "__main__":
    main()