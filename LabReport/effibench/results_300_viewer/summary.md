# EffiLearner 复现结果（EffiBench 300 题 · DeepSeek）

## 一句话结论

在筛选后的 EffiBench 300 题上，逐行剖析反馈驱动的优化使最终解相对初始解**中位加速 1.214×**、相对官方参考解**中位加速 1.463×**。

## 关键数字

| 指标 | 数值 |
|---|---|
| 总题数 | 300 |
| 通过 | 255（85%）|
| 官方参考解自己跑不过 | 17 |
| 模型初始解跑不过 | 28 |
| 中位加速 · 最终 vs 初始解 | 1.214× |
| 中位加速 · 最终 vs 官方参考解 | 1.463× |
| 选用优化版 | 186/255 |
| 优化后比初始快（>1×） | 179/255 |

## 数据在哪

数据在 `../deepseek_300_results/`：

- `results.csv` —— 300 题总表（本报告的数据源）。
- `{题号}.json` —— 单题完整记录：`versions.reference/baseline/optimized` 三版评测，`versions.baseline.feedback` 是**逐行剖析反馈**（哪一行最慢/最耗内存）。
- `code_{题号}/` —— 该题生成的代码：`baseline.json`（初始解）、`optimized.json`（优化解）。

本目录（`result_viewer/`）：

- `report.html` —— 可视化报告（浏览器直接打开）。
- `summary.md` —— 本文件。
- `make_report.py` —— 重新生成上面两个文件的脚本。

## 逐行剖析示例

见 `report.html` 底部，或直接读 `../deepseek_300_results/{题号}.json → versions.baseline.feedback`。
