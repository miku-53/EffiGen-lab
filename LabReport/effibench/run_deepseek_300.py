"""Reproduce EffiLearner-style line feedback with DeepSeek and the selected 300 tasks."""

import argparse
import csv
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
DATASET = BASE / "dataset_300.json"
DEFAULT_OUTPUT = BASE / "deepseek_300_results"


def load_env():
    path = BASE.parent / ".env"
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and key.strip() in ("DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "MODEL_NAME", "TEMPERATURE"):
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def launch_worker(task, code, profile, timeout):
    with tempfile.TemporaryDirectory(prefix="effibench-") as directory:
        root = Path(directory)
        req, reply = root / "request.json", root / "reply.json"
        req.write_text(json.dumps(dict(task=task, code=code, profile=profile), ensure_ascii=False), encoding="utf-8")
        names = {"SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "LANG"}
        env = {key: value for key, value in os.environ.items() if key.upper() in names}
        env.update(TEMP=directory, TMP=directory, TMPDIR=directory)
        python = getattr(sys, "_base_executable", sys.executable) if sys.platform == "win32" else sys.executable
        try:
            run = subprocess.run(
                [python, "-I", "-S", "-B", str(BASE / "deepseek_worker.py"), str(req), str(reply)],
                cwd=root, env=env, timeout=timeout, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            if not run.returncode:
                return json.loads(reply.read_text(encoding="utf-8"))
            return {"passed": False, "error": f"worker exited with {run.returncode}"}
        except subprocess.TimeoutExpired:
            return {"passed": False, "error": f"worker timed out after {timeout:g}s"}
        except (OSError, ValueError) as exc:
            return {"passed": False, "error": type(exc).__name__}


def save_json(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def ask(client, config, prompt, path):
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))["code"]
    from openai import APIError

    try:
        response = client.chat.completions.create(
            model=config["model"], temperature=config["temperature"],
            messages=[{"role": "user", "content": prompt}],
        )
    except APIError as exc:
        raise SystemExit(f"DeepSeek {type(exc).__name__} HTTP {getattr(exc, 'status_code', None)}. "
                         "Use --resume after the service recovers.") from None
    text = response.choices[0].message.content or "" if response.choices else ""
    fence = chr(96) * 3
    match = re.search(fence + r"(?:python|py)?[ \t]*\r?\n?(.*?)" + fence, text, re.S | re.I)
    code = (match.group(1) if match else text).strip()
    save_json(path, {"code": code, "prompt": prompt})
    return code


def reproduce(task, client, config, directory, timeout):
    run = {"task_id": task["problem_idx"], "name": task["task_name"], "versions": {}}
    versions = run["versions"]
    reference = versions["reference"] = launch_worker(task, task["canonical_solution"], False, timeout)
    if not reference["passed"]:
        run.update(status="reference_failed", detail=reference.get("error"))
        return run
    prompt = (f"{task['markdown_description']}\n\nImplement class Solution with signature "
              f"{task['entry_point']}({task['signature']}). Return complete Python code only.")
    directory.mkdir(exist_ok=True)
    baseline_code = ask(client, config, prompt, directory / "baseline.json")
    baseline = launch_worker(task, baseline_code, True, timeout)
    if not baseline["passed"]:
        fix = f"{prompt}\nPrevious code:\n{baseline_code}\nTest feedback: {baseline.get('error')}\nFix the code."
        baseline_code = ask(client, config, fix, directory / "repair.json")
        baseline = launch_worker(task, baseline_code, True, timeout)
    versions["baseline"] = baseline
    if not baseline["passed"]:
        run.update(status="baseline_failed", detail=baseline.get("error"))
        return run
    chosen = "baseline"
    if baseline.get("feedback"):
        improve = (f"{prompt}\nCurrent correct implementation:\n{baseline_code}\n"
                   f"Measured line feedback:\n{baseline['feedback']}\n"
                   "Reduce runtime and allocation while preserving correctness.")
        candidate = ask(client, config, improve, directory / "optimized.json")
        optimized = versions["optimized"] = launch_worker(task, candidate, False, timeout)
        if optimized["passed"] and (
            optimized["selection"]["seconds"], optimized["selection"]["peak_python_bytes"]
        ) < (baseline["selection"]["seconds"], baseline["selection"]["peak_python_bytes"]):
            chosen = "optimized"
    run.update(status="ok" if "optimized" in versions else "profile_failed",
               final_source=chosen, detail=baseline.get("profile_error"))
    return run


def export(output, task_ids):
    fields = ["task_id", "status", "final_source", "reference_seconds", "baseline_seconds",
              "optimized_seconds", "final_seconds", "reference_to_final", "baseline_to_final",
              "baseline_peak_bytes", "optimized_peak_bytes", "final_peak_bytes", "detail"]
    temp = output / "results.tmp"
    with temp.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for task_id in task_ids:
            path = output / f"{task_id}.json"
            if not path.is_file():
                continue
            row = json.loads(path.read_text(encoding="utf-8"))
            def values(name):
                return row["versions"].get(name, {}).get("evaluation", {})
            reference, base, opt, final = map(values, ("reference", "baseline", "optimized", row.get("final_source")))
            final_time = final.get("seconds")
            writer.writerow(dict(
                task_id=task_id, status=row["status"], final_source=row.get("final_source"),
                reference_seconds=reference.get("seconds"), baseline_seconds=base.get("seconds"),
                optimized_seconds=opt.get("seconds"), final_seconds=final_time,
                reference_to_final=reference["seconds"] / final_time if reference and final_time else None,
                baseline_to_final=base["seconds"] / final_time if base and final_time else None,
                baseline_peak_bytes=base.get("peak_python_bytes"), optimized_peak_bytes=opt.get("peak_python_bytes"),
                final_peak_bytes=final.get("peak_python_bytes"),
                detail=row.get("detail") or row["versions"].get("optimized", {}).get("error"),
            ))
    temp.replace(output / "results.csv")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--tasks", nargs="+", type=int, help="Run selected IDs from the prepared dataset")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    raw = args.dataset.read_bytes()
    dataset = json.loads(raw)
    available = {task["problem_idx"]: task for task in dataset}
    task_ids = list(dict.fromkeys(args.tasks or available))
    if set(task_ids) - available.keys() or any("performance_cases" not in available[i] for i in task_ids):
        parser.error("Use the prepared EffiBench dataset and IDs present in that dataset")
    load_env()
    key = os.getenv("DEEPSEEK_API_KEY", "")
    if not key or key in ("sk-你的key", "sk-your-key", "sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"):
        parser.error("Set DEEPSEEK_API_KEY in LabReport/.env first")
    from openai import OpenAI

    base_url = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    config = {"model": os.getenv("MODEL_NAME", "deepseek-flash"), "temperature": float(os.getenv("TEMPERATURE", "0")),
              "sha256": hashlib.sha256(raw).hexdigest(), "tasks": task_ids, "timeout": args.timeout, "timing_repeats": 12}
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    manifest = output / "settings.json"
    if args.resume:
        if not manifest.is_file() or json.loads(manifest.read_text(encoding="utf-8")) != config:
            parser.error("--resume requires matching settings")
    elif any(output.iterdir()):
        parser.error("Output directory already has files. Use --resume or --output.")
    else:
        save_json(manifest, config)
    client = OpenAI(api_key=key, base_url=base_url, timeout=120, max_retries=1)
    for position, task_id in enumerate(task_ids, 1):
        checkpoint = output / f"{task_id}.json"
        if checkpoint.is_file():
            continue
        print(f"[{position}/{len(task_ids)}] EffiBench/{task_id}", flush=True)
        save_json(checkpoint, reproduce(available[task_id], client, config, output / f"code_{task_id}", args.timeout))
        export(output, task_ids)
    export(output, task_ids)


if __name__ == "__main__":
    main()
