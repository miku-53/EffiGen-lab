"""Rebuild the Chinese presentation report, figure and EffiBench comparison from checkpoints."""
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from shutil import copyfile
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

from compare_selection import compare, FIELDS

HERE = Path(__file__).resolve().parent
OUT = HERE / "汇报"
ENAMEL = HERE / "enamel_60"
EFFI = HERE.parent / "effibench" / "deepseek_300_results"


def counts(rows):
    if not rows:
        return 0, 0, 0, None
    wins = sum(r["feedback_seconds"] <= .95*r["generic_seconds"] for r in rows)
    losses = sum(r["generic_seconds"] <= .95*r["feedback_seconds"] for r in rows)
    return wins, losses, len(rows)-wins-losses, median(r["generic_over_feedback"] for r in rows)


def policy(rows):
    faster = [r for r in rows if r["final_seconds"] < r["baseline_seconds"]]
    return dict(n=len(rows), picked=sum(r["chosen"]=="optimized" for r in rows),
                both=sum(r["peak_change_bytes"] < 0 for r in faster),
                cost=sum(r["peak_change_bytes"] > 0 for r in faster),
                higher=sum(r["peak_change_bytes"] > 0 for r in rows),
                speed=median(r["speedup"] for r in rows) if rows else None)


def ratio(x):
    return f"{x:.3f}×" if x is not None else "暂无"


def plot(pair, n, a, b, raw):
    fonts = [f.name for f in font_manager.fontManager.ttflist]
    family = next((f for f in ("Microsoft YaHei","Noto Sans CJK SC","SimHei") if f in fonts),None)
    if family:
        plt.rcParams["font.family"] = family
    fig, axes = plt.subplots(1,3,figsize=(13.0,4.6),gridspec_kw={"width_ratios":[1.25,1,1.3]})
    fig.subplots_adjust(left=.055,right=.98,bottom=.21,top=.72,wspace=.35)
    blue, green, gray = "#305D8C","#237D70","#BAC1CB"
    fig.text(.045,.91,"执行反馈能否改进代码效率？",size=21,weight="bold",color="#203145")
    fig.text(.046,.815,f"ENAMEL 改变模型收到的执行反馈（有效 {n} 题）    /    EffiLearner · 改写前后（有效 {raw['n']} 题）    /    EffiLearner 优化：时间与内存选优",size=10,color="#475769")
    for ax in axes:
        ax.spines[["right","top","left"]].set_visible(False)
        ax.grid(axis="y",color="#DCE2E8",linewidth=.8)
        ax.set_axisbelow(True)
        ax.tick_params(length=0,labelsize=9)
        ax.tick_params(axis="y",colors="#596675")
    def bars(ax, labels, vals, colors, title, unit, decimal=False):
        bars = ax.bar(labels,vals,color=colors,width=.58)
        ax.set_ylim(0,max([1]+list(vals))*1.28)
        ax.bar_label(bars,labels=[f"{v:.2f}×" if decimal else str(v) for v in vals],padding=3,fontsize=10)
        ax.set_title(title,fontsize=12,loc="left",pad=11)
        ax.set_ylabel(unit,fontsize=9)
    bars(axes[0],["反馈胜","通用胜","差异小"],pair[:3],[green,blue,gray],"ENAMEL · 配对胜负","题数")
    bars(axes[1],["耗时降低","峰值降低","两者双降"],[raw["faster"],raw["lower"],raw["both"]],[blue,green,gray],"EffiLearner · 初稿与改稿","题数")
    x=[0,1]
    for offset,data,color,label in [(-.16,a,blue,"速度优先"),(.16,b,green,"兼顾内存")]:
        rect=axes[2].bar([i+offset for i in x],[data["both"],data["cost"]],width=.31,color=color,label=label)
        axes[2].bar_label(rect,padding=3,fontsize=10)
    axes[2].set_xticks(x,["时间和内存双降","提速但更占内存"])
    axes[2].set_ylabel("题数",fontsize=9)
    axes[2].set_ylim(0,max(1,a["both"],b["both"],a["cost"],b["cost"])*1.4)
    axes[2].set_title("EffiLearner 优化 · 版本选择",loc="left",fontsize=12,pad=11)
    axes[2].legend(frameon=False,ncol=2,loc="upper right",fontsize=8)
    fig.text(.045,.055,"ENAMEL 胜负要求同题耗时至少缩短 5%。中图直接比较通过测试的初稿与反馈改稿，三类计数可重叠。右图比较选优效果。",fontsize=9,color="#475769")
    fig.savefig(OUT/"新对照.png",dpi=220,facecolor="white")
    plt.close(fig)


def main():
    OUT.mkdir(exist_ok=True)
    for source_csv, name in (
        (HERE.parent / "experiment_results_enamel.csv", "PerfCodeGen_原复现164题.csv"),
        (ENAMEL / "results.csv", "PerfCodeGen_最慢输入反馈对照60题.csv"),
        (HERE / "results" / "results.csv", "PerfCodeGen_大小输入反馈对照30题.csv"),
    ):
        copyfile(source_csv, OUT / name)
    read=lambda p: json.loads(p.read_bytes())
    ids=read(ENAMEL/"settings.json")["task_ids"]
    rows=[read(path) for task in ids if (path:=ENAMEL/task.replace("/","_")/"pair.json").exists()]
    valid=[r for r in rows if r["generic_over_feedback"] is not None]
    pair=counts(valid)
    eff_ids=read(EFFI/"settings.json")["tasks"]
    sys.path.insert(0, str(EFFI.parent))
    from run_deepseek_300 import export

    by_status=Counter()
    reference_speedups = []
    before_after=[]
    eff=[]
    for tid in eff_ids:
        path=EFFI/f"{tid}.json"
        if path.is_file():
            rec=read(path)
            by_status[rec["status"]]+=1
            eff.extend(compare(rec))
            if rec["status"] == "ok":
                final = rec["versions"][rec["final_source"]]["evaluation"]
                ref = rec["versions"]["reference"]["evaluation"]
                reference_speedups.append(ref["seconds"] / final["seconds"])
            versions=rec["versions"]
            if all(versions.get(k,{}).get("passed") for k in ("baseline","optimized")):
                base=versions["baseline"]["evaluation"]
                opt=versions["optimized"]["evaluation"]
                before_after.append(dict(task_id=tid,initial_seconds=base["seconds"],revised_seconds=opt["seconds"],
                    speedup=base["seconds"]/opt["seconds"],initial_peak_bytes=base["peak_python_bytes"],
                    revised_peak_bytes=opt["peak_python_bytes"],peak_delta_bytes=opt["peak_python_bytes"]-base["peak_python_bytes"]))
    with (OUT/"EffiLearner_逐行反馈前后.csv").open("w",newline="",encoding="utf-8-sig") as f:
        w=csv.DictWriter(f,fieldnames=["task_id","initial_seconds","revised_seconds","speedup","initial_peak_bytes","revised_peak_bytes","peak_delta_bytes"])
        w.writeheader()
        w.writerows(before_after)
    raw=dict(n=len(before_after),faster=sum(r["speedup"]>1 for r in before_after),
             lower=sum(r["peak_delta_bytes"]<0 for r in before_after),
             both=sum(r["speedup"]>1 and r["peak_delta_bytes"]<0 for r in before_after),
             speed=median(r["speedup"] for r in before_after) if before_after else None)
    with (OUT/"EffiBench_逐题策略对照.csv").open("w",newline="",encoding="utf-8-sig") as f:
        w=csv.DictWriter(f,fieldnames=FIELDS)
        w.writeheader()
        w.writerows(eff)
    first,second=[policy([r for r in eff if r.get("policy")==name]) for name in ("time_first","balanced")]
    export(EFFI, eff_ids)
    copyfile(EFFI / "results.csv", OUT / "EffiLearner_原复现300题.csv")
    reference_speedup = median(reference_speedups) if reference_speedups else None
    plot(pair,len(valid),first,second,raw)
    task_lines=[]
    for label,subset in [("原 30 题",[r for r in valid if r["task_id"] in ids[:30]]),
                          ("新增 30 题",[r for r in valid if r["task_id"] in ids[30:]]),("合计",valid)]:
        w,l,t,med=counts(subset)
        task_lines.append(f"| {label} | {len(subset)} | {w} | {l} | {t} | {ratio(med)} |")
    stages="\n".join(task_lines)
    example=next((r for r in valid if r["task_id"]=="HumanEval/8"),None)
    zcase=(f"以 HumanEval/8 为例，通用组最终耗时 {example['generic_seconds']*1000:.3f} ms，反馈组为 {example['feedback_seconds']*1000:.3f} ms，两者之比为 {ratio(example['generic_over_feedback'])}。" if example else "")
    overall = pair[3]
    if overall is None:
        interpretation = "两组尚无有效配对。"
    elif .95 <= overall <= 1/.95:
        interpretation = "典型题目的差距落在 5% 以内。反馈在部分题上有效，但没有表现出普遍提速。"
    elif overall > 1:
        interpretation = "本批题的中位结果倾向最慢输入反馈。"
    else:
        interpretation = "本批题的中位结果倾向通用优化。"
    generation = read(HERE / "effilearner_generation_results" / "summary.json")
    mem_equal = generation["paired"] - generation["new_lower_peak"] - generation["new_higher_peak"]
    doc = f"""# 两组优化与实验结果

| 工作 | 评测范围 | 主要结果 |
|---|---|---|
| PerfCodeGen 原复现 | ENAMEL 164 题 | 158 题通过 |
| PerfCodeGen 输入反馈优化 | 早期 30 题规模对照。后续 {len(rows)} 题提示对照，{len(valid)} 题可配对 | 最慢输入反馈胜 {pair[0]} 题，通用改写胜 {pair[1]} 题，{pair[2]} 题差异小。中位耗时比 {ratio(pair[3])} |
| EffiLearner 原复现 | EffiBench {sum(by_status.values())} 题 | {by_status['ok']} 题通过。最终解相对初稿中位加速 {ratio(first['speed'])}，相对官方参考解 {ratio(reference_speedup)} |
| EffiLearner 优化 | 生成对照已测 {generation['recorded']}/{generation['total_eligible']} 道可运行题。版本选择覆盖 {first['n']} 道有效题 | 新改稿通过 {generation['new_passed']} 题，原改稿通过 {generation['original_passed']} 题，配对中位耗时比 {ratio(generation['median_original_over_new'])}。兼顾内存的选优规则把提速但更占内存的题从 {first['cost']} 道降到 {second['cost']} 道 |

## PerfCodeGen · ENAMEL

**原复现。** 赵恩绅在 ENAMEL 完成 164 题复现，逐题表的加速比是专家参考解耗时除以最终解耗时。[原复现 164 题](PerfCodeGen_原复现164题.csv)

**早期优化比较反馈输入规模。** 30 题分别接受小输入、大输入反馈，再各用小、大输入评测。大输入评测中，小输入反馈有 21 题相对初稿提速至少 5%，大输入反馈有 23 题。两组相对初稿的中位加速比分别为 1.373× 和 1.453×。同题直接比较两组最终耗时，中位比为 1.000×。[30 题逐题数据](PerfCodeGen_大小输入反馈对照30题.csv) · [完整规模对照](../results/summary.md)

**后续优化检验最慢输入反馈。** 60 题沿用原有 30 道，再从其余题号等距抽取 30 道。每题固定两组的起始代码。一组接收通用提速要求，另一组看到实测最慢大输入的规模、形状和内容预览。每组在选择集上保留最快的正确版本，再用相同的独立评测输入计时。原 30 题的大输入反馈候选来自早期归档，最终耗时在本轮重新测量。

| 题单 | 有效配对 | 反馈胜 | 通用胜 | 差异小于 5% | 中位比 |
|---|---:|---:|---:|---:|---:|
{stages}

胜负按同题耗时至少缩短 5% 计算。中位比的分子是通用改写耗时，分母是反馈改写耗时。{interpretation} {zcase} 在第 8 题，反馈改稿在求积前跳过 1，减少了乘法，也增加了一个临时列表。[60 题逐题结果](PerfCodeGen_最慢输入反馈对照60题.csv) · [题单与参数](../enamel_60/settings.json)

## EffiLearner · EffiBench

**原复现。** 王二锋先让 DeepSeek 写初稿，再运行初稿并把逐行耗时、分配热点和对应代码交回模型，生成改稿。原规则在通过正确性测试的代码中优先采用耗时更短的版本。{by_status['baseline_failed']} 题初稿未通过，{by_status['reference_failed']} 题官方参考解未通过。{raw['n']} 题的初稿和改稿均通过，直接比较时有 {raw['both']} 题双降，中位加速 {ratio(raw['speed'])}。旧 CSV 显示的 99 题是同一复现题单的早期进度，完整复现以 300 份逐题记录为准。[原复现 300 题](EffiLearner_原复现300题.csv) · [逐行反馈前后](EffiLearner_逐行反馈前后.csv)

### 生成优化 · 重新生成并实测

固定同一份初稿。新提示在逐行热点之外加入开发用例上的实测耗时、Python 分配峰值和可量化的改善目标，再调用 DeepSeek 生成一份新改稿。两份改稿用同一套独立评测用例重新验证、计时和测内存。原改稿来自较早的 API 调用，新改稿沿用归档的模型名和温度。

| 指标 | 实测结果 |
|---|---:|
| 已测 / 可运行 | {generation['recorded']} / {generation['total_eligible']} |
| 正确性通过 · 原改稿 / 新改稿 | {generation['original_passed']} / {generation['new_passed']} |
| 两份改稿均通过并可配对 | {generation['paired']} |
| 耗时至少降低 5% · 新改稿胜 / 原改稿胜 / 差异小 | {generation['new_faster_5pct']} / {generation['original_faster_5pct']} / {generation['within_threshold']} |
| 新改稿的 Python 分配峰值 · 下降 / 持平 / 上升 | {generation['new_lower_peak']} / {mem_equal} / {generation['new_higher_peak']} |
| 新改稿提速至少 5% 且峰值下降 | {generation['new_faster_and_lower_peak']} |
| 中位耗时比 · 原改稿 ÷ 新改稿 | {ratio(generation['median_original_over_new'])} |

新改稿的总体提速幅度较小，部分题的内存峰值增加。下一版方案是同时保留通过测试的初稿、原改稿和新改稿，在开发用例上选择有明确收益且另一项指标未变差的版本。接近阈值时复测，固定规则后用剩余可运行题验证。当前图表统计直接重测的两份改稿。[详细分析与方案](EffiLearner_生成优化100题分析.md) · [逐题 CSV](../effilearner_generation_results/results.csv) · [运行说明](../EffiLearner_生成优化运行说明.md)

![EffiLearner 生成阶段优化的正确性、耗时和内存实测](EffiLearner_生成优化对照.png)

### 版本选择 · 用原复现实测记录离线比较

对原复现已经生成的同一份初稿和改稿，分别用速度优先规则和时间内存规则选版本。后者要求时间或内存改善至少 5%、另一项没有变差，否则保留初稿。两条规则用选择集数据选版本，再读取该版本在独立评测集上已有的测量。加速比以初稿耗时为分子，内存指标为 Python 分配峰值。

| 规则 | 有效题 | 采纳改稿 | 中位加速比 | 时间和内存双降 | 提速但更占内存 |
|---|---:|---:|---:|---:|---:|
| 速度优先 | {first['n']} | {first['picked']} | {ratio(first['speed'])} | {first['both']} | {first['cost']} |
| 兼顾时间与内存 | {second['n']} | {second['picked']} | {ratio(second['speed'])} | {second['both']} | {second['cost']} |

兼顾内存后，评测集上提速但更占内存的题更少，中位加速比也下降。这组数字衡量选哪份代码的影响。上面的生成优化实验衡量新提示产出的改稿效果。[逐题选优表](EffiBench_逐题策略对照.csv) · [选优脚本](../compare_selection.py)

![最慢输入反馈、原复现改写与版本选择](新对照.png)

## 汇报目录索引

| 文件 | 覆盖范围 |
|---|---|
| [PerfCodeGen 原复现](PerfCodeGen_原复现164题.csv) | 164 题，每题一行 |
| [PerfCodeGen 大小输入反馈](PerfCodeGen_大小输入反馈对照30题.csv) | 30 题 × 4 种组合，共 120 行 |
| [PerfCodeGen 最慢输入反馈](PerfCodeGen_最慢输入反馈对照60题.csv) | {len(rows)} 题，每题一行，其中 {len(valid)} 题可配对 |
| [EffiLearner 原复现](EffiLearner_原复现300题.csv) | {sum(by_status.values())} 题，每题一行，保留失败状态 |
| [EffiLearner 逐行反馈前后](EffiLearner_逐行反馈前后.csv) | 初稿和改稿均通过的 {raw['n']} 题 |
| [EffiBench 版本选择](EffiBench_逐题策略对照.csv) | {len(eff)} 行，有效题每题两条策略，失败题每题一行 |
| [EffiLearner 生成优化分析](EffiLearner_生成优化100题分析.md) · [逐题数据](../effilearner_generation_results/results.csv) | {generation['recorded']} 题，含未通过的候选 |
| [生成优化对照图](EffiLearner_生成优化对照.png) · [复现和选优对照图](新对照.png) | 对应上面的两组图表 |
"""
    (OUT/"两组优化与实验结果.md").write_text(doc,encoding="utf-8")
    print(f"ENAMEL {len(rows)}/{len(ids)}, {len(valid)} paired; EffiBench {sum(by_status.values())}/{len(eff_ids)}, {first['n']} eligible")
    print(OUT)


if __name__ == "__main__":
    main()