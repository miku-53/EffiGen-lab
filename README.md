# EffiGen-lab · 代码运行效率提升（PerfCodeGen vs EffiLearner）

方向：代码运行效率提升 —— 在保持功能正确的前提下，降低程序运行时间或内存占用。

- **主选论文**：PerfCodeGen（FORGE 2025）—— 先修正功能正确性，再用执行反馈改进运行效率。
- **对照基线**：EffiLearner（NeurIPS 2024）—— 把时间和内存剖析信息反馈给模型，自优化。
- **PerfCodeGen 优化**比较输入规模和最慢输入反馈对生成结果的影响。
- **EffiLearner 优化**在逐行反馈中加入实测资源数据生成新改稿，并比较候选采纳规则的时间与内存取舍。

完整数据、配图和讲解统一从[两组优化与实验结果](LabReport/optimization/汇报/两组优化与实验结果.md)查看。

---

## 一、项目结构

```
EffiGen-lab/
├── 2412.03578v1.pdf          # PerfCodeGen 论文
├── 2405.15189v4.pdf          # EffiLearner 论文
├── requirements.txt          # 依赖（openai）
├── LabReport/
│   ├── run_experiment_enamel.py     # PerfCodeGen 复现（ENAMEL 数据集）
│   ├── experiment_results_enamel.csv # PerfCodeGen 164 题结果
│   ├── enamel/                       # ENAMEL 数据集（164 题）
│   ├── effilearner_feedback.py       # EffiLearner 逐行反馈模块（可复用）
│   ├── effibench/                    # EffiLearner 复现（DeepSeek 300 题与历史归档）
│   │   ├── dataset_300.json          # 筛选后的 EffiBench 300 题
│   │   ├── run_deepseek_300.py       # DeepSeek 生成、反馈、评测
│   │   ├── run_effilearner.py        # 运行/重放脚本（无需 API）
│   │   ├── baseline/  optimized/  feedback/  results/   # 初始解/优化解/反馈/结果
│   │   └── REPORT_王二锋.md          # 详细实验报告
│   └── optimization/                 # 两组优化与对照实验
│       ├── run_comparison.py         # PerfCodeGen 大小输入反馈
│       ├── run_enamel_60.py          # PerfCodeGen 最慢输入反馈
│       ├── run_effilearner_generation.py  # EffiLearner 生成优化
│       ├── compare_selection.py     # EffiLearner 离线选优
│       └── 汇报/                     # 主报告、图表和逐题 CSV
└── HumanEval.jsonl/  sanitized-mbpp.json   # 数据集
```

---

## 二、环境准备

```powershell
# 1. 建虚拟环境
python -m venv venv

# 2. 装依赖
.\venv\Scripts\python.exe -m pip install -r requirements.txt

# 3. 配置 API Key（只有跑 PerfCodeGen / 优化 / EffiLearner生成需要；EffiLearner 重放不需要）
#    复制 LabReport\.env.example 为 LabReport\.env，填入真实 key。
#
#    支持任意 OpenAI 兼容 API（DeepSeek / OpenAI / Kimi / Qwen / GLM 等），
#    只需改 .env 里的 BASE_URL 和 MODEL_NAME，代码不用动。
#    详见 LabReport\.env.example（里面列好了五家 API 的现成配置）。
```

> 注意：用 `venv\Scripts\python.exe`，不要用系统 `python`（openai 装在 venv 里）。

---

## 三、复现与优化运行

### 1. PerfCodeGen 复现（ENAMEL 164 题）—— 赵恩绅

用 ENAMEL 数据集（HumanEval 精选 + 专家高效参考解 + 大输入生成器）复现 PerfCodeGen：
正确性修正 → rd0 通用优化 → argmax 最慢大输入反馈 → rd1 带反馈优化 → 回退最快正确解。

```powershell
.\venv\Scripts\python.exe LabReport\run_experiment_enamel.py
```

- 需要 DeepSeek API Key（`.env`）。
- 结果：`LabReport/experiment_results_enamel.csv`（164 题）、`solutions_enamel/`（每题 JSON，本地生成不入库）。
- 计时：E=12 去极值平均；`Speedup = Ref_Time / Final_Time`（>1 表示比专家解快）。

### 2. EffiLearner 复现 —— 王二锋

**DeepSeek 300 题**。填写 `LabReport/.env` 后运行以下入口。输出保存在 `LabReport/effibench/deepseek_300_results/`，中断后用同一命令加 `--resume`。

```powershell
.\venv\Scripts\python.exe -u LabReport\effibench\run_deepseek_300.py
```

[筛选与运行口径](LabReport/effibench/README.md)

- 300 题有 255 题通过、28 题初始解失败、17 题官方参考解失败。[完整 CSV](LabReport/optimization/汇报/EffiLearner_原复现300题.csv)

**历史 20 题归档**

在 EffiBench 的 20 题（贪心 7 + 动态规划 7 + 双指针/滑窗 6）上跑一轮「初始解 → 逐行剖析 → 优化 → 正确性验证 → 时间/内存评测」。

**重放归档结果（不调用任何模型/API，几秒~几分钟）：**

```powershell
# 专项检查（约几秒）
py -3 LabReport/effibench/tests/test_effilearner.py

# 单题重放
py -3 LabReport/effibench/run_effilearner.py --tasks 1143 --output LabReport/effibench/smoke_results

# 20 题完整重放（输出到新目录，保留归档结果）
py -3 LabReport/effibench/run_effilearner.py --mode replay --output LabReport/effibench/replay_results
```

- **不需要 API Key**。重放的是归档的初始/优化代码与评测，不重新生成模型回答。
- 结果：`LabReport/effibench/results/experiment_results_effilearner.csv`（20 题）、`results/summary_stats.json`、`results/figures/`。
- 计时：每个输入 12 次去极值平均；`Baseline_to_Optimized = Baseline_Time / Optimized_Time`（>1 更快）。

> 说明：20 题历史归档是一轮「教学性、交互式方法复现」，初始解为有意构造的朴素实现，优化代码由会话读取剖析热点后生成，不是模型盲测、不是原论文完整多轮/全量复现。详见 `effibench/REPORT_王二锋.md`。

### 3. PerfCodeGen 输入反馈优化 · 杜宇桁

对比「小输入反馈 vs 大输入反馈」哪种更能让 PerfCodeGen 把代码变快（30 题）。

```powershell
# 正式运行（HumanEval/0–29，需 DeepSeek API）
.\venv\Scripts\python.exe -u LabReport\optimization\run_comparison.py

# 离线演示（不调用 API，验证本地流程）
.\venv\Scripts\python.exe -u LabReport\optimization\run_comparison.py --demo
```

- 需要 DeepSeek API Key（`.env`）。
- 结果：`LabReport/optimization/results/summary.md`（对照表与结论）、`results/results.csv`。

60 题实验比较通用改写和最慢大输入反馈。利用归档复用原 30 题的候选，新增 30 题用同一流程生成，再用独立输入评测。

~~~powershell
.\venv\Scripts\python.exe -u LabReport\optimization\run_enamel_60.py
~~~

### 4. EffiLearner 生成优化与版本选择

生成优化在逐行反馈之外提供实测耗时、Python 分配峰值及改善目标。新旧两份改稿用同一套用例重新测试。以下命令检查归档并从提交的检查点继续，续跑会调用 DeepSeek。

~~~powershell
.\venv\Scripts\python.exe -u LabReport\optimization\run_effilearner_generation.py --check
.\venv\Scripts\python.exe -u LabReport\optimization\run_effilearner_generation.py --resume
~~~

如需另开一个指定题目的试跑，传入 --tasks 2500 1818 2206，结果会写入独立子目录。版本选择对照使用原复现已经保存的选择集和独立评测集数据。

~~~powershell
.\venv\Scripts\python.exe LabReport\optimization\compare_selection.py
~~~

[生成优化运行说明](LabReport/optimization/EffiLearner_生成优化运行说明.md) · [100 题阶段分析](LabReport/optimization/汇报/EffiLearner_生成优化100题分析.md)

---

## 四、结果概览

| 部分 | 结果 |
|---|---|
| PerfCodeGen（ENAMEL 164 题） | 158/164 通过；加速比中位 0.74；约 13% 题超专家 ≥10% |
| EffiLearner（EffiBench 300 题） | 255/300 通过；最终解相对初始解加速中位 1.21×；相对官方参考解中位 1.46× |
| PerfCodeGen 大小输入反馈（30 题） | 大输入评测中，大输入反馈有 23 题提速至少 5%，小输入反馈有 21 题。同题直接比较的中位耗时比为 1.000× |
| PerfCodeGen 最慢输入反馈（60 题） | 58 题可配对，反馈胜 18 题，通用改写胜 9 题，31 题差异小于 5%。中位耗时比为 1.000× |
| EffiLearner 生成优化（已测 100/255 题） | 新旧改稿分别通过 99 和 96 题。95 个有效配对中，新改稿胜 42 题、原改稿胜 35 题、18 题差异小于 5%。中位耗时比为 1.025× |
| EffiLearner 离线版本选择（255 道有效题） | 兼顾内存后，提速但更占内存的题从 37 道降到 1 道，中位加速比从 1.214× 降到 1.096× |

> 以上数值只对应本次题单、模型与计时条件，见各 `results/` 文件。

---

## 五、重要口径与差异说明

1. **模型**：PerfCodeGen、EffiLearner（300 题）和优化三个部分统一使用 DeepSeek。仓库另保留一份 20 题历史归档（来自 Codex/GPT 会话），仅用于离线重放，不参与上面的结果概览。
2. **数据集**：PerfCodeGen 用 ENAMEL（164 题）。EffiLearner API 入口使用筛选后的 EffiBench 300 题，离线重放使用历史 20 题。
3. **数据审计**：EffiBench 原始数据中约 14.5% 的题官方参考解无法通过官方测试（200 题抽样：171 通过/27 失败/2 异常），复现中已记录，不改原始数据。
4. **随机性**：LLM 生成结果不保证逐位复现；重放归档代码时不涉及模型。
5. **指标口径**。每项实验按自己的比较基准计算比值。复现结果注明相对初稿或参考解，新增改稿对照用原改稿耗时除以新改稿耗时。内存指标为 Python 分配峰值。

---

## 六、负责人

- 王旭川：论文理解 + 汇报 + 验收
- 赵恩绅：PerfCodeGen 复现（ENAMEL）
- 王二锋：EffiLearner 复现（EffiBench）+ 数据审计
- 杜宇桁：跨输入规模优化
- 黄博东：PPT 制作
