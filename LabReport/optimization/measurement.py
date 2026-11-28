"""Run ENAMEL correctness checks and measure function calls in a worker process."""

import json
import math
import os
import pickle
import runpy
import subprocess
import sys
import tempfile
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from statistics import mean
from time import perf_counter_ns


TIMING_RUNS = 12
WORKER_TIMEOUT = 120
_BATCH_TARGET_NS = 100_000
_BATCH_MAX_CALLS = 128
_BATCH_COPY_BUDGET = 512 * 1024
_MAX_REPLY_BYTES = 1024 * 1024
_WORKER_PATH = Path(__file__).resolve()
_DATAUTILS_PATH = _WORKER_PATH.parents[1] / "enamel" / "datautils.py"


@dataclass
class MeasurementResult:
    status: str
    times_s: list = field(default_factory=list)
    error: str = ""
    failed_case: int = None


@dataclass
class ReferenceResult(MeasurementResult):
    answers: list = field(default_factory=list)


def reference(problem, inputs, *, n_reps=TIMING_RUNS, timeout=WORKER_TIMEOUT):
    """Run the trusted ENAMEL reference to obtain expected answers and timings."""
    code = f"{problem['prompt']}\n{problem['reference_solution']}"
    reply = _run_worker("reference", problem, code, inputs, [], n_reps, timeout)
    return ReferenceResult(**reply)


def measure(problem, code, inputs, answers, *, n_reps=TIMING_RUNS, timeout=WORKER_TIMEOUT):
    """Validate complete candidate source and return times in input order.

    Set n_reps=0 for correctness-only runs. Input copying, process startup,
    and correctness checks are outside the measured intervals.
    """
    reply = _run_worker("candidate", problem, code, inputs, answers, n_reps, timeout)
    return MeasurementResult(**reply)


def _error(message, *, status="error", failed_case=None):
    return {"status": status, "error": message[:300], "failed_case": failed_case}


def _run_worker(kind, problem, code, inputs, answers, n_reps, timeout):
    if n_reps < 0 or timeout <= 0:
        raise ValueError("n_reps must be non-negative and timeout must be positive")
    if kind == "candidate" and len(inputs) != len(answers):
        raise ValueError("one expected answer is required per input")

    payload = (problem["entry_point"], problem["checker"], code, inputs, answers, n_reps)
    try:
        with tempfile.TemporaryDirectory(prefix="effigen-measure-") as directory:
            workdir = Path(directory)
            request_path = workdir / "request.pkl"
            reply_path = workdir / "reply"
            with request_path.open("wb") as stream:
                pickle.dump(payload, stream, protocol=pickle.HIGHEST_PROTOCOL)

            process = subprocess.run(
                [sys.executable, "-I", "-B", str(_WORKER_PATH), kind, str(request_path), str(reply_path)],
                cwd=workdir,
                env=_worker_env(directory),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=timeout,
                check=False,
            )
            if process.returncode != 0:
                return _error(f"measurement worker exited with status {process.returncode}")
            expected_count = len(inputs) if n_reps else 0
            if kind == "candidate":
                return _read_candidate_reply(reply_path, expected_count, len(inputs))
            # This reply is written by the trusted reference worker only.
            with reply_path.open("rb") as stream:
                reply = pickle.load(stream)
            if reply["status"] == "ok" and (
                len(reply["answers"]) != len(inputs) or len(reply["times_s"]) != expected_count
            ):
                return _error("reference reply has the wrong number of results")
            return reply
    except subprocess.TimeoutExpired:
        return _error(f"measurement worker exceeded {timeout:g} s", status="timeout")
    except (OSError, ValueError, pickle.PickleError, EOFError) as exc:
        return _error(f"{type(exc).__name__}: {exc}")


def _worker_env(directory):
    # SystemRoot is needed by some Windows runtimes. Credentials and Python
    # environment customization are deliberately not passed to the worker.
    allowed = {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "LANG", "LC_CTYPE"}
    env = {name: value for name, value in os.environ.items() if name.upper() in allowed}
    env.update(TEMP=directory, TMP=directory, TMPDIR=directory)
    return env


def _read_candidate_reply(path, expected_count, input_count):
    # Never deserialize a pickle produced by generated code.
    with path.open("rb") as stream:
        raw = stream.read(_MAX_REPLY_BYTES + 1)
    if len(raw) > _MAX_REPLY_BYTES:
        return _error("measurement worker reply exceeds the size limit")
    reply = json.loads(raw)
    if not isinstance(reply, dict):
        return _error("measurement worker returned an invalid reply")
    status = reply.get("status")
    if status == "ok":
        times = reply.get("times_s")
        if not isinstance(times, list) or len(times) != expected_count or any(
            type(value) not in (float, int) or not 0 < value < math.inf for value in times
        ):
            return _error("measurement worker returned invalid timing data")
        return {"status": status, "times_s": times}
    error = reply.get("error")
    failed_case = reply.get("failed_case")
    if status not in ("error", "incorrect") or not isinstance(error, str) or (
        failed_case is not None and (type(failed_case) is not int or not 0 <= failed_case < input_count)
    ):
        return _error("measurement worker returned an invalid failure")
    return _error(error, status=status, failed_case=failed_case)


def _make_reference(code, entry_point):
    scope = runpy.run_path(str(_DATAUTILS_PATH))
    exec(compile(code, "<ENAMEL reference>", "exec"), scope)
    return scope[entry_point]


def _make_candidate(code, checker, entry_point):
    solution_scope = {}
    checker_scope = {}
    exec(compile(checker, "<ENAMEL checker>", "exec"), checker_scope)
    exec(compile(code, "<generated solution>", "exec"), solution_scope)
    return solution_scope[entry_point], checker_scope["__check"]


def _warm_call(function, case):
    arguments = deepcopy(case)
    started = perf_counter_ns()
    output = function(*arguments)
    return output, max(perf_counter_ns() - started, 1)


def _sample_case(function, case, n_reps, estimated_ns):
    # Batch sub-microsecond calls to improve precision. Bound the number of
    # prepared copies so early-exit functions can still use large test cases.
    case_bytes = len(pickle.dumps(case, protocol=pickle.HIGHEST_PROTOCOL))
    batch_size = max(1, min(
        _BATCH_TARGET_NS // estimated_ns,
        _BATCH_MAX_CALLS,
        _BATCH_COPY_BUDGET // case_bytes,
    ))
    samples = []
    for _ in range(n_reps):
        batch = [deepcopy(case) for _ in range(batch_size)]
        started = perf_counter_ns()
        for arguments in batch:
            output = function(*arguments)
        elapsed = perf_counter_ns() - started
        samples.append(max(elapsed, 1) / batch_size / 1_000_000_000)
    if len(samples) >= 3:
        samples = sorted(samples)[1:-1]
    return mean(samples), output


def _worker_result(kind, payload):
    entry_point, checker, code, inputs, expected, n_reps = payload
    is_reference = kind == "reference"
    if is_reference:
        function = _make_reference(code, entry_point)
    else:
        function, validate = _make_candidate(code, checker, entry_point)

    times = []
    answers = []
    for index, case in enumerate(inputs):
        try:
            output, estimated_ns = _warm_call(function, case)
            if is_reference:
                answers.append(deepcopy(output))
            elif not validate(deepcopy(case), deepcopy(expected[index]), output):
                return _error("ENAMEL checker did not accept the output", status="incorrect", failed_case=index)

            if n_reps:
                elapsed_s, output = _sample_case(function, case, n_reps, estimated_ns)
                if not is_reference and not validate(deepcopy(case), deepcopy(expected[index]), output):
                    return _error("ENAMEL checker rejected a timed output", status="incorrect", failed_case=index)
                times.append(elapsed_s)
        except BaseException as exc:
            return _error(f"{type(exc).__name__}: {exc}", failed_case=index)

    reply = {"status": "ok", "times_s": times}
    if is_reference:
        reply["answers"] = answers
    return reply


def _main():
    kind, request_path, reply_path = sys.argv[1:]
    with open(request_path, "rb") as stream:
        payload = pickle.load(stream)
    try:
        reply = _worker_result(kind, payload)
    except BaseException as exc:
        reply = _error(f"{type(exc).__name__}: {exc}")
    if kind == "candidate":
        Path(reply_path).write_text(json.dumps(reply), encoding="utf-8")
    else:
        with open(reply_path, "wb") as stream:
            pickle.dump(reply, stream, protocol=pickle.HIGHEST_PROTOCOL)


if __name__ == "__main__":
    _main()
