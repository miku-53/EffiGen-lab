"""Build reproducible, separate sets of ENAMEL inputs for the comparison."""

import csv
import hashlib
import importlib.util
import pickle
import random
import time
from dataclasses import dataclass
from pathlib import Path


ENAMEL_DIR = Path(__file__).resolve().parents[1] / "enamel"
DEFAULT_TASK_IDS = tuple(f"HumanEval/{index}" for index in range(30))
DEFAULT_SEED = 998244353
CORRECTNESS_LEVEL = 0


def _load_datautils():
    spec = importlib.util.spec_from_file_location(
        "optimization_enamel_datautils", ENAMEL_DIR / "datautils.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return vars(module)


_DATAUTILS = _load_datautils()


@dataclass(frozen=True)
class InputCase:
    case_id: str
    level: int
    size: int
    args: tuple


def make_scope():
    """Return the helper namespace used by ENAMEL generators and solutions."""
    return {"time": time, **_DATAUTILS}


def load_problems(task_ids=None):
    """Read ENAMEL rows in the requested order, defaulting to HumanEval/0–29."""
    wanted = tuple(DEFAULT_TASK_IDS if task_ids is None else task_ids)
    if not wanted:
        raise ValueError("Select at least one ENAMEL task.")
    if len(set(wanted)) != len(wanted):
        raise ValueError("ENAMEL task IDs must be unique.")

    rows = {}
    with (ENAMEL_DIR / "enamel.csv").open(encoding="utf-8", newline="") as source:
        for row in csv.DictReader(source):
            if row["task_id"] in wanted:
                row["input_levels"] = tuple(map(int, row["input_levels"].split()))
                rows[row["task_id"]] = row
    missing = [task_id for task_id in wanted if task_id not in rows]
    if missing:
        raise ValueError(f"Unknown ENAMEL task IDs: {', '.join(missing)}")
    return [rows[task_id] for task_id in wanted]


def _make_generator(problem):
    source = problem["input_generator"]
    # Some generators choose from set-derived lists whose order changes between
    # Python processes. Sort those populations before using the seeded RNG.
    source = source.replace(
        "list(set(string.ascii_lowercase) - {a})", "sorted(set(string.ascii_lowercase) - {a})"
    ).replace(
        '"".join(set(string.ascii_lowercase) - set(vowels))',
        '"".join(sorted(set(string.ascii_lowercase) - set(vowels)))',
    ).replace(
        "list(charset - set(s[i - 2 : i]))", "sorted(charset - set(s[i - 2 : i]))"
    )
    scope = make_scope()
    exec(f"{problem['prompt']}\n{source}", scope)
    return scope["generate_input"]


def generate_pools(problem, *, count=3, seed=DEFAULT_SEED, small_level=0, large_level=2):
    """Generate disjoint correctness, feedback, selection and evaluation inputs.

    Each case records its ENAMEL level, generator size and case index. The
    generator size can describe the numeric range as well as a sequence length.
    """
    if count < 1:
        raise ValueError("Cases per pool must be positive.")
    levels = problem["input_levels"]
    if not 0 <= small_level < large_level < len(levels):
        raise ValueError(f"{problem['task_id']}: invalid levels {small_level}, {large_level}")

    next_case = {}
    seen = set()
    generator = _make_generator(problem)
    task_id = problem["task_id"]

    def next_unique(level):
        size = levels[level]
        for _ in range(96):
            index = next_case.get(level, 0)
            next_case[level] = index + 1
            random.seed(f"{seed}/{task_id}/{level}/{index}")
            result = generator(size=size, lid=level, cid=index)
            if not isinstance(result, (tuple, list)):
                raise ValueError(f"{task_id}: input generator must return a sequence of arguments.")
            args = tuple(result)
            fingerprint = hashlib.sha256(pickle.dumps(args, protocol=4)).digest()
            if fingerprint not in seen:
                seen.add(fingerprint)
                return InputCase(f"L{level}/C{index}", level, size, args)
        raise ValueError(f"{task_id}: could not generate enough distinct inputs at level {level}.")

    pool_levels = {
        "feedback_small": small_level,
        "feedback_large": large_level,
        "selection_small": small_level,
        "selection_large": large_level,
        "evaluation_small": small_level,
        "evaluation_large": large_level,
    }
    pools = {"correctness": []}
    pools.update({name: [] for name in pool_levels})
    random_state = random.getstate()
    try:
        # Preserve the first few level-0 CIDs for the benchmark's correctness
        # cases, then distribute consecutive CIDs across performance pools.
        pools["correctness"] = [next_unique(CORRECTNESS_LEVEL) for _ in range(count)]
        for _ in range(count):
            for name, level in pool_levels.items():
                pools[name].append(next_unique(level))
    finally:
        random.setstate(random_state)
    return pools
