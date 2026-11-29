"""Run one candidate in a separate process on data-only official cases."""

import hashlib
import json
import sys
from copy import deepcopy
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from select_effibench import suite
from worker import measure, memory, namespace
from effilearner_feedback import profile_callable, render_feedback


def evaluate(request):
    task = request["task"]
    entry = task["entry_point"]
    code = request["code"]
    case_groups = task["performance_cases"]
    scope = namespace(code, "<candidate>")
    exec("import heapq\nfrom heapq import *\nimport string", scope)
    make_function = lambda: getattr(scope["Solution"](), entry)
    small = suite(task["small_test_cases"], entry)
    official = suite(task["test_case"], entry)
    checks = small + official
    for index, (args, expected) in enumerate(checks):
        if make_function()(*deepcopy(args)) != expected:
            return {"passed": False, "error": f"incorrect {('example' if index < len(small) else 'official')} case {index}"}
    result = {"passed": True, "checked": len(checks), "sha256": hashlib.sha256(code.encode()).hexdigest()}
    for group in ("selection", "evaluation"):
        cases = [official[i][0] for i in case_groups[group]]
        result[group] = {**measure(make_function(), cases), **memory(make_function(), cases)}
    if request["profile"]:
        args = official[case_groups["profile"][0]][0]
        try:
            result["feedback"] = render_feedback(profile_callable(make_function(), args, top_n=3))
        except Exception as exc:
            result["profile_error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
    return result


if __name__ == "__main__":
    request_file, reply_file = map(Path, sys.argv[1:])
    try:
        output = evaluate(json.loads(request_file.read_text(encoding="utf-8")))
    except Exception as exc:
        output = {"passed": False, "error": f"{type(exc).__name__}: {str(exc)[:300]}"}
    reply_file.write_text(json.dumps(output, ensure_ascii=False), encoding="utf-8")
