"""
PerfCodeGen 复现（ENAMEL 数据集版）

用 ENAMEL（ICLR 2025，github.com/q-rz/enamel）替代 HumanEval，核心改动：
1. 加速比分母从 HumanEval 的 canonical_solution 换成 ENAMEL 的 reference_solution（专家高效解）；
2. 测试用例从 HumanEval 的微秒级 assert 换成 ENAMEL 的 input_generator 生成的大输入，
   让「最耗时用例」反馈从噪声变成有意义的性能热点。

ENAMEL 每题字段（dataset/enamel.csv）：
- task_id          : 如 "HumanEval/0"
- prompt           : 题目（含 import + 函数签名 + docstring，无函数体）
- input_generator  : 函数源码，generate_input(size, lid, cid) 返回一组输入参数
- input_levels     : 4 个输入规模（空格分隔，如 "20 100 10000 15000"）
- reference_solution: 专家手写的高效函数体（无 def）
- checker          : 函数源码，__check(input, answer, output) 判对错
- entry_point      : 函数名

统一协议（与赵恩绅的 HumanEval 版一致）：
- E = 12 次计时，去最大最小取平均；
- 加速比 = reference_time / final_time（>1 表示比专家解还快）。

注意：本脚本不依赖 ENAMEL 的 pip 库（那个库要 Linux 的 signal/resource），
只用它的数据集 + datautils（输入生成器的辅助函数），跑自己的 subprocess 计时，Windows 可用。
"""

import base64
import csv
import json
import os
import pickle
import re
import subprocess
import sys
import tempfile
import time
import importlib.util
from openai import OpenAI

# ================= 1. 路径与统一协议 =================
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ENAMEL_DIR = os.path.join(SCRIPT_DIR, "enamel")
DATASET_FILE = os.path.join(ENAMEL_DIR, "enamel.csv")
RESULT_CSV = os.path.join(SCRIPT_DIR, "experiment_results_enamel.csv")
SOLUTIONS_DIR = os.path.join(SCRIPT_DIR, "solutions_enamel")

TIMING_RUNS = 12       # E=12：计时去极值平均（参考解用，快）
CAND_TIMING_RUNS = 1   # 候选解大输入计时：每个输入只跑 1 次（慢解单次可达数秒~数十秒）
TIMEOUT = 120          # 候选代码 subprocess 超时（秒），大输入下防死循环
SEED_BASE = 998244353  # ENAMEL 默认随机种子

# 两个输入档位：
#   lid=0 是 input_levels[0]（最小规模），用来判「功能正确性」；
#   lid=2 是 input_levels[2]（较大规模），用来测性能 / 找「最耗时用例」。
#   不用 lid=3（最大规模），因为 O(n^2) 的慢解在最大规模下可能要跑几十秒，计时太慢。
LID_CORRECT = 0
LID_PERF = 2
N_CORRECT = 3          # 正确性用几个用例
N_PERF = 3             # 性能 / 最慢用例用几个大输入

# 题单写死，保证可复现；按组长要求跑前 30 题
TASK_IDS = [f"HumanEval/{i}" for i in range(164)]

# ================= 2. 读取 .env 与 API 配置 =================
def _load_env():
    env_path = os.path.join(SCRIPT_DIR, ".env")
    if not os.path.exists(env_path):
        return
    with open(env_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

_load_env()

API_KEY = os.getenv("DEEPSEEK_API_KEY")
BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
MODEL_NAME = os.getenv("MODEL_NAME", "deepseek-coder")
TEMPERATURE = float(os.getenv("TEMPERATURE", "0"))

def _get_client():
    if not API_KEY:
        raise SystemExit(
            "[X] 未找到 DeepSeek API Key。请在 LabReport/.env 里写：DEEPSEEK_API_KEY=\"sk-你的key\""
        )
    return OpenAI(api_key=API_KEY, base_url=BASE_URL)

def call_llm(prompt):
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
            print(f"  [警告] API 调用失败，重试 ({attempt + 1}/3)... {e}")
            time.sleep(2)
    return ""

def extract_code(text):
    if not text:
        return ""
    match = re.search(r"```[ \t]*(?:python|py)?[ \t]*\r?\n?(.*?)```", text, re.DOTALL | re.IGNORECASE)
    return match.group(1) if match else text

# ================= 3. ENAMEL 数据加载与函数 exec =================
def _load_datautils():
    """加载 ENAMEL 的 datautils 模块，返回其命名空间。

    部分 input_generator 依赖其中的 helper（miller_rabin、rand_parens 等），
    datautils 内部 `import random, string`，所以它的命名空间里也有 random/string。
    """
    path = os.path.join(ENAMEL_DIR, "datautils.py")
    spec = importlib.util.spec_from_file_location("enamel_datautils", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return vars(mod)

DATAUTILS = _load_datautils()

def _make_scope():
    """构造 exec 命名空间：time + datautils 里的 random/string/helper。"""
    scope = {"time": time}
    scope.update(DATAUTILS)
    return scope

def load_problems():
    """读 enamel.csv，返回题单（dict 列表），并补上解析好的 input_levels。"""
    problems = []
    with open(DATASET_FILE, "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            row["input_levels"] = [int(x) for x in row["input_levels"].split()]
            problems.append(row)
    if TASK_IDS:
        wanted = set(TASK_IDS)
        problems = [p for p in problems if p["task_id"] in wanted]
    return problems

def exec_input_generator(problem):
    """exec prompt + input_generator，返回 scope（里面有 generate_input 函数）。"""
    scope = _make_scope()
    src = f"{problem['prompt']}\n{problem['input_generator']}"
    exec(src, scope)
    return scope

def generate_inputs(problem, scope, lid, n):
    """在指定规模档位 lid 下生成 n 个输入元组。"""
    size = problem["input_levels"][lid]
    gen = scope["generate_input"]
    inputs = []
    for cid in range(n):
        seed = SEED_BASE ^ (lid * 100 + cid)
        # 重新设置种子，保证每次运行生成同样的输入
        scope["random"].seed(seed)
        inputs.append(gen(size=size, lid=lid, cid=cid))
    return inputs

def trimmed_mean(values):
    if not values:
        return 0.0
    values = sorted(values)
    if len(values) >= 3:
        values = values[1:-1]
    return sum(values) / len(values)

def compute_reference(problem, inputs):
    """跑 reference_solution（专家解，可信、无超时风险），返回 (answers, times)。"""
    scope = _make_scope()
    src = f"{problem['prompt']}\n{problem['reference_solution']}"
    exec(src, scope)
    fn = scope[problem["entry_point"]]
    answers, times = [], []
    for inp in inputs:
        ts = []
        out = None
        for _ in range(TIMING_RUNS):
            t0 = time.perf_counter()
            out = fn(*inp)
            ts.append(time.perf_counter() - t0)
        answers.append(out)
        times.append(trimmed_mean(ts))
    return answers, times

# ================= 4. 候选代码执行（temp 文件 + subprocess，Windows 友好） =================
def _defines_entry(code, entry_point):
    return re.search(rf"(?m)^[ \t]*def[ \t]+{re.escape(entry_point)}[ \t]*\(", code) is not None

def build_solution(prompt, code, entry_point):
    """把候选代码规范化成「能定义 entry_point 的完整代码」。"""
    code = code.strip("\n")
    if _defines_entry(code, entry_point):
        # 完整函数：只补 prompt 里缺失的 import
        imports = []
        for line in prompt.splitlines():
            s = line.strip()
            if s.startswith("def ") or s.startswith("class "):
                break
            if s.startswith("import ") or s.startswith("from "):
                imports.append(line.rstrip())
        missing = [ln for ln in imports if ln.strip() and ln.strip() not in code]
        return ("\n".join(missing) + "\n\n" + code) if missing else code
    # 函数体：拼到 prompt（含签名/docstring）后面
    return f"{prompt}\n{code}"

_CAND_TEMPLATE = '''\
{solution}

{checker}

import time as _t
import json as _j
import pickle as _p
import base64 as _b

_inputs = _p.loads(_b.b64decode({inputs_b64!r}))
_answers = _p.loads(_b.b64decode({answers_b64!r}))
_reps = {n_reps}

_results = []
for _inp, _ans in zip(_inputs, _answers):
    _ok = True
    _out = None
    _times = []
    for _ in range(_reps):
        _t0 = _t.perf_counter()
        _out = {entry_point}(*_inp)
        _times.append(_t.perf_counter() - _t0)
    try:
        _ok = bool(__check(_inp, _ans, _out))
    except Exception:
        _ok = False
    _results.append({{"ok": _ok, "times": _times}})

print("__ENAMEL_RESULT__" + _j.dumps(_results))
'''

def run_candidate(problem, code, inputs, answers, n_reps):
    """运行候选代码，对每个输入计时 + 判对错，返回 [{ok, times}, ...]。

    失败（超时/报错）返回 None。
    """
    solution = build_solution(problem["prompt"], code, problem["entry_point"])
    # 输入/答案可能包含 set、tuple 等 JSON 不支持的对象，改用 pickle+base64 传递
    inputs_b64 = base64.b64encode(pickle.dumps(inputs)).decode("ascii")
    answers_b64 = base64.b64encode(pickle.dumps(answers)).decode("ascii")
    script = _CAND_TEMPLATE.format(
        solution=solution,
        checker=problem["checker"],
        inputs_b64=inputs_b64,
        answers_b64=answers_b64,
        n_reps=n_reps,
        entry_point=problem["entry_point"],
    )
    fd, path = tempfile.mkstemp(prefix="enamel_cand_", suffix=".py", dir=SCRIPT_DIR)
    os.close(fd)
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(script)
        result = subprocess.run(
            [sys.executable, path], capture_output=True, text=True, timeout=TIMEOUT
        )
    except subprocess.TimeoutExpired:
        return None
    finally:
        try:
            os.remove(path)
        except OSError:
            pass

    for line in (result.stdout or "").splitlines():
        if line.startswith("__ENAMEL_RESULT__"):
            try:
                return json.loads(line[len("__ENAMEL_RESULT__"):])
            except json.JSONDecodeError:
                return None
    return None

# ================= 5. PerfCodeGen 优化 prompt =================
def build_generic_prompt(code):
    """rd0：无反馈的通用性能优化 prompt（对齐官方 PerfCodeGen 性能阶段第一步）。"""
    return (
        "Good job! You generated the correct solution. Now let's optimize its time performance.\n"
        f"Here is your current solution:\n```python\n{code}\n```\n\n"
        "Could you please refine it so that it consumes less time in execution? "
        "Make sure it is functionally equivalent and keeps the same function name and "
        "input-output format. Wrap it with ```python```.\n"
    )

def build_perf_prompt(code, slowest_input):
    """把「最耗时的大输入」作为热点反馈给模型，措辞对齐 PerfCodeGen。"""
    if slowest_input is not None:
        feedback = (
            "We tested your solution and found that the following input costs the most time in execution:\n"
            f"```python\n{repr(slowest_input)}\n```\n\n"
            "Could you please refine your solution so that it consumes less time on inputs like this?"
        )
    else:
        feedback = "Could you please refine your solution so that it consumes less time in execution?"
    return (
        "Good job! You generated the correct solution. Now let's optimize its time performance.\n"
        f"Here is your current solution:\n```python\n{code}\n```\n\n"
        f"{feedback}\n"
        "Please make sure the refined solution is functionally equivalent and keeps the same "
        "input-output format and function name. Wrap it with ```python```.\n"
    )

# ================= 6. 主流程 =================
def save_artifacts(task_id, record):
    os.makedirs(SOLUTIONS_DIR, exist_ok=True)
    safe = re.sub(r"[^0-9A-Za-z_.-]", "_", str(task_id))
    with open(os.path.join(SOLUTIONS_DIR, f"{safe}.json"), "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, indent=2, default=str)

def main():
    _get_client()  # 先检查 key
    problems = load_problems()
    total = len(problems)
    rows = []

    print(f"开始运行 ENAMEL 复现（共 {total} 题）...")

    for count, problem in enumerate(problems, start=1):
        task_id = problem["task_id"]
        entry_point = problem["entry_point"]
        prompt = problem["prompt"]
        print(f"\n[{count}/{total}] {task_id}")

        record = {"task_id": task_id}

        # ---- 生成测试输入（小输入判正确，大输入测性能）----
        try:
            scope = exec_input_generator(problem)
        except Exception as e:
            print(f"  [X] input_generator exec 失败：{e}，跳过")
            rows.append([task_id, 0, False, 0, False, 0, 0, 0, ""])
            continue

        correct_inputs = generate_inputs(problem, scope, LID_CORRECT, N_CORRECT)
        perf_inputs = generate_inputs(problem, scope, LID_PERF, N_PERF)
        record["correct_inputs"] = correct_inputs
        record["perf_inputs"] = perf_inputs

        # ---- 参考解：算答案 + 参考耗时（加速比分母）----
        try:
            ref_answers, ref_times = compute_reference(problem, perf_inputs)
        except Exception as e:
            print(f"  [X] reference_solution 运行失败：{e}，跳过")
            rows.append([task_id, 0, False, 0, False, 0, 0, 0, ""])
            continue
        ref_time = trimmed_mean(ref_times)
        record["ref_time"] = round(ref_time, 6)
        print(f"  参考解（专家）耗时：{ref_time:.6f}s")

        # 正确性判定的答案（小输入）
        correct_answers, _ = compute_reference(problem, correct_inputs)

        # ---- 阶段一：生成初始解 + 正确性验证 ----
        base_prompt = (
            f"{prompt}\n"
            "# 请补全这个函数（保留函数名和签名），只输出代码，用 ```python 代码块包裹，不要解释。\n"
        )
        code = extract_code(call_llm(base_prompt))
        record["baseline_code"] = code

        if not code.strip():
            print("  [X] 模型返回为空，跳过")
            rows.append([task_id, round(ref_time, 5), False, 0, False, 0, 0, 0, ""])
            save_artifacts(task_id, record)
            continue

        base_res = run_candidate(problem, code, correct_inputs, correct_answers, n_reps=1)
        if base_res is None:
            base_res = run_candidate(problem, code, correct_inputs, correct_answers, n_reps=1)
        base_passed = bool(base_res) and all(r["ok"] for r in base_res)

        # 不通过则让模型修正一次
        if not base_passed:
            print("  [!] 初次未通过，尝试修正...")
            fix_prompt = (
                f"下面这段代码没有通过测试，请分析原因并修改，确保功能正确。\n"
                f"题目：{prompt}\n有问题的代码：\n{code}\n"
                "只输出修正后的完整代码，用 ```python 代码块包裹。"
            )
            fixed = extract_code(call_llm(fix_prompt))
            if fixed.strip():
                fixed_res = run_candidate(problem, fixed, correct_inputs, correct_answers, n_reps=1)
                if fixed_res is not None and all(r["ok"] for r in fixed_res):
                    code = fixed
                    base_passed = True
            if not base_passed:
                print("  [X] 无法修正，放弃该题")
                rows.append([task_id, round(ref_time, 5), False, 0, False, 0, 0, 0, ""])
                save_artifacts(task_id, record)
                continue

        # 初始解在大输入上的耗时
        base_perf = run_candidate(problem, code, perf_inputs, ref_answers, n_reps=CAND_TIMING_RUNS)
        if base_perf is None:
            base_time = float(TIMEOUT)  # 超时，视为极慢
        else:
            base_time = trimmed_mean([min(r["times"]) for r in base_perf])
        record["baseline_time"] = round(base_time, 6)
        print(f"  [OK] 初始正确！大输入耗时：{base_time:.6f}s")

        best_time = base_time
        best_code = code
        final_source = "baseline"

        # ---- 阶段二 rd0：通用性能优化（无反馈，对齐官方第一步）----
        current_code = code
        current_perf = base_perf
        print("  [rd0] 通用优化（无反馈）...")
        rd0_code = extract_code(call_llm(build_generic_prompt(code)))
        record["rd0_code"] = rd0_code
        if rd0_code.strip():
            rd0_correct = run_candidate(problem, rd0_code, correct_inputs, correct_answers, n_reps=1)
            if rd0_correct is not None and all(r["ok"] for r in rd0_correct):
                rd0_perf = run_candidate(problem, rd0_code, perf_inputs, ref_answers, n_reps=CAND_TIMING_RUNS)
                if rd0_perf is not None:
                    rd0_time = trimmed_mean([min(r["times"]) for r in rd0_perf])
                    record["rd0_time"] = round(rd0_time, 6)
                    print(f"  rd0 优化后耗时：{rd0_time:.6f}s")
                    current_code = rd0_code
                    current_perf = rd0_perf
                    if rd0_time < best_time:
                        best_time = rd0_time
                        best_code = rd0_code
                        final_source = "rd0"
                else:
                    print("  rd0 优化后在大输入上超时，跳过")
            else:
                print("  rd0 优化后未通过测试，跳过")
        else:
            print("  rd0 返回为空，跳过")

        # ---- 阶段三 rd1：找最耗时大输入 + 带反馈优化 + 回退 ----
        slowest_input = None
        slowest_time = 0.0
        if current_perf:
            idx = max(range(len(current_perf)), key=lambda i: min(current_perf[i]["times"]))
            slowest_input = perf_inputs[idx]
            slowest_time = min(current_perf[idx]["times"])
            record["slowest_input"] = slowest_input
            print(f"  最耗时输入：{repr(slowest_input)[:80]}... 耗时 {slowest_time:.6f}s")

        print("  [rd1] 带最耗时输入反馈优化...")
        opt_code = extract_code(call_llm(build_perf_prompt(current_code, slowest_input)))
        record["optimized_code"] = opt_code

        opt_passed = False
        if opt_code.strip():
            opt_correct = run_candidate(problem, opt_code, correct_inputs, correct_answers, n_reps=1)
            if opt_correct is not None and all(r["ok"] for r in opt_correct):
                opt_perf = run_candidate(problem, opt_code, perf_inputs, ref_answers, n_reps=CAND_TIMING_RUNS)
                if opt_perf is not None:
                    opt_time = trimmed_mean([min(r["times"]) for r in opt_perf])
                    record["optimized_time"] = round(opt_time, 6)
                    opt_passed = True
                    print(f"  优化后耗时：{opt_time:.6f}s")
                    # 只有通过且更快时才采用优化解
                    if opt_time < best_time:
                        best_time = opt_time
                        best_code = opt_code
                        final_source = "optimized"
                else:
                    print("  [X] 优化后在大输入上超时，回退到当前最优解")
            else:
                print("  [X] 优化后未通过测试，回退到当前最优解")
        else:
            print("  [X] 优化返回为空，回退到当前最优解")

        final_time = best_time if best_time > 0 else 0.0
        speedup = round(ref_time / final_time, 6) if (ref_time > 0 and final_time > 0) else 0.0
        record["final_source"] = final_source
        record["final_time"] = round(final_time, 6)
        record["speedup"] = speedup
        save_artifacts(task_id, record)

        if speedup >= 1:
            sp_note = f"比专家解快 {speedup:.2f}x"
        elif speedup > 0:
            sp_note = f"比专家解慢 {1/speedup:.0f}x"
        else:
            sp_note = "太慢，无法比较"
        src_label = {"baseline": "初始解", "rd0": "rd0 优化解", "optimized": "rd1 优化解"}.get(final_source, final_source)
        print(f"  采用 {src_label}，{sp_note}")
        rows.append([
            task_id, round(ref_time, 5), True, round(base_time, 5),
            opt_passed, round(record.get("optimized_time", 0), 5),
            round(final_time, 5), speedup, repr(slowest_input)[:100],
        ])

    # ---- 写 CSV ----
    with open(RESULT_CSV, "w", newline="", encoding="utf-8") as f:
        import csv as _csv
        w = _csv.writer(f)
        w.writerow([
            "Task_ID", "Ref_Time", "Baseline_Passed", "Baseline_Time",
            "Optimized_Passed", "Optimized_Time", "Final_Time", "Speedup", "Slowest_Input",
        ])
        w.writerows(rows)

    print(f"\n[完成] 完成！结果保存在 {RESULT_CSV}，每题详情在 {SOLUTIONS_DIR}")

if __name__ == "__main__":
    main()
