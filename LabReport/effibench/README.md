# 王二锋 · EffiLearner 风格 20 题交互式方法复现

本目录是王二锋负责部分。默认用 DeepSeek 生成初始代码和逐行反馈后的优化代码。先安装仓库根目录的 `requirements.txt`，在 `LabReport/.env` 配置 `DEEPSEEK_API_KEY`。默认模型为 `deepseek-flash`，请求温度为 0。

```powershell
python LabReport/effibench/run_effilearner.py --tasks 1143
python LabReport/effibench/run_effilearner.py --mode deepseek
```

DeepSeek 结果默认写入 `deepseek_results/`，记录候选代码、实际剖析、校验、计时和模型配置。原 `results/` 归档包含 Codex/GPT 会话生成的 20 对代码和测量结果，可用 `--mode replay` 离线重放。

这是一轮教学性方法复现：选定朴素基线、目的性题单、构造性能输入，不能当作原论文完整复现、模型盲测或与另一组跨模型/跨数据集性能排名。

## 最快跑法

从仓库根目录运行，需要 Python 3.10+（本次验证 3.12.14）。如果电脑没有 py 命令，将 py -3 换成实际 Python 可执行文件路径。

```powershell
# 1. 专项检查（约几秒）
py -3 LabReport/effibench/tests/test_effilearner.py

# 2. 单题完整重放：两个种子阶段、三版本正确性/12次计时/内存
py -3 LabReport/effibench/run_effilearner.py --mode replay --tasks 1143 --output LabReport/effibench/smoke_results

# 3. 20题完整重放，输出到新目录以保留归档结果
py -3 LabReport/effibench/run_effilearner.py --mode replay --output LabReport/effibench/replay_results

# 4. 重新产生逐行反馈（会刷新 feedback/）
py -3 LabReport/effibench/run_effilearner.py --mode profile
```

同目录的 `运行实验.cmd` 使用当前环境的 Python 和默认 DeepSeek 模式。按需传 `--tasks 1143` 做单题。每个 worker 默认超时 120 秒，失败会保留 error；耗时受电脑影响。

## 目录

| 路径 | 用途 |
|---|---|
| ../effilearner_feedback.py | line_feedback / profile_callable / render_feedback，可独立复用 |
| dataset_20.json | 从用户1000题文件原样抽出的20题，约4.2MB |
| manifest.json | 题号、分类、数据来源/hash、生成方式 |
| baseline/、optimized/ | 20份朴素初始代码、20份优化代码 |
| feedback/ | 实际剖析JSON、可复用prompt文本；文本不是API对话日志 |
| cases.py | 新增性能输入与验证输入的固定种子构造器 |
| worker.py | 测试、无追踪计时、单独峰值内存测量 |
| run_effilearner.py | 调度、超时、版本选择/回退、生成CSV |
| test_corrections.json、DATA_AUDIT.md | 两条错误样例的显式审计，不改原数据 |
| refinement_notes.json | 每题热点→修改解释 |
| tests/test_effilearner.py | 13项有针对性的测试 |
| results/*.json | 每题3版本结果、选择阶段及最终评测原始样本 |
| results/experiment_results_effilearner.csv | 正式20题结果，所有时间列单位秒 |
| results/settings.json | 本次环境和统一计时口径 |
| results/summary_stats.json | 从正式CSV计算的汇总 |
| results/figures/ | PNG、SVG结果图和实际浏览器案例截图 |
| results/case_study.html | 已运行结果的可视化展示页，可本地双击打开 |
| REPORT_王二锋.md | 详细实验报告、限制和答辩口径 |
| .gitignore | 忽略 .work、放行结果CSV；不需要改组长根文件 |

## 计时与Speedup

每个输入12次，去掉最大最小各1次，均值；3个输入的均值再取平均。参考、初始、优化全都使用12次；计时不含生成输入/复制/启动/剖析。选择版本与最终评测分开种子，但少数确定性构造可能相同。

`Speedup=Ref_Time/Final_Time`，参考解时间是分子。`Baseline_to_Optimized=Baseline_Time/Optimized_Time`。均是大于1才更快。

内存是 tracemalloc 的附加 Python 分配峰值，不是进程RSS、论文MU/TMU。profile 的逐行值用于定位，不能拿来做性能结论。

## 数据审计

原始345题两条小样例错误，连canonical也无法通过；保留raw_official，再按test_corrections.json的显式修正跑official。134题多解时对齐原断言的起点约定；追加真实绕圈校验。所有“20题通过”均指审计后测试。

## 复用反馈模块

```python
import sys
sys.path.insert(0, "LabReport")
from effilearner_feedback import line_feedback
source = open("LabReport/effibench/baseline/11.py", encoding="utf-8-sig").read()
print(line_feedback(source, "maxArea", ([1,8,6,2,5,4,8,3,7],), top_n=3))
```

cProfile只提供函数级统计；本模块用sys.settrace近似行归因，用tracemalloc补充Python分配估计。保留旧trace并在异常时恢复，支持同文件的嵌套helper。只执行已审阅的本地代码。

## 画图（可选）

现成 PNG/SVG 已归档。若需要重新画 SVG，单独安装 reportlab 后运行 plot_results.py；它是画图依赖，实验重放不需要它。PNG由SVG导出，不是伪造的执行截图；真正的页面截图文件单独标记。
