"""Compare two selection rules offline on saved EffiBench checkpoints."""

import argparse
import csv
import json
import statistics
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIELDS = ("task_id", "run_status", "candidate_status", "policy", "chosen", "baseline_seconds",
          "final_seconds", "speedup", "baseline_peak_bytes", "final_peak_bytes", "peak_change_bytes")


def compare(record):
    versions = record["versions"]
    base = versions.get("baseline", {})
    candidate = versions.get("optimized", {})
    candidate_status = ("passed" if candidate.get("passed") else "failed") if candidate else "unavailable"
    common = dict(task_id=record["task_id"], run_status=record["status"], candidate_status=candidate_status)
    if not base.get("passed"):
        return [common]
    balanced = "baseline"
    if candidate.get("passed"):
        first = base["selection"]
        second = candidate["selection"]
        t0, t1 = first["seconds"], second["seconds"]
        m0, m1 = first["peak_python_bytes"], second["peak_python_bytes"]
        if (t1 <= 0.95*t0 and m1 <= m0) or (m0 > 0 and m1 <= 0.95*m0 and t1 <= t0):
            balanced = "optimized"
    rows = []
    for policy, chosen in (("time_first", record["final_source"]), ("balanced", balanced)):
        if not versions[chosen]["passed"]:
            raise ValueError(f"Invalid selected version for {record['task_id']}")
        initial, final = base["evaluation"], versions[chosen]["evaluation"]
        rows.append(dict(common, policy=policy, chosen=chosen, baseline_seconds=initial["seconds"],
                         final_seconds=final["seconds"], speedup=initial["seconds"]/final["seconds"],
                         baseline_peak_bytes=initial["peak_python_bytes"], final_peak_bytes=final["peak_python_bytes"],
                         peak_change_bytes=final["peak_python_bytes"] - initial["peak_python_bytes"]))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=HERE.parent / "effibench" / "deepseek_300_results")
    parser.add_argument("--csv", type=Path, help="optional destination for paired per-task results")
    args = parser.parse_args()
    tasks = json.loads((args.input / "settings.json").read_bytes())["tasks"]
    rows = []
    statuses = Counter()
    for task in tasks:
        path = args.input / f"{task}.json"
        if path.is_file():
            record = json.loads(path.read_bytes())
            if record["task_id"] != task:
                parser.error(f"unexpected task ID in {path}")
            statuses[record["status"]] += 1
            rows.extend(compare(record))
    print(f"Completed {statuses.total()}/{len(tasks)}. Status: {dict(statuses)}")
    print("Evaluation metrics below use paired tasks with a passing baseline. Fallbacks are included.")
    for policy in ("time_first", "balanced"):
        group = [row for row in rows if row.get("policy") == policy]
        if not group:
            continue
        faster = [r for r in group if r["final_seconds"] < r["baseline_seconds"]]
        print(policy, json.dumps(dict(
            paired=len(group), optimized_candidate_passes=sum(r["candidate_status"] == "passed" for r in group),
            selected_optimized=sum(r["chosen"] == "optimized" for r in group),
            fallback=sum(r["chosen"] == "baseline" for r in group),
            faster_and_lower_peak=sum(r["peak_change_bytes"] < 0 for r in faster),
            faster_but_higher_peak=sum(r["peak_change_bytes"] > 0 for r in faster),
            slower=sum(r["final_seconds"] > r["baseline_seconds"] for r in group),
            higher_peak=sum(r["peak_change_bytes"] > 0 for r in group),
            median_speedup=statistics.median(r["speedup"] for r in group),
            median_peak_change_bytes=statistics.median(r["peak_change_bytes"] for r in group))))
    if args.csv:
        if args.csv.suffix.lower() != ".csv" or args.csv.resolve() == (args.input / "results.csv").resolve():
            parser.error("choose a separate .csv filename for the policy comparison")
        pending = args.csv.with_suffix(".tmp")
        with pending.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        pending.replace(args.csv)
        print(args.csv.resolve())


if __name__ == "__main__":
    main()
