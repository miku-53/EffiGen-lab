"""EffiLearner 复现 · DeepSeek API 生成版（可复现）。

把原来"GPT 会话手动写 baseline/optimized"换成可复现的 API 流水线：
  生成初始解 -> 轻量正确性检查 -> 逐行剖析反馈 -> 生成优化解 -> 保存。

跑完本脚本后，再用 `run_effilearner.py --mode replay` 做完整评测（正确性/计时/内存/CSV）。
"""
from __future__ import annotations
import ast, json, os, re, sys, time
from pathlib import Path
from openai import OpenAI

BASE = Path(__file__).resolve().parent
DATASET = BASE / 'dataset_20.json'           # cases.py 目前只支持这 20 题；跑 200 题需扩展 cases.py
BASELINE_DIR = BASE / 'baseline'
OPTIMIZED_DIR = BASE / 'optimized'
FEEDBACK_DIR = BASE / 'feedback'
BASELINE_DIR.mkdir(exist_ok=True)
OPTIMIZED_DIR.mkdir(exist_ok=True)
FEEDBACK_DIR.mkdir(exist_ok=True)

# ===== DeepSeek 配置（复用 LabReport/.env）=====
def _load_env():
    env = BASE.parent / '.env'
    if not env.exists():
        return
    for line in env.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        k, _, v = line.partition('=')
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

_load_env()
API_KEY = os.getenv('DEEPSEEK_API_KEY')
BASE_URL = os.getenv('DEEPSEEK_BASE_URL', 'https://api.deepseek.com')
MODEL_NAME = os.getenv('MODEL_NAME', 'deepseek-flash')
if not API_KEY:
    raise SystemExit('请在 LabReport/.env 配置 DEEPSEEK_API_KEY')

def call_llm(prompt: str) -> str:
    client = OpenAI(api_key=API_KEY, base_url=BASE_URL)
    for attempt in range(3):
        try:
            r = client.chat.completions.create(
                model=MODEL_NAME,
                messages=[{'role': 'user', 'content': prompt}],
                temperature=0,
            )
            return r.choices[0].message.content or ''
        except Exception as e:
            print(f'  [重试 {attempt+1}/3] {e}', flush=True)
            time.sleep(2)
    return ''

def extract_code(text: str) -> str:
    """从模型回复里提取完整 Solution 类代码块。"""
    if not text:
        return ''
    m = re.search(r'```[ \t]*(?:python|py)?[ \t]*\r?\n?(.*?)```', text, re.DOTALL | re.IGNORECASE)
    return (m.group(1) if m else text).strip()

def method_name(canonical_solution: str) -> str:
    """从 canonical_solution 里取 Solution 类的方法名。"""
    for n in ast.walk(ast.parse(canonical_solution)):
        if isinstance(n, ast.FunctionDef):
            return n.name
    raise ValueError('canonical_solution 中未找到方法')

def light_verify(code: str, task: dict) -> tuple[bool, str]:
    """轻量正确性检查：只跑 small_test_cases（简单 assert），不对接大用例。"""
    ns = {}
    exec('from typing import *\nfrom math import *\nfrom itertools import *\nfrom collections import *\nfrom functools import *\nfrom bisect import *\nimport random\nimport math', ns)
    try:
        exec(compile(code, f'<baseline {task["problem_idx"]}>', 'exec'), ns)
    except Exception as e:
        return False, f'exec 失败: {type(e).__name__}: {e}'
    try:
        check_ns = dict(ns)
        check_ns['solution'] = check_ns['Solution']()
        exec(compile(task['small_test_cases'], '<small>', 'exec'), check_ns)
        return True, ''
    except Exception as e:
        return False, f'small_test_cases 失败: {type(e).__name__}: {e}'

def build_base_prompt(task: dict) -> str:
    return (
        f"{task['markdown_description']}\n\n"
        "请写一个完整的 Python 类 `Solution`，方法签名与下面示例一致。\n\n"
        "下面是一些示例测试（用于理解接口，不是全部）：\n"
        f"```python\n{task['small_test_cases']}\n```\n\n"
        "只输出代码，用 ```python 代码块包裹，不要解释。"
    )

def build_opt_prompt(task: dict, code: str, feedback: str) -> str:
    return (
        f"{task['markdown_description']}\n\n"
        f"当前代码：\n```python\n{code}\n```\n\n"
        f"逐行剖析反馈：\n{feedback}\n\n"
        "请在不改变功能的前提下优化时间/内存。保持 `Solution` 类和原方法名不变。"
        "只输出完整代码，用 ```python 代码块包裹。"
    )

def main():
    tasks = json.loads(DATASET.read_text(encoding='utf-8'))
    total = len(tasks)
    print(f'开始生成（{total} 题，模型 {MODEL_NAME}）...', flush=True)
    for i, task in enumerate(tasks, start=1):
        idx = task['problem_idx']
        print(f'[{i}/{total}] #{idx} {task["task_name"]}', flush=True)

        # 1) 生成初始解
        base_code = extract_code(call_llm(build_base_prompt(task)))
        if not base_code or 'class Solution' not in base_code:
            print('  初始解生成失败，跳过', flush=True)
            continue
        ok, err = light_verify(base_code, task)
        if not ok:
            print(f'  初始解不正确（{err}），跳过优化', flush=True)
            (BASELINE_DIR / f'{idx}.py').write_text(base_code, encoding='utf-8')
            continue
        (BASELINE_DIR / f'{idx}.py').write_text(base_code, encoding='utf-8')

        # 2) 逐行剖析反馈（复用王二锋的模块）
        sys.path.insert(0, str(BASE.parent))
        from effilearner_feedback import line_feedback
        from cases import make_case
        method = method_name(task['canonical_solution'])
        try:
            args = make_case(idx, 20261128, 'profile')
            feedback = line_feedback(base_code, method, args, top_n=3)
        except Exception as e:
            feedback = f'(剖析失败，跳过反馈: {e})'
        (FEEDBACK_DIR / f'{idx}.txt').write_text(feedback, encoding='utf-8')

        # 3) 生成优化解
        opt_code = extract_code(call_llm(build_opt_prompt(task, base_code, feedback)))
        if not opt_code or 'class Solution' not in opt_code:
            print('  优化解生成失败，回退到初始解', flush=True)
            opt_code = base_code
        (OPTIMIZED_DIR / f'{idx}.py').write_text(opt_code, encoding='utf-8')
        print('  完成', flush=True)
    print('生成完毕。下一步运行：run_effilearner.py --mode replay', flush=True)

if __name__ == '__main__':
    main()
