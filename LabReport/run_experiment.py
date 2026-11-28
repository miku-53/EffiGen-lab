"""
PerfCodeGen 复现主脚本（赵恩绅负责的 PerfCodeGen 组）

本脚本做三件事：
1. 让大模型生成 HumanEval 题目的初始解，并用官方单元测试验证正确性；
2. 对每道题的所有测试用例分别计时，argmax 出「最耗时用例」，拼进优化 prompt
   （对齐官方 PerfCodeGen 的 time_execution_feedback_with_testcase）；
3. 让模型基于反馈做性能优化，验证优化后代码的正确性，并回退到「最快的正确解」。

统一实验协议（组长王旭川定，赵恩绅 / 王二锋共用）：
- E = 12 次计时，去掉一个最大值和一个最小值后取平均；
- 加速比分母统一用 canonical_solution 的执行时间，即 speedup = canonical_time / final_time；
- 同一模型、同一温度，题单写死，保证三组数据可比。

运行方式：
    1) 在本文件同目录放一个 .env，写入 DEEPSEEK_API_KEY="sk-..."（可选 MODEL_NAME、BASE_URL、TEMPERATURE）；
    2) 运行 python run_experiment.py；
    3) 结果写入 experiment_results.csv，每题的生成代码/优化代码写入 solutions/<task>.json。
"""

import json
import time
import subprocess
import re
import csv
import os
import sys
import tempfile
from openai import OpenAI

# ================= 1. 路径、统一协议与全局配置 =================
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
# 每题生成代码/优化代码的保存目录（便于复查、复现、做 PPT 小案例）
SOLUTIONS_DIR = os.path.join(SCRIPT_DIR, "solutions")
# 数据集路径：兼容两种仓库布局，避免数据集位置变动后脚本找不到文件
#   1) 新布局：数据集在仓库根目录 HumanEval.jsonl/ 下（组长把 LabReport/HumanEval.jsonl 移到了根目录）
#   2) 旧布局：数据集在 LabReport/HumanEval.jsonl/ 下
_REPO_ROOT = os.path.dirname(SCRIPT_DIR)
_DATASET_CANDIDATES = [
    os.path.join(_REPO_ROOT, "HumanEval.jsonl", "human-eval-v2-20210705.jsonl"),
    os.path.join(SCRIPT_DIR, "HumanEval.jsonl", "human-eval-v2-20210705.jsonl"),
]
DATASET_FILE = next((p for p in _DATASET_CANDIDATES if os.path.exists(p)), _DATASET_CANDIDATES[0])
# 结果 CSV 路径
RESULT_CSV = os.path.join(SCRIPT_DIR, "experiment_results.csv")

TIMING_RUNS = 12      # E=12：同一份代码重复运行计时的次数
TIMEOUT = 10          # 单次运行超时（秒），防止死循环卡死
SLOWEST_REPEAT = 3    # 单个测试用例计时时重复执行的最小次数
SLOWEST_TIMEOUT = 60  # 逐测试用例计时整体的超时时间（秒）

# 【复现关键】题单写死，保证每次运行、每个人跑的题完全一致。
# 如需改成其他题目，直接修改这个列表即可（例如只跑前 10 题就写 range(10)）。
TASK_IDS = [f"HumanEval/{i}" for i in range(15)]
# 当 TASK_IDS 为 None 时的兜底：取数据集前 N 题（当前 TASK_IDS 已写死，此项一般用不到）
TASKS_TO_RUN = 15

# ================= 2. 读取 .env 与 API 配置 =================
def _load_env():
    """
    读取脚本同目录下的 .env 文件（KEY=VALUE 格式）。

    这样做的好处：API Key 只放在本地 .env 里，不写进代码、不会提交到 Git。
    这里不依赖 python-dotenv，避免额外安装第三方库。
    """
    env_path = os.path.join(SCRIPT_DIR, ".env")
    if not os.path.exists(env_path):
        return
    with open(env_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            # 跳过空行、注释行、以及不是 KEY=VALUE 的行
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            # setdefault：如果系统环境变量里已经有同名变量，则以系统环境变量为准
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

_load_env()

# 从环境变量读取配置；.env 里的值会在这里生效
API_KEY = os.getenv("DEEPSEEK_API_KEY")  # DeepSeek 的 API Key（务必只放在 .env）
BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
MODEL_NAME = os.getenv("MODEL_NAME", "deepseek-coder")
TEMPERATURE = float(os.getenv("TEMPERATURE", "0"))  # 默认温度 0，保证结果稳定可复现

def _get_client():
    """
    创建 OpenAI 兼容客户端。
    如果没配置 Key，直接给出清晰的中文提示并退出，避免后面反复报网络错误。
    """
    if not API_KEY:
        raise SystemExit(
            "❌ 未找到 DeepSeek 的 API Key。\n"
            f"   请在文件 {os.path.join(SCRIPT_DIR, '.env')} 里写一行：\n"
            '   DEEPSEEK_API_KEY="sk-你的key"'
        )
    return OpenAI(api_key=API_KEY, base_url=BASE_URL)

def call_llm(prompt):
    """
    调用大模型，最多重试 3 次，避免网络波动导致整题失败。
    返回模型回复文本；三次都失败则返回空字符串。
    """
    client = _get_client()
    for attempt in range(3):
        try:
            response = client.chat.completions.create(
                model=MODEL_NAME,
                messages=[{"role": "user", "content": prompt}],
                temperature=TEMPERATURE,
            )
            return response.choices[0].message.content
        except Exception as e:
            print(f"  [警告] API 调用失败，正在重试 ({attempt + 1}/3)... 错误: {e}")
            time.sleep(2)
    return ""

# ================= 3. 代码提取与规范化 =================
def extract_code(text):
    """
    从模型回复里提取 Python 代码块。

    优先取 ```python ... ``` 或 ``` ... ``` 包裹的内容；
    如果模型没有用代码块包裹，则把整段文本当作代码返回（再交给 build_full_code 处理）。
    """
    if not text:
        return ""
    match = re.search(r'```[ \t]*(?:python|py)?[ \t]*\r?\n?(.*?)```', text, re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1)
    return text

def _prompt_imports(prompt):
    """
    从 HumanEval 的 prompt 里取出「函数定义之前」的 import 行。

    用途：模型有时会返回完整函数（自带 import），有时只返回函数体。
    当返回完整函数时，我们只补上 prompt 里的 import，避免把整段 prompt 拼进去造成重复 def。
    """
    imports = []
    for line in prompt.splitlines():
        s = line.strip()
        # 遇到函数/类定义就停止，说明 import 区域已经结束
        if s.startswith("def ") or s.startswith("class "):
            break
        if s.startswith("import ") or s.startswith("from "):
            imports.append(line.rstrip())
    return "\n".join(imports)

def _defines_entry(code, entry_point):
    """
    判断模型输出是否已经是「完整函数定义」，而不是只有函数体。

    例如 entry_point = has_close_elements 时，若代码里出现
    `def has_close_elements(` 就认为是完整函数。
    """
    pattern = rf"(?m)^[ \t]*def[ \t]+{re.escape(entry_point)}[ \t]*\("
    return re.search(pattern, code) is not None

def build_full_code(prompt, code, test_code, entry_point, run_check=True):
    """
    拼装出可直接运行的脚本：实现 + 官方测试代码（+ 调用 check）。

    这里做了两层规范化，避免「重复 def」问题：
    - 如果 code 已经是完整函数（含 `def entry_point`）：
          用 code 作为实现，并从 prompt 补上 import（如 `from typing import List`）；
    - 如果 code 只是函数体：
          以 prompt（已含函数签名与 docstring）为骨架，把 code 拼在它后面。

    canonical_solution 也是函数体，因此会走第二个分支，行为与原来一致。
    """
    code = code.strip("\n")
    if _defines_entry(code, entry_point):
        imports = _prompt_imports(prompt)
        # 只补上 code 里还没出现的 import，避免重复 import
        missing = [ln for ln in imports.splitlines() if ln.strip() and ln.strip() not in code]
        impl = ("\n".join(missing) + "\n\n" + code) if missing else code
        full = f"{impl}\n\n{test_code}\n"
    else:
        full = f"{prompt}\n{code}\n\n{test_code}\n"

    if run_check:
        full += f"\ncheck({entry_point})\n"
    return full

# ================= 4. 计时模块（E=12 去极值平均） =================
def _write_temp(full_code, task_id):
    """
    把完整代码写入脚本目录下的临时 .py 文件，返回文件路径。
    放在脚本目录下，保证相对路径等行为和直接运行一致；文件名带任务号便于排查。
    """
    safe_name = re.sub(r"[^0-9A-Za-z_.-]", "_", str(task_id))
    fd, path = tempfile.mkstemp(prefix=f"temp_{safe_name}_", suffix=".py", dir=SCRIPT_DIR)
    os.close(fd)
    with open(path, "w", encoding="utf-8") as f:
        f.write(full_code)
    return path

def _cleanup(path):
    """删除临时文件，失败也不抛异常（Windows 下偶发占用）。"""
    try:
        os.remove(path)
    except OSError:
        pass

def trimmed_mean(times):
    """
    去极值平均：排序后去掉一个最大值和一个最小值，再对剩余求平均。
    这是组长定的统一计时口径（E=12 次去极值平均）。
    """
    if not times:
        return 0.0
    values = sorted(times)
    if len(values) >= 3:
        values = values[1:-1]
    return sum(values) / len(values)

def run_code_and_measure(full_code, task_id, run_times=TIMING_RUNS):
    """
    运行完整代码 E 次并返回 (是否通过, 错误信息, 去极值平均耗时, 全部耗时列表)。

    注意：这是「整题计时」，包含 Python 解释器启动开销，主要用作本组统一口径。
    单次出现非零返回码或超时，就认为该次失败并停止后续运行。
    """
    temp_file = _write_temp(full_code, task_id)
    times = []
    passed = False
    error_msg = ""
    try:
        for _ in range(run_times):
            start_time = time.perf_counter()
            try:
                result = subprocess.run(
                    [sys.executable, temp_file],
                    capture_output=True, text=True, timeout=TIMEOUT,
                )
            except subprocess.TimeoutExpired:
                passed = False
                error_msg = f"Timeout (超过{TIMEOUT}秒)"
                break
            end_time = time.perf_counter()

            if result.returncode == 0:
                passed = True
                times.append(end_time - start_time)
            else:
                passed = False
                error_msg = result.stderr or result.stdout
                break
    finally:
        _cleanup(temp_file)

    avg_time = trimmed_mean(times) if passed else 0.0
    return passed, error_msg, avg_time, times

def measure_canonical(prompt, canonical_solution, test_code, entry_point, task_id):
    """
    测量 canonical_solution 的执行时间，作为加速比的统一分母。
    返回格式与 run_code_and_measure 一致。
    """
    full_code = build_full_code(prompt, canonical_solution, test_code, entry_point)
    return run_code_and_measure(full_code, f"{task_id}__canonical")

# ---- 进程内计时（口径对照用，不参与主流程） ----
# 说明：整题计时的 subprocess 方式包含约 0.1s 的解释器启动开销；
# 这里的进程内计时只统计 check() 的执行时间，用于验证「启动开销是否淹没了真实差异」。
# 主流程仍使用 run_code_and_measure，是否切换需组长与王二锋统一决定。
_INPROC_INSTRUMENT = r'''

import time as _time
import json as _json

def _trimmed(_v):
    _v = sorted(_v)
    if len(_v) >= 3:
        _v = _v[1:-1]
    return sum(_v) / len(_v) if _v else 0.0

try:
    _times = []
    for _ in range(__RUNS__):
        _t0 = _time.perf_counter()
        check(__ENTRY__)
        _times.append(_time.perf_counter() - _t0)
    print("__INPROC_JSON__" + _json.dumps({"times": _times, "mean": _trimmed(_times)}))
except Exception as _e:
    print("__INPROC_ERR__" + repr(_e))
'''

def measure_inprocess(prompt, code, test_code, entry_point, task_id, run_times=TIMING_RUNS):
    """
    进程内计时：只计 check() 执行时间，扣除解释器启动开销。
    返回 (是否成功, 去极值平均耗时, 全部耗时列表, 错误信息)。
    """
    instrument = (
        _INPROC_INSTRUMENT
        .replace("__ENTRY__", entry_point)
        .replace("__RUNS__", str(run_times))
    )
    full_code = build_full_code(prompt, code, test_code, entry_point, run_check=False) + instrument
    temp_file = _write_temp(full_code, f"{task_id}__inproc")
    try:
        result = subprocess.run(
            [sys.executable, temp_file],
            capture_output=True, text=True, timeout=SLOWEST_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return False, 0.0, [], "Timeout"
    finally:
        _cleanup(temp_file)

    for line in (result.stdout or "").splitlines():
        if line.startswith("__INPROC_JSON__"):
            try:
                data = json.loads(line[len("__INPROC_JSON__"):])
                return True, data["mean"], data["times"], ""
            except json.JSONDecodeError:
                return False, 0.0, [], "JSON decode error"
        if line.startswith("__INPROC_ERR__"):
            return False, 0.0, [], line
    return False, 0.0, [], (result.stderr or "")[-500:]

# ================= 5. PerfCodeGen 反馈：argmax 最耗时测试 =================
# 思路：把 check() 里的每条顶层语句（通常是一条 assert）当成一个独立测试用例，
# 用 ast 拆出来，逐条计时，取耗时最大的那条作为「最耗时用例」。
_SLOWEST_INSTRUMENT = r'''

import ast as _ast
import time as _time
import json as _json
import inspect as _inspect
import textwrap as _textwrap

def _bench_check(_check, _candidate, _repeat):
    # 取出 check 函数的源码并解析成 AST
    _src = _textwrap.dedent(_inspect.getsource(_check))
    _tree = _ast.parse(_src)
    _fn = None
    for _n in _tree.body:
        if isinstance(_n, _ast.FunctionDef) and _n.name == _check.__name__:
            _fn = _n
            break
    if _fn is None:
        raise RuntimeError("check function not found")

    # 测试代码里 check(candidate) 的参数名（HumanEval 里是 candidate）
    _argname = _fn.args.args[0].arg
    # 用 check 的全局命名空间作为执行环境，并把 candidate 绑定到被测函数
    _base = dict(_check.__globals__)
    _base[_argname] = _candidate

    _results = []
    for _i, _node in enumerate(_fn.body):
        # 跳过文档字符串等纯常量表达式，以及 pass
        if isinstance(_node, _ast.Expr) and isinstance(getattr(_node, "value", None), _ast.Constant):
            continue
        if isinstance(_node, _ast.Pass):
            continue

        # 每条语句还原成源码并编译
        _snippet = _ast.unparse(_node)
        _code = compile(_snippet, "<slowest_test>", "exec")

        # 每条用例重复 _repeat 次，取最小值，降低系统抖动的影响
        _snapshot = dict(_base)
        _best = None
        _g = _snapshot
        for _ in range(_repeat):
            _g = dict(_snapshot)
            _t0 = _time.perf_counter()
            exec(_code, _g)
            _dt = _time.perf_counter() - _t0
            if _best is None or _dt < _best:
                _best = _dt
        # 把本条语句执行后的状态传给下一条（有些用例会定义变量）
        _base = _g
        _results.append({"index": _i, "time": _best, "snippet": _snippet[:300]})
    return _results

try:
    _res = _bench_check(check, __ENTRY__, __REPEAT__)
    print("__PERF_JSON__" + _json.dumps(_res))
except Exception as _e:
    print("__PERF_ERR__" + repr(_e))
'''

def slowest_test_feedback(prompt, code, test_code, entry_point, task_id):
    """
    对每道题的所有测试用例分别计时。

    返回逐条耗时列表，例如：
        [{"index": 0, "time": 1.2e-06, "snippet": "assert candidate(...) == ..."}, ...]
    失败（超时 / 解析失败）时返回 None，主流程会退化为「无反馈优化」。
    """
    instrument = (
        _SLOWEST_INSTRUMENT
        .replace("__ENTRY__", entry_point)
        .replace("__REPEAT__", str(SLOWEST_REPEAT))
    )
    full_code = build_full_code(prompt, code, test_code, entry_point, run_check=False) + instrument
    temp_file = _write_temp(full_code, f"{task_id}__slowest")
    try:
        result = subprocess.run(
            [sys.executable, temp_file],
            capture_output=True, text=True, timeout=SLOWEST_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return None
    finally:
        _cleanup(temp_file)

    for line in (result.stdout or "").splitlines():
        if line.startswith("__PERF_JSON__"):
            try:
                return json.loads(line[len("__PERF_JSON__"):])
            except json.JSONDecodeError:
                return None
    return None

def pick_slowest(per_test):
    """从逐测试耗时列表里 argmax 出最慢的一条；没有数据则返回 None。"""
    if not per_test:
        return None
    return max(per_test, key=lambda item: item.get("time", 0.0))

# 优化 prompt 的固定要求，措辞对齐官方 time_execution_feedback_with_testcase
_REGULAR_REQUIREMENT = (
    "Please make sure your refined solution is functionally equivalent with the original solution "
    "and do not change the input-output format and the name of the major components."
)
_TRIGGER = "Give your solution as follows. Wrap it with ```python```."

def build_perf_prompt(code, slowest):
    """
    构造 PerfCodeGen 的优化 prompt。

    对应官方 time_execution_feedback_with_testcase：
    - 先把当前正确解给模型看；
    - 如果拿到了最耗时用例，就把它作为 testcase 反馈给模型，要求针对性提速；
    - 否则退化为「普通性能优化」prompt。
    """
    if slowest:
        testcase = f"```python\n{slowest['snippet']}\n```"
        feedback = (
            "We tested your solution and found that the following test case costs the most time in execution.\n"
            f"{testcase}\n\n"
            "Could you please refine your solution according to the test case above so that it consumes "
            "less time in the execution?"
        )
    else:
        feedback = (
            "Based on the correctly generated solution, could you please refine it so that it consumes "
            "less time in the execution?"
        )
    return (
        "Good job! You generated the correct solution for the problem! Now let's step further and optimize "
        "the time performance of the solution.\n"
        "Here is your current solution:\n"
        f"```python\n{code}\n```\n\n"
        f"{feedback}\n"
        f"{_REGULAR_REQUIREMENT}\n"
        f"{_TRIGGER}\n"
    )

# ================= 6. 结果保存（CSV + 每题生成代码 JSON） =================
def save_artifacts(task_id, record):
    """
    把单题的生成/优化代码、耗时、最慢用例等信息保存成 JSON。

    作用：
    - 出问题时可以复查模型到底返回了什么；
    - 做 PPT「优化前 vs 优化后」小案例时可以直接取代码；
    - 避免只留一个 CSV、丢失原始生成过程。
    """
    os.makedirs(SOLUTIONS_DIR, exist_ok=True)
    safe_name = re.sub(r"[^0-9A-Za-z_.-]", "_", str(task_id))
    path = os.path.join(SOLUTIONS_DIR, f"{safe_name}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, indent=2)
    return path

def write_csv(csv_file, rows):
    """把全部结果一次性写入 CSV（先收集再写，避免中途读写冲突）。"""
    with open(csv_file, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "Task_ID", "Canonical_Time", "Baseline_Passed", "Baseline_Time",
            "Optimized_Passed", "Optimized_Time", "Final_Time", "Speedup",
            "Slowest_Test_Index", "Slowest_Test_Time",
        ])
        writer.writerows(rows)

# ================= 7. 主实验流程 =================
def load_tasks(dataset_file):
    """
    读取数据集中的题目。

    - TASK_IDS 不为 None 时，只保留题单里写死的这些题（保证可复现）；
    - 为 None 时退化为取前 TASKS_TO_RUN 题。
    """
    tasks = []
    with open(dataset_file, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                tasks.append(json.loads(line))

    if TASK_IDS is not None:
        wanted = set(TASK_IDS)
        tasks = [t for t in tasks if t["task_id"] in wanted]
    else:
        tasks = tasks[:TASKS_TO_RUN]
    return tasks

def _new_record(task_id):
    """初始化单题的结果记录（用于写入 solutions/<task>.json）。"""
    return {
        "task_id": task_id,
        "canonical_passed": None,
        "canonical_time": None,
        "baseline_raw": None,
        "baseline_code": None,
        "baseline_passed": None,
        "baseline_time": None,
        "slowest_test": None,
        "per_test": None,
        "perf_prompt": None,
        "optimized_raw": None,
        "optimized_code": None,
        "optimized_passed": None,
        "optimized_time": None,
        "final_source": None,
        "final_code": None,
        "final_time": None,
        "speedup": None,
    }

def main():
    """主流程：逐题执行 生成 -> 计时 -> 最耗时用例反馈 -> 优化 -> 回退 -> 保存。"""
    _get_client()  # 先检查 Key，没配就尽早报错
    tasks = load_tasks(DATASET_FILE)
    total = len(tasks)
    results_data = []

    print(f"开始读取数据集并运行实验（共 {total} 题）...")

    for count, data in enumerate(tasks, start=1):
        task_id = data["task_id"]
        prompt = data["prompt"]
        test_code = data["test"]
        entry_point = data["entry_point"]
        canonical = data.get("canonical_solution", "")

        record = _new_record(task_id)
        print(f"\n[{count}/{total}] 正在处理题目: {task_id}")

        # -------- 阶段零：canonical_solution 计时（统一加速比分母） --------
        canon_passed, canon_err, canon_time, _ = measure_canonical(
            prompt, canonical, test_code, entry_point, task_id
        )
        record["canonical_passed"] = canon_passed
        record["canonical_time"] = round(canon_time, 6)
        if not canon_passed:
            print(f"  ⚠️ canonical_solution 未通过测试，加速比记为 0。（{canon_err[:80]}）")
            canon_time = 0.0

        # -------- 阶段一：初始生成与正确性验证 --------
        # 明确要求模型输出「完整函数 + 代码块」，便于后续规范化与提取
        base_prompt = (
            f"{prompt}\n"
            "# 请在下面给出完整可运行的函数实现（保留函数名和签名），"
            "只输出代码，用 ```python 代码块包裹，不要输出任何解释文字。\n"
        )
        raw_response = call_llm(base_prompt)
        code = extract_code(raw_response)
        record["baseline_raw"] = raw_response
        record["baseline_code"] = code

        if not code.strip():
            print("  ❌ 模型返回为空或无法提取代码，跳过。")
            record["final_source"] = "none"
            save_artifacts(task_id, record)
            results_data.append([task_id, round(canon_time, 5), False, 0, False, 0, 0, 0, -1, 0])
            continue

        full_code = build_full_code(prompt, code, test_code, entry_point)
        base_passed, err, base_time, _ = run_code_and_measure(full_code, task_id)

        # 初次不正确时，让模型看报错修正一次
        if not base_passed:
            print("  ⚠️ 初次生成未通过测试，尝试让模型修正...")
            fix_prompt = (
                f"代码运行报错：\n{err}\n请分析原因并修改代码，确保通过测试。\n"
                f"题目：{prompt}\n有问题的代码：\n{code}\n"
                "请只输出修正后的完整代码，用 ```python 代码块包裹。"
            )
            fix_raw = call_llm(fix_prompt)
            fixed_code = extract_code(fix_raw)
            record["fix_raw"] = fix_raw
            record["fixed_code"] = fixed_code

            if fixed_code.strip():
                full_code = build_full_code(prompt, fixed_code, test_code, entry_point)
                base_passed, err, base_time, _ = run_code_and_measure(full_code, task_id)
                if base_passed:
                    code = fixed_code
                    record["baseline_code"] = code

            if not base_passed:
                print("  ❌ 模型无法修正代码，放弃该题。")
                record["baseline_passed"] = False
                record["final_source"] = "none"
                save_artifacts(task_id, record)
                results_data.append([task_id, round(canon_time, 5), False, 0, False, 0, 0, 0, -1, 0])
                continue

        record["baseline_passed"] = True
        record["baseline_time"] = round(base_time, 6)
        print(f"  ✅ 初始正确！耗时(去极值平均): {base_time:.6f}s")

        # 回退目标：始终保存「目前最快的正确解」
        best_time = base_time
        best_code = code
        final_source = "baseline"

        # -------- 阶段二：PerfCodeGen 反馈（argmax 最耗时测试） --------
        print("  正在分析最耗时测试用例...")
        per_test = slowest_test_feedback(prompt, code, test_code, entry_point, task_id)
        slowest = pick_slowest(per_test)
        record["per_test"] = per_test
        record["slowest_test"] = slowest
        if slowest:
            print(f"  最慢用例: test #{slowest['index']}，耗时 {slowest['time']:.6f}s")
        else:
            print("  ⚠️ 逐测试计时失败，改用无反馈优化。")

        # -------- 阶段三：优化 + 回退逻辑 --------
        print("  正在尝试性能优化...")
        perf_prompt = build_perf_prompt(code, slowest)
        record["perf_prompt"] = perf_prompt

        opt_raw = call_llm(perf_prompt)
        opt_code = extract_code(opt_raw)
        record["optimized_raw"] = opt_raw
        record["optimized_code"] = opt_code

        opt_passed = False
        opt_time = 0.0

        if not opt_code.strip():
            print("  ❌ 模型优化返回为空，回退到原代码。")
        else:
            opt_full_code = build_full_code(prompt, opt_code, test_code, entry_point)
            opt_passed, opt_err, opt_time, _ = run_code_and_measure(opt_full_code, task_id)

            if not opt_passed:
                # 优化后不通过 / 超时：回退到 baseline（最快正确解）
                print("  ❌ 优化后未通过测试/超时，回退到最快的正确解。")
            else:
                print(f"  优化后耗时(去极值平均): {opt_time:.6f}s")
                # 只有在「通过且更快」时才采用优化解
                if opt_time < best_time:
                    best_time = opt_time
                    best_code = opt_code
                    final_source = "optimized"

        record["optimized_passed"] = opt_passed
        record["optimized_time"] = round(opt_time, 6) if opt_time else 0.0

        # 最终结果：final_time 取最快正确解的时间，加速比统一除以 canonical
        final_time = best_time if best_time > 0 else 0.0
        speedup = (canon_time / final_time) if (canon_time > 0 and final_time > 0) else 0.0
        slowest_index = slowest["index"] if slowest else -1
        slowest_time = round(slowest["time"], 6) if slowest else 0

        record["final_source"] = final_source
        record["final_code"] = best_code
        record["final_time"] = round(final_time, 6)
        record["speedup"] = round(speedup, 4)
        save_artifacts(task_id, record)

        if final_source == "optimized":
            print(f"  🚀 采用优化后的代码。加速比(vs canonical): {speedup:.2f}x")
        else:
            print(f"  回退采用原代码。加速比(vs canonical): {speedup:.2f}x")

        # 写入 CSV 的一行（10 列，三组数据统一用这个 schema）
        results_data.append([
            task_id,
            round(canon_time, 5),
            True,
            round(base_time, 5),
            bool(opt_passed),
            round(opt_time, 5),
            round(final_time, 5),
            round(speedup, 2),
            slowest_index,
            slowest_time,
        ])

    # -------- 收尾：统一写 CSV --------
    write_csv(RESULT_CSV, results_data)
    print(f"\n🎉 实验完毕！数据已成功保存到 {RESULT_CSV} 文件中。")
    print(f"   每题生成/优化代码已保存到 {SOLUTIONS_DIR} 目录。")

if __name__ == "__main__":
    main()
