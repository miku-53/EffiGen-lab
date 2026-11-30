# EffiLearner 生成阶段优化

## 改动是什么

原方法把初稿和逐行开销热点交给 DeepSeek，要求减少运行时间和内存。新方法从**同一份初稿**出发，保留逐行报告，再加入选择集上关闭追踪后实际测到的各用例耗时和 Python 分配峰值，并给出可测量的目标：时间或峰值内存至少降低 5%，另一项尽量维持原水平。模型据此改写完整代码。这里检验的是这套反馈和提示改动的整体效果。

| 对照对象 | 候选从哪里来 |
|---|---|
| 原方法 | 读取 300 题原复现中保存的反馈改稿。 |
| 改进方法 | 读取同一题的正确初稿和已有剖析记录，用新提示向 DeepSeek 请求一次全新改稿。 |

两份改稿在同一轮实验中重新验证和计时。最终评测使用与选择集不同的用例，两组使用完全相同的评测输入。CSV 保留失败候选，耗时和内存的配对比较只统计两份候选均通过的题。原改稿来自历史 DeepSeek 调用，新改稿使用归档中的模型名和温度，生成时间不同。之前的时间与内存选优实验复用了同一对候选的测量，这次直接比较两种生成方式产生的代码。

## 在 PowerShell 跑

先在仓库的 LabReport/.env 中配置 DeepSeek Key。以下命令复用本机已安装 openai 的 Python 环境。

~~~powershell
Set-Location 'D:\snow\LLM\EffiGen-lab-git'
$py = 'D:\snow\LLM\EffiGen-lab-main\venv\Scripts\python.exe'
$runner = 'D:\snow\LLM\EffiGen-lab-git\LabReport\optimization\run_effilearner_generation.py'

# 核对归档及可跑题数，不调用 API
& $py -B -u $runner --check

# 正式开始，先跑前 3 道；它们会保留在正式结果里
& $py -B -u $runner --limit-new 3

# 查看前三道结果，再续跑全部剩余题。中断后沿用同一命令
& $py -B -u $runner --resume
~~~

也可用参数 --tasks 2500 1818 2206 只跑指定题，结果会写入独立子目录。续跑这个子集时保留相同的题号与顺序，再加 --resume。

## 输出与结果解读

输出目录 [effilearner_generation_results](effilearner_generation_results/) 位于 optimization 下。

- results.csv 对比每题两份改稿的正确性、耗时和 Python 分配峰值。
- summary.json 给出通过数、有效配对数、胜负数和中位耗时比。
- candidate_题号.json 保存实际提示与 DeepSeek 的新改稿。题号.json 保存两份改稿的重新评测记录。
- original_over_new 大于 1 表示新改稿更快。胜负题要求耗时至少减少 5%。new_higher_peak 统计新改稿使用了更多 Python 分配峰值的题。