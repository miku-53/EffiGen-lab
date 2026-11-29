# EffiGen-lab
大模型原理与应用实验
# PERFCODEGEN：利用执行反馈提升大语言模型生成代码的性能
# EFFI-LEARNER：通过自优化提升生成代码的效率

## DeepSeek 实验入口

安装 `requirements.txt`，在 `LabReport/.env` 配置 `DEEPSEEK_API_KEY`。两个入口默认使用 `deepseek-flash` 和请求参数 `TEMPERATURE=0`。

```powershell
python LabReport/run_experiment_enamel.py --tasks 22
python LabReport/effibench/run_effilearner.py --mode deepseek --tasks 1143
```

去掉 `--tasks` 使用各自默认题单。ENAMEL 新结果在 `LabReport/enamel_deepseek_results/`，EffiLearner 新结果在 `LabReport/effibench/deepseek_results/`。

[两组优化报告与实测结果](LabReport/DeepSeek复现优化报告.md)
