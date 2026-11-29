# PerfCodeGen 与 EffiLearner DeepSeek 复现优化报告

2026 年 11 月 29 日

两组统一使用 DeepSeek API，实跑模型为 `deepseek-flash`，请求参数为 `temperature=0`。本轮各完成一道题的真实 API 链路验证，另对 EffiBench 200 道题的参考解原始测试做了完整复查。两组使用各自的数据集，结果用于验证各自流程和观察单题表现。

## 赵恩绅 PerfCodeGen

- 参考解和候选解使用相同的进程内计时方法。每个用例预热后计时 12 轮，去掉最快和最慢各一轮，再对用例结果取平均。计时区间排除了进程启动、参数复制和正确性检查。
- 候选解必须通过 ENAMEL checker 的小输入和大输入校验才参与最终选择。超时或错误不记为真实耗时，流程在通过验证的候选中保留最快解。
- 最慢用例反馈增加参数类型和实际长度，并提供截短预览。模型仍按无反馈优化和有反馈优化两轮运行。新增单题参数和独立结果目录，方便调试与复跑。

**实测 HumanEval/27 `flip_case`**

| 版本 | 大输入平均耗时 |
| --- | ---: |
| 专家参考解 | 313.24 μs |
| DeepSeek 初始解 | 324.95 μs |
| 无反馈优化 `rd0` | 308.55 μs |
| 最慢用例反馈优化 `rd1` | 15.78 μs |

初始解和优化解均通过本次 ENAMEL 测试，最终采用 `rd1`。候选对 ASCII 输入使用字节转换表，遇到非 ASCII 时回退到 `str.swapcase()`。本次评测的最终解时间约是初始解的 1/20.59，专家解时间与最终解时间之比约为 19.85。这个结果反映本次 ENAMEL 输入的表现。

## 王二锋 EffiLearner

- 新增真实 API 链路。DeepSeek 生成初始解，通过正确性检查后采集逐行耗时和 Python 分配反馈，再把实际反馈交给同一个模型生成优化解。
- 复用现有的官方测试、留出验证、性能用例、E=12 计时和峰值内存逻辑。候选选择与最终性能评测使用分开的随机种子。优化候选报错或较慢时保留通过验证的初始解。
- 支持从 200 题数据包读取原 20 道带专用性能用例的任务。旧的 GPT 归档可用 `--mode replay` 重放，DeepSeek 结果单独保存。

**实测 EffiBench 121 `Best Time to Buy and Sell Stock`**

| 版本 | 留出评测平均耗时 | Python 分配峰值 |
| --- | ---: | ---: |
| 专家参考解 | 103.96 μs | — |
| DeepSeek 初始解 | 52.77 μs | 136 B |
| DeepSeek 反馈优化解 | 55.79 μs | 144 B |

三份代码均通过本次测试。反馈后的代码调整了迭代和利润计算，选择用例与留出评测中都比初始解慢，留出评测约慢 5.7%。最终回退到初始解，说明正确性通过后仍需实测筛选。分配峰值是 `tracemalloc` 测得的附加 Python 分配，统计口径与进程总内存不同。

## EffiBench 200 题复查

使用随附的数据包复跑参考解的原始测试，逐题状态与王二锋归档一致。**171 题通过、27 题原始测试失败、2 题执行或接口异常**。失败项包括测试文本与接口问题，现有逐行反馈性能用例覆盖原 20 题。200 题数字衡量数据集测试覆盖。

## 复跑命令

在仓库根目录安装 `requirements.txt`，并在本地 `LabReport/.env` 配置 `DEEPSEEK_API_KEY`。

```powershell
python LabReport/run_experiment_enamel.py --tasks 27
python LabReport/effibench/run_effilearner.py --mode deepseek --dataset "../EffiBench200题运行结果与复现材料/dataset_200.json" --tasks 121
python LabReport/effibench/run_200.py "../EffiBench200题运行结果与复现材料/dataset_200.json"
```

新结果分别写入 `enamel_deepseek_results/`、`effibench/deepseek_results/` 和 `effibench/recheck_200/`。第一、二条命令分别去掉 `--tasks` 即使用各自默认题单。200 题数据包使用王二锋随附的本地文件。
