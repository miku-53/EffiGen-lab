"""Run raw official correctness suites for a reproducible 200-task sample.

This is dataset coverage, not a 200-task optimization comparison. It uses the
canonical solutions included in the user-provided dataset and never edits it.
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import csv
import hashlib
import io
import json
import random
import statistics
import time
from pathlib import Path
from datetime import datetime, timezone, timedelta

HERE = Path(__file__).resolve().parent
SEED = 20261129
TARGET = 200


def count_asserts(source: str) -> int:
    try:
        return sum(isinstance(node, ast.Assert) for node in ast.walk(ast.parse(source)))
    except SyntaxError:
        return 0


def make_namespace(code: str, filename: str) -> dict:
    scope: dict = {}
    exec(
        "from typing import *\nfrom math import *\nfrom itertools import *\n"
        "from collections import *\nfrom functools import *\nfrom bisect import *\n"
        "from heapq import *\nfrom string import *\nimport random\nimport math",
        scope,
    )
    class TreeNode:
        def __init__(self, val=0, left=None, right=None):
            self.val, self.left, self.right = val, left, right

        @classmethod
        def from_list(cls, values):
            if not values or values[0] is None:
                return None
            root = cls(values[0])
            queue = [root]
            index = 1
            for node in queue:
                if index < len(values):
                    value = values[index]
                    index += 1
                    if value is not None:
                        node.left = cls(value)
                        queue.append(node.left)
                if index < len(values):
                    value = values[index]
                    index += 1
                    if value is not None:
                        node.right = cls(value)
                        queue.append(node.right)
            return root

    scope["TreeNode"] = TreeNode
    scope["create_tree"] = TreeNode.from_list
    exec(compile(code, filename, "exec"), scope)
    return scope


def check_suite(scope: dict, task: dict, key: str) -> dict:
    source = task.get(key) or ""
    if not source.strip():
        return {"status": "missing", "assertions": 0}
    local = dict(scope)
    local["solution"] = local["Solution"]()
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            exec(compile(source, f"<task {task['problem_idx']} {key}>", "exec"), local)
        return {"status": "ok", "assertions": count_asserts(source)}
    except Exception as exc:
        return {"status": "error", "assertions": count_asserts(source),
                "error": f"{type(exc).__name__}: {str(exc)[:300]}"}


def run_task(task: dict) -> dict:
    started = time.perf_counter()
    result = {"problem_idx": task["problem_idx"], "task_name": task["task_name"], "canonical": {}}
    try:
        scope = make_namespace(task["canonical_solution"], f"<canonical {task['problem_idx']}>")
        result["canonical"]["small_test_cases"] = check_suite(scope, task, "small_test_cases")
        result["canonical"]["test_case"] = check_suite(scope, task, "test_case")
        statuses = [x["status"] for x in result["canonical"].values()]
        result["status"] = "PASS" if statuses and all(s == "ok" for s in statuses) else "FAIL"
    except Exception as exc:
        result["status"] = "ERROR"
        result["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
    result["wall_seconds"] = time.perf_counter() - started
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path, help="Supplied 200-task subset or original full dataset")
    parser.add_argument("--output", type=Path, default=HERE / "recheck_200")
    args = parser.parse_args()
    dataset_path = args.dataset.resolve()
    output = args.output.resolve()
    if output == HERE:
        parser.error("Choose a separate output directory to preserve the supplied archive")
    load_started = time.perf_counter()
    raw = dataset_path.read_bytes()
    dataset = json.loads(raw)
    load_seconds = time.perf_counter() - load_started
    manifest = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
    existing_ids = [task["problem_idx"] for task in manifest["tasks"]]
    by_id = {task["problem_idx"]: task for task in dataset}
    if not set(existing_ids).issubset(by_id) or len(dataset) != len(by_id) or len(by_id) < TARGET:
        parser.error("The dataset must include the original 20 tasks and at least 200 distinct task IDs")
    if len(by_id) == TARGET:
        selected_ids = list(by_id)
    else:
        remaining = sorted(set(by_id) - set(existing_ids))
        selected_ids = existing_ids + random.Random(SEED).sample(remaining, TARGET - len(existing_ids))
    subset = [by_id[task_id] for task_id in selected_ids]
    output.mkdir(parents=True, exist_ok=True)
    (output / "dataset_200.json").write_text(
        json.dumps(subset, ensure_ascii=False, indent=2), encoding="utf-8")

    overall_started = time.perf_counter()
    records = []
    existing_id_set = set(existing_ids)
    for index, task in enumerate(subset, 1):
        record = run_task(task)
        record["selection_group"] = "previous_20" if task["problem_idx"] in existing_id_set else "random_extension_180"
        records.append(record)
        print(f"[{index:03d}/{TARGET}] {record['problem_idx']} {record['status']} "
              f"{record['wall_seconds']:.3f}s {record['task_name']}", flush=True)
    overall_seconds = time.perf_counter() - overall_started

    assertions = sum(s.get("assertions", 0) for r in records
                     for s in r.get("canonical", {}).values())
    summary = {
        "date_local": datetime.now(timezone(timedelta(hours=8))).date().isoformat(),
        "scope": "raw official correctness-suite coverage on canonical solutions; not a 200-task optimization comparison",
        "source_dataset": str(dataset_path),
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "source_task_count": len(dataset),
        "selected_task_count": len(records),
        "selection": {"seed": SEED, "previous_purposeful_tasks_included": len(existing_ids),
                      "uniform_random_extension": TARGET - len(existing_ids),
                      "reused_input_subset": len(by_id) == TARGET, "ids": selected_ids},
        "passed": sum(r["status"] == "PASS" for r in records),
        "failed": sum(r["status"] == "FAIL" for r in records),
        "errors": sum(r["status"] == "ERROR" for r in records),
        "official_assertions_syntactically_counted": assertions,
        "dataset_load_seconds": load_seconds,
        "run_wall_seconds_excluding_dataset_load": overall_seconds,
        "end_to_end_wall_seconds_including_dataset_load": load_seconds + overall_seconds,
        "mean_task_wall_seconds": statistics.mean(r["wall_seconds"] for r in records),
        "median_task_wall_seconds": statistics.median(r["wall_seconds"] for r in records),
        "limitations": [
            "Only canonical reference solutions are tested here; the additional 180 tasks have no new initial/optimized candidates or feedback profiles.",
            "Original dataset test strings are executed unchanged; failures are recorded and not silently corrected.",
            "Wall time is in-process test execution and excludes process launch per task.",
            "Assertion count is syntactic; it may overcount assertions not reached after an early failure.",
        ],
    }
    (output / "results_200.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    (output / "summary_200.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    with (output / "results_200.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        fields = ["problem_idx", "task_name", "selection_group", "status", "small_status",
                  "small_assertions", "official_status", "official_assertions", "wall_seconds", "error"]
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for record in records:
            suites = record.get("canonical", {})
            small, official = suites.get("small_test_cases", {}), suites.get("test_case", {})
            writer.writerow({
                "problem_idx": record["problem_idx"], "task_name": record["task_name"],
                "selection_group": record["selection_group"], "status": record["status"],
                "small_status": small.get("status", ""), "small_assertions": small.get("assertions", ""),
                "official_status": official.get("status", ""), "official_assertions": official.get("assertions", ""),
                "wall_seconds": f"{record['wall_seconds']:.6f}",
                "error": record.get("error", official.get("error", small.get("error", ""))),
            })
    (output / "run.log").write_text(
        "\n".join(f"{r['problem_idx']}\t{r['status']}\t{r['wall_seconds']:.6f}\t{r['task_name']}" for r in records) + "\n",
        encoding="utf-8")
    print("SUMMARY", json.dumps(summary, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
