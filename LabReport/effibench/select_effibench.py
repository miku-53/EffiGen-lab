"""Select a deterministic EffiBench subset without executing solutions or tests."""

import argparse
import ast
import hashlib
import json
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATASET = HERE / "dataset_300.json"


def signature(task):
    module = ast.parse(task["canonical_solution"])
    cls = next(node for node in module.body if isinstance(node, ast.ClassDef) and node.name == "Solution")
    methods = [node for node in cls.body if isinstance(node, ast.FunctionDef) and not node.name.startswith("_")]
    tests = ast.parse(task["test_case"])
    called = {node.func.attr for node in ast.walk(tests) if isinstance(node, ast.Call)
              and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name)
              and node.func.value.id == "solution"}
    method, = [node for node in methods if node.name in called]
    if any(node.id in ("TreeNode", "ListNode", "Node", "NestedInteger", "MountainArray")
           for node in ast.walk(method) if isinstance(node, ast.Name)):
        raise ValueError("unsupported data type")
    return method.name, ast.unparse(method.args)


def suite(source, method):
    """Decode flat equality assertions with literal arguments and expected values."""
    cases = []
    for node in ast.parse(source).body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "solution"
                and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name)
                and node.value.func.id == "Solution" and not node.value.args and not node.value.keywords):
            continue
        if not isinstance(node, ast.Assert) or not isinstance(node.test, ast.Compare):
            raise ValueError("unsupported test statement")
        comparison = node.test
        call = comparison.left
        if (len(comparison.ops) != 1 or not isinstance(comparison.ops[0], ast.Eq)
                or not isinstance(call, ast.Call) or call.keywords or not isinstance(call.func, ast.Attribute)
                or call.func.attr != method or not isinstance(call.func.value, ast.Name)
                or call.func.value.id != "solution"):
            raise ValueError("unsupported test expression")
        args = tuple(ast.literal_eval(arg) for arg in call.args)
        answer = ast.literal_eval(comparison.comparators[0])
        cases.append((args, answer))
    return cases


def input_size(value):
    if isinstance(value, (list, tuple, dict, set)):
        items = value.values() if isinstance(value, dict) else value
        return len(value) + sum(input_size(item) for item in items)
    if isinstance(value, (str, bytes)):
        return len(value)
    return 1


def performance_indices(cases):
    unique = {}
    for index, (args, _) in enumerate(cases):
        unique.setdefault(repr(args), (input_size(args), index))
    ranked = sorted(unique.values(), reverse=True)
    if len(ranked) < 12 or ranked[0][0] < 16:
        raise ValueError("insufficient varied or nontrivial official inputs")
    largest = [index for _, index in ranked[:7]]
    return {"profile": largest[:1], "selection": largest[1::2], "evaluation": largest[2::2]}


def select(tasks, excluded):
    groups = defaultdict(list)
    for task in tasks:
        try:
            task_id = task["problem_idx"]
            if task_id in excluded or not task["markdown_description"].strip():
                continue
            method, args = signature(task)
            examples = suite(task["small_test_cases"], method)
            tests = suite(task["test_case"], method)
            if not examples or len(tests) < 12:
                continue
            expected = {}
            for inputs, answer in examples + tests:
                if expected.setdefault(repr(inputs), answer) != answer:
                    raise ValueError("conflicting expected outputs for identical inputs")
            indices = performance_indices(tests)
        except (SyntaxError, ValueError, TypeError, StopIteration, KeyError, RecursionError):
            continue
        difficulty = str(task.get("difficulty", "unspecified"))
        data = {key: task[key] for key in ("problem_idx", "task_name", "markdown_description",
                                         "canonical_solution", "small_test_cases", "test_case")}
        data.update(entry_point=method, signature=args, difficulty=difficulty, performance_cases=indices)
        priority = hashlib.sha256(f"20261129/{task_id}".encode()).hexdigest()
        groups[difficulty].append((min(input_size(tests[i][0]) for i in indices["evaluation"]),
                                   priority, data))
    for bucket in groups.values():
        bucket.sort(key=lambda item: (-min(item[0], 256), item[1]))
    ordered = []
    for index in range(max(map(len, groups.values()), default=0)):
        for difficulty in sorted(groups):
            if index < len(groups[difficulty]):
                ordered.append(groups[difficulty][index][2])
    return ordered


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, default=DATASET)
    parser.add_argument("--audit", type=Path, help="Optional previous 200-task reference audit")
    args = parser.parse_args()
    source = args.source.read_bytes()
    tasks = json.loads(source)
    if len({task["problem_idx"] for task in tasks}) != len(tasks):
        parser.error("source contains duplicate task IDs")
    excluded = set()
    if args.audit:
        audit = json.loads(args.audit.read_text(encoding="utf-8"))
        excluded = {row["problem_idx"] for row in audit if row["status"] != "PASS"}
    candidates = select(tasks, excluded)
    if len(candidates) < 300:
        parser.error(f"only {len(candidates)} tasks qualified; existing dataset was preserved")
    selected = candidates[:300]
    payload = "[\n" + ",\n".join(json.dumps(task, ensure_ascii=False, separators=(",", ":"))
                               for task in selected) + "\n]\n"
    temp = args.output.with_suffix(".tmp")
    temp.write_text(payload, encoding="utf-8")
    temp.replace(args.output)
    print(f"Selected {len(selected)} of {len(tasks)} tasks ({len(candidates)} qualified).")
    print(f"Source SHA-256: {hashlib.sha256(source).hexdigest()}")


if __name__ == "__main__":
    main()
