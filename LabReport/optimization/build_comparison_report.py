"""Rebuild the Chinese presentation report, figure and EffiBench comparison from checkpoints."""
import csv
import json
import sys
from collections import Counter
from datetime import datetime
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
    cases=[]
    for choice in ("time_first","balanced"):
        rec=next((r for r in eff if r["task_id"]==2500 and r.get("policy")==choice),None)
        if rec:
            cases.append(f"{'速度优先' if choice=='time_first' else '兼顾内存'}选了{'候选解' if rec['chosen']=='optimized' else '初始解'}，最终加速 {ratio(rec['speedup'])}，峰值由 {rec['baseline_peak_bytes']} B 变为 {rec['final_peak_bytes']} B")
    failed=[r["task_id"]+"（"+str(r.get("detail") or (r["generic_status"]+"/"+r["feedback_status"]))+"）" for r in rows if r not in valid]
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
    stamp=datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %z")
    doc=f"""# 代码运行效率优化成果与结论

数据快照 {stamp}。在赵恩绅复现基础上新增的 ENAMEL 配对实验已记录 **{len(rows)}/{len(ids)}** 题，王二锋的 EffiBench 原复现及逐题测量均已同步，共 **{sum(by_status.values())}/{len(eff_ids)}** 题。原先本地汇总 CSV 记录了前 99 题，本次从同步后的完整逐题记录重建。时间与内存选优使用同一批候选和测量，因此可比较规则本身。下文所有加速比均先逐题计算，再取中位数。

## 当前成果

| 实验 | 进度 | 结果和结论 |
|---|---:|---|
| 复现 1 · PerfCodeGen | 164/164 题 | 赵恩绅在 ENAMEL 上完成逐题复现，原表记录 158 题通过。 |
| 优化 1 · PerfCodeGen 输入反馈 | {len(rows)}/{len(ids)} 题，{len(valid)} 题可配对 | 耗时改善至少 5% 的题，反馈策略胜 {pair[0]} 道，通用策略胜 {pair[1]} 道。两组逐题耗时比的中位数为 {ratio(pair[3])}。 |
| 复现 2 · EffiLearner 逐行反馈改写 | {sum(by_status.values())}/{len(eff_ids)} 题，{by_status["ok"]} 题通过 | 最终解相对初始解中位加速 {ratio(first["speed"])}，相对官方参考解中位加速 {ratio(reference_speedup)}。 |
| 优化 2 · EffiLearner 时间与内存选优 | 覆盖完整题单，{first['n']} 道有效题 | 加入内存约束后，提速但内存增加的题数由 {first['cost']} 变为 {second['cost']}，中位加速比由 {ratio(first['speed'])} 变为 {ratio(second['speed'])}。 |

成果表采用本组逐题测量。赵恩绅原复现在 ENAMEL 一个数据集完成 164 题测试，记录 158 题通过。PerfCodeGen 优化围绕输入反馈开展。早期 30 题比较小输入和大输入反馈，后续 60 题比较通用改写与最慢大输入反馈。60 题里的 A、B 代表两种改写策略。原论文的模型、用例和计量口径各有不同，适合说明方法和讨论趋势。[原复现结果](PerfCodeGen_原复现164题.csv)

## 优化思路与实验设计

| 组别 | 要回答的问题 | 实际改动 | 对照中固定的条件 |
|---|---|---|---|
| 新增 ENAMEL 配对实验 · PerfCodeGen | 告诉模型哪个大输入最慢，能让最终代码跑得更快吗？ | 实际执行当前代码，将最慢输入的规模、参数形状和内容片段加入下一轮优化请求 | 同题、同一起始代码、同一模型和温度、每组各一次最终改写、相同选优和最终评测输入 |
| 王二锋 · EffiLearner 复现 | 模型看到逐行耗时和内存开销后，改写的代码能否更高效？ | 本地运行初稿，采集热点行并反馈给 DeepSeek，测试改稿 | 同题、相同最终评测输入，直接比较初稿与通过测试的反馈改稿 |
| EffiLearner 优化 · 版本选择 | 面对同一份改稿，两种采纳规则会选出怎样的最终版本？ | 在模型回答后，分别按速度优先和时间内存双指标选择版本 | 两条规则使用同一批候选及测量记录 |

### 两项优化改动的位置

| 方法 | 改动落在流程的哪一步 | 候选与测量从哪来 |
|---|---|---|
| 优化 1 · PerfCodeGen 输入反馈 | **模型改写之前**。从同一起始代码出发，分别发送通用改写要求和带实测最慢输入的改写要求，然后比较两组的最终版本。 | 两组都有各自的候选。历史大输入组复用已有候选，新分支调用模型生成，两组在本轮的独立用例上重新计时。 |
| 优化 2 · EffiLearner 时间与内存选优 | **模型改写之后**。用原复现已经生成的初稿与逐行反馈改稿，比较原规则与加入内存约束的采纳规则。 | 这轮重算没有重新调用 DeepSeek 或重新计时。两条规则都读同一份逐题记录，用选择集记录决定采用哪版，再取该版本在独立评测集上的既有实测值。 |

EffiLearner 的实验流程是「初稿 → 逐行剖析 → 反馈改稿 → 两条规则分别选版本 → 读取对应版本在独立评测集上的实测值」。**1.214× 和 1.096× 是两条选优规则在相同候选上的结果**。若要研究怎样让模型生成更好的改稿，需要先改变反馈或改写流程，再生成新候选并在相同评测用例上重测。生成反馈的 100 题重测结果见[阶段分析与优化方案](EffiLearner_生成优化100题分析.md)。

![ENAMEL 与 EffiBench 各自的新对照](新对照.png)

## 优化 1 · PerfCodeGen 的最慢输入反馈

1. **确定题单。** 从 ENAMEL 的 164 题中保留 HumanEval/0–29，再从 30–163 按题号等距选 30 道。扩题时没有依据候选表现挑题。题号等距不保证各算法类别均衡。
2. **建立共同起点。** DeepSeek 先写初始解，再做一轮通用优化。通过验证的通用优化代码作为两组共同起点，不能通过时采用初始解。原 30 题复用历史代码和当时的大输入反馈候选，两组最终耗时在本轮重新测量。新增题重新生成共享起点和两个候选。
3. **只改变最后一轮可用的信息。** A 组收到当前代码和通用提速要求。B 组先在三个大输入上实测同一份代码，再把最慢输入的规模、形状及缩略内容发送给模型，要求它针对这类输入优化。模型拿到的是一个具体用例的线索；慢在哪一行仍要由它判断。两组各生成一份新代码。
4. **选出正确版本。** 先检查正确性，每组从共同初始解、共同通用优化解和本组新候选中，按选择集大输入耗时保留最快正确版本。最终用独立的同一组大输入，每用例计时 12 轮，去掉最高和最低各一次后计算均值。若两组最终采用同一份代码，计作持平。
5. **读表。** “反馈胜”表示相对通用组耗时至少缩短 5%，反向同理。中位比是通用耗时除以反馈耗时，超过 1 表示反馈组更快。配对统计要求两组均有有效的最终耗时，包含回退到共同版本的题。

| 题单 | 有效配对 | 反馈胜 | 通用胜 | 差异小于阈值 | 中位比 |
|---|---:|---:|---:|---:|---:|
{stages}

在本轮大输入评测上，{len(valid)} 道有效题里，反馈胜 {pair[0]} 道，通用胜 {pair[1]} 道，其余 {pair[2]} 道差异小。**{interpretation}** {zcase}

**HumanEval/8 的代码究竟改了哪里？** 这道题同时求整数列表的和与积。两组共同起点直接调用 `sum(numbers)` 和 `prod(numbers)`。B 组看到的最慢输入是长 15,000 的列表，预览中有多个 1。它保留求和，计算乘积前先滤掉 1，因而减少乘法次数，同时要多做一次筛选并分配新列表。A 组把 `sum` 和 `prod` 绑定到局部名字，仍对所有元素求积。这个案例把“多给的信息”与具体代码改动连了起来；表内胜负仍按全部有效题计算。

已记录但缺少有效配对的题数为 {len(rows)-len(valid)}。{"；".join(failed) if failed else "所有已记录题均可配对。"} 原 30 题的反馈候选来自较早的 API 会话，新增对照请求与当时的生成时间不同。服务端模型版本和生成随机性可能影响复现。报告描述本机实测，机器负载和并行活动会影响短函数计时。每个用例先预热再重复计时，因此含缓存的代码可能受益于反复见到同一输入。

[本轮 ENAMEL 逐题耗时与选中版本](PerfCodeGen_最慢输入反馈对照60题.csv) · [题单及运行参数](../enamel_60/settings.json) · [两种输入规模的原实验](../results/summary.md)

## 复现 2 · EffiLearner 的逐行开销反馈

**论文问题。** 在保持代码正确的前提下，把实测开销定位到具体代码行，再把结果反馈给模型，能否让模型自己改出更高效的程序？论文第 3.1–3.3 节和图 2 描述了生成、剖析、改写的循环。模型先写代码，程序再在开放用例上使用 line_profiler 和 memory_profiler 记录逐行耗时和内存，把代码与剖析报告一起交回模型，支持多轮改写。[EffiLearner 原论文，图 2 与第 3 节](https://proceedings.neurips.cc/paper_files/paper/2024/file/99c66755871ae101a4cef87c67fb29e8-Paper-Conference.pdf#page=3)

**原复现结果。** 已核实 {sum(by_status.values())} 道记录。原规则优先选耗时更短的版本。以下以最终采用的版本为准，包含回退初始解的题。

| 原复现结果表 | 正确性通过题数 | 耗时与加速 | 内存变化 | 原复现结论 |
|---|---|---|---|---|
| [完整 300 题 CSV](EffiLearner_原复现300题.csv) | {by_status["ok"]}/{sum(by_status.values())}（{by_status["ok"]/len(eff_ids):.0%}），{by_status["baseline_failed"]} 题初始解失败，{by_status["reference_failed"]} 题参考解失败 | 相对初始解 {ratio(first["speed"])}，相对参考解 {ratio(reference_speedup)}，均为中位数 | {first["higher"]} 题 Python 分配峰值增加，{first["both"]} 题耗时与分配峰值双降 | 原规则采纳候选 {first["picked"]} 题。 |

### 本地先跑的 99 题

本地启动脚本运行的是 EffiLearner 的 DeepSeek 300 题流程。它确实让模型根据逐行开销报告生成了改稿。合并前保留在 Git 中的本地分支与同步提交，生成脚本和评测脚本一致。时间与内存的新采纳规则在另一个离线脚本中，未接入该启动流程。因此从可核对的代码看，这 99 题运行了原复现的反馈改写流程。合并前的这批逐题输出未在本地分支单独留档，如果当时另用了未提交的脚本，需要对应脚本或运行日志才能验证。[生成入口](../../effibench/run_deepseek_300.py) · [选优对照脚本](../compare_selection.py)

## 优化 2 · EffiLearner 的时间与内存选优

**原复现怎样得到候选。** 下面的生成步骤为两种选优规则提供同一批候选。DeepSeek 生成初稿并通过测试后，程序在一个代表性输入上用 sys.settrace 估计逐行耗时，用 tracemalloc 估计 Python 分配变化，把时间和分配热点及对应源码交回模型，做一轮改写，再测试改稿。最终耗时在关闭逐行追踪的条件下单独测量，内存指标采用 Python 分配峰值，和论文的进程内存指标口径有别。

**两种规则共享的初稿与改稿。** 初稿和改稿都通过测试的 {raw['n']} 题里，改稿运行更快 {raw['faster']} 题，峰值内存更低 {raw['lower']} 题，两项同时下降 {raw['both']} 题。初稿耗时除以改稿耗时的中位数为 **{ratio(raw['speed'])}**。变慢和更占内存的改稿同样计入。若要单独估计逐行反馈比普通二次改写多带来多少收益，还需从同一初稿出发、改写轮数相同的无剖析反馈对照。[逐题初稿与反馈改稿](EffiLearner_逐行反馈前后.csv)

**第 2500 题。** 初稿先把每行排序，再按列调用 max 查找最大值。执行报告把时间热点定位到遍历每一列的生成器表达式。模型改成访问每行时维护各列最大值，减少生成器调用，同时额外分配了一个列表。这说明一次有针对性的改写可以让耗时和内存朝不同方向变化。

### 两种选优规则

两条程序规则读取原复现保存的选择集测量，分别决定是否采纳改稿。采用哪份代码确定后，从原有记录获取它在独立评测集上的实测值。此对照只改变最终选哪份代码。

| 策略 | 在选择用例上怎样决定 |
|---|---|
| A · 速度优先 | 候选通过正确性测试且耗时更短就采用。耗时完全相同时选 Python 峰值内存更低的版本。 |
| B · 时间和内存兼顾 | 候选正确，并且满足任一条件才采用：耗时至少下降 5% 且峰值内存不升，或峰值内存至少下降 5% 且耗时不升。其余情况保留初始解。 |

最终用另外三个输入评测选出的版本。时间按每输入 12 轮去极值计时，内存用 tracemalloc 测量 Python 附加分配峰值。“双降”和“提速但更占内存”统计最终评测上的实际变化。5% 门槛只用来做策略 B 的选择，最终评测仍可能出现退化。

| 策略 | 有效题 | 采纳候选 | 保留初始解 | 中位加速比 | 时间和内存双降 | 提速但更占内存 |
|---|---:|---:|---:|---:|---:|---:|
| 速度优先 | {first['n']} | {first['picked']} | {first['n']-first['picked']} | {ratio(first['speed'])} | {first['both']} | {first['cost']} |
| 时间和内存兼顾 | {second['n']} | {second['picked']} | {second['n']-second['picked']} | {ratio(second['speed'])} | {second['both']} | {second['cost']} |

把两条规则用于第 2500 题，{"；".join(cases)}。

截至本次快照，参考解未通过 {by_status['reference_failed']} 题，初始解未通过 {by_status['baseline_failed']} 题。表中的有效题要求有正确的初始解；新候选失败时，规则可回退，回退题的加速比为 1。两组使用不同题库和不同分母，汇报时分别解读。

[EffiBench 逐题策略对照](EffiBench_逐题策略对照.csv) · [离线选优代码](../compare_selection.py)

## CSV 数据索引

| 文件 | 覆盖范围与行数口径 |
|---|---|
| [PerfCodeGen 原复现](PerfCodeGen_原复现164题.csv) | ENAMEL 164 题，每题一行。加速比以专家参考解为分子。 |
| [PerfCodeGen 最慢输入反馈对照](PerfCodeGen_最慢输入反馈对照60题.csv) | {len(rows)} 题，每题一行并列记录两种策略，其中 {len(valid)} 题有两组有效耗时。 |
| [PerfCodeGen 大小输入反馈对照](PerfCodeGen_大小输入反馈对照30题.csv) | 30 题，每题含两档反馈输入与两档评测输入的 4 种组合，共 120 行。 |
| [EffiLearner 原复现](EffiLearner_原复现300题.csv) | {sum(by_status.values())} 题，每题一行，包含失败原因与原规则最终版本。 |
| [EffiLearner 逐行反馈前后](EffiLearner_逐行反馈前后.csv) | 完整题单中收录初稿与改稿都正确的 {raw['n']} 题，每题一行。 |
| [EffiBench 逐题策略对照](EffiBench_逐题策略对照.csv) | 已处理的 {sum(by_status.values())} 题中，可选优任务每题两行，其余任务各保留一行状态，共 {len(eff)} 行。 |

## 复现与刷新

在仓库根目录的 PowerShell 运行。第一条实验命令会访问 DeepSeek，可复用逐题缓存续跑；第二条只读取已有结果，使用安装了 matplotlib 的 Python 刷新本报告、对比图和 EffiBench 对照表。

~~~powershell
$py = '..\\EffiGen-lab-main\\venv\\Scripts\\python.exe'
& $py -u '.\\LabReport\\optimization\\run_enamel_60.py' 
python '.\\LabReport\\optimization\\build_comparison_report.py'
~~~

## 汇报时可以这样讲

“赵恩绅先在 ENAMEL 上做了 164 题复现。我们随后在同一题库上做了 60 题的配对实验，让模型从同一份代码出发比较通用优化和最慢大输入反馈，目前有 {len(valid)} 道有效配对，反馈组明显更快 {pair[0]} 道，通用组更快 {pair[1]} 道。王二锋完成了 EffiLearner 300 题复现，其中 {by_status["ok"]} 题通过，最终解相对初始解中位加速 {ratio(first["speed"])}。第二项优化在同一批候选上加入内存约束。每道题沿用同一对初稿和反馈改稿，分别用速度优先和时间内存兼顾的规则选一次。在 {first['n']} 道有效题上，提速但更占内存的题数从 {first['cost']} 道变为 {second['cost']} 道，中位加速比从 {ratio(first['speed'])} 变为 {ratio(second['speed'])}。”
"""
    (OUT/"两组优化与实验结果.md").write_text(doc,encoding="utf-8")
    print(f"ENAMEL {len(rows)}/{len(ids)}, {len(valid)} paired; EffiBench {sum(by_status.values())}/{len(eff_ids)}, {first['n']} eligible")
    print(OUT)


if __name__ == "__main__":
    main()