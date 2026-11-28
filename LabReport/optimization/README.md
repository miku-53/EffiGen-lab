# PerfCodeGen 输入规模对照实验

杜宇桁负责比较小输入反馈和大输入反馈。实验使用 ENAMEL 的 HumanEval/0–29，同一题的两组共享初始解、无反馈优化 `rd0` 和进入 `rd1` 的代码。两组各用自己的反馈用例测量 `rd1` 起始代码，向同一个 DeepSeek 模型提供最慢用例。反馈使用输入参数规模、实参形状和内容预览。较大的输入仍可在本地按固定种子完整重建。

## Windows 运行

在项目根目录执行以下命令。由项目根目录的 `requirements.txt` 安装依赖。

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

在项目的 `LabReport/.env` 配置 `DEEPSEEK_API_KEY`。与组内复现保持一致时，设 `MODEL_NAME=deepseek-flash` 和 `TEMPERATURE=0`。该文件由仓库忽略。运行记录中的 `temperature` 是请求值，默认思考模式下的采样由服务端决定。[DeepSeek 请求参数](https://api-docs.deepseek.com/api/create-chat-completion/)

```powershell
# 正式运行，默认 HumanEval/0–29
.\venv\Scripts\python.exe -u LabReport\optimization\run_comparison.py

# 中断后继续，沿用首次运行的题单和参数
.\venv\Scripts\python.exe -u LabReport\optimization\run_comparison.py --resume --jobs 6

# 只验证本地流程和三个手写示例，不调用 API
.\venv\Scripts\python.exe -u LabReport\optimization\run_comparison.py --demo

# 指定少量题或切换输入档位，分别保存输出
.\venv\Scripts\python.exe -u LabReport\optimization\run_comparison.py --tasks 0 5 22 --small-level 0 --large-level 1 --output LabReport\optimization\scale_0_1
```

`--check-inputs` 可验证题单的输入生成和参考解。`--limit-new 1` 只执行下一道尚未完成的题，用于先验证真实 API 和计时。用 `--resume` 继续同一套实验时可去掉 `--limit-new`。`--jobs` 允许重叠多道题的 API 等待，本地计时仍逐个执行。

## 数据和计时

- ENAMEL 小档默认 `lid=0`，大档默认 `lid=2`。每档分别生成反馈、候选选择和最终评测用例，每组默认三例，并另外生成正确性用例。逐题配置的 `size` 是生成器的参数，实际含义随题目变化。
- 最慢输入按各用例的进程内计时选择。每个用例预热一次，正式计时默认 12 轮，去掉最大、最小值后求均值。很快的函数会批量执行后折算单次耗时。每次调用都用独立的实参副本，预热、复制和正确性判断在计时区间之外。
- 用 ENAMEL checker 核对候选和参考解的输出。按独立选择用例上的大输入耗时保留最快的正确解，两组使用相同的选择用例。最后让两组各自在相同的小、大评测用例上计时。每题耗时为该组评测用例的均值。
- 比较初始解与最终解的耗时。同一评测规模上，两组均有反馈和有效计时的题才纳入主对照。默认用耗时下降至少 5% 计为明显变快。参考解耗时也记录在逐题 CSV 中。

## 输出

正式结果写到 `LabReport/optimization/results/`。`results.csv` 记录每题的两种反馈与两种评测规模，`summary.md` 给出对照表和结论，`settings.json` 记录模型、种子、题单、计时参数及数据指纹。`tasks/` 保存逐题结果与各阶段的候选。续跑会复用已完成的题，未完成的题也能复用提示内容相同的阶段结果。离线演示写到独立的 `demo_results/`，其中的候选是预设手写代码。

完成 HumanEval/8 后，可用归档的两份最终解和初始解补测四档输入。此命令使用已保存的候选代码，不会调用 API，结果写到 `results/跨输入规模.md`。

```powershell
.\venv\Scripts\python.exe LabReport\optimization\evaluate_scales.py
```
