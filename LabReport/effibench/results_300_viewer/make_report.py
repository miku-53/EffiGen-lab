# -*- coding: utf-8 -*-
r"""从 deepseek_300_results 的 results.csv 生成直观报告：summary.md + report.html。

数据源：../deepseek_300_results/（results.csv、{题号}.json、code_{题号}/）
输出：本目录下的 report.html（双击浏览器打开）与 summary.md。

用法（在本目录下任选其一）：
    python make_report.py
    ..\..\..\venv\Scripts\python.exe make_report.py
"""
import csv
import html
import json
import statistics
from pathlib import Path

HERE = Path(__file__).resolve().parent                 # result_viewer/
DATA = HERE.parent / "deepseek_300_results"            # 数据目录
CSV = DATA / "results.csv"


def num(v):
    try:
        if v in ("", None):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def median(vals):
    vals = [v for v in vals if v is not None]
    return statistics.median(vals) if vals else None


def fmt(v, nd=3):
    if v is None:
        return "—"
    return f"{v:.{nd}f}"


def load_rows():
    with CSV.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def pick_example(ok):
    """挑一道最典型的题做逐行剖析示例：优化后明显更快、且耗时不是微秒级噪声。"""
    cands = [
        r for r in ok
        if r.get("final_source") == "optimized"
        and (num(r.get("baseline_to_final")) or 0) > 1.2
        and (num(r.get("baseline_seconds")) or 0) >= 1e-4
    ]
    if cands:
        return max(cands, key=lambda r: num(r.get("baseline_to_final")))
    return ok[0] if ok else None


def read_example(row):
    tid = row["task_id"]
    out = {"task_id": tid, "name": row.get("name", ""), "status": row.get("status", "")}
    try:
        out["baseline_code"] = json.loads(
            (DATA / f"code_{tid}" / "baseline.json").read_text(encoding="utf-8")
        )["code"]
    except Exception:
        out["baseline_code"] = "(未找到 baseline 代码)"
    try:
        out["optimized_code"] = json.loads(
            (DATA / f"code_{tid}" / "optimized.json").read_text(encoding="utf-8")
        )["code"]
    except Exception:
        out["optimized_code"] = "(未找到 optimized 代码)"
    try:
        rec = json.loads((DATA / f"{tid}.json").read_text(encoding="utf-8"))
        out["feedback"] = rec["versions"]["baseline"].get("feedback", "(无反馈)")
    except Exception:
        out["feedback"] = "(未找到反馈)"
    out["baseline_to_final"] = fmt(num(row.get("baseline_to_final")))
    out["reference_to_final"] = fmt(num(row.get("reference_to_final")))
    return out


def buckets(ok):
    """baseline_to_final 分布（优化相对初始解的加速比）。"""
    edges = [(0, 0.5), (0.5, 1.0), (1.0, 1.2), (1.2, 1.5), (1.5, 2.0), (2.0, 1e9)]
    labels = ["<0.5×", "0.5–1.0×", "1.0–1.2×", "1.2–1.5×", "1.5–2.0×", "≥2.0×"]
    counts = [0] * len(edges)
    for r in ok:
        v = num(r.get("baseline_to_final"))
        if v is None:
            continue
        for i, (lo, hi) in enumerate(edges):
            if lo <= v < hi:
                counts[i] += 1
                break
    return labels, counts


def stat_tile(value, label):
    return (
        f'<div class="tile"><div class="tile-v">{value}</div>'
        f'<div class="tile-l">{label}</div></div>'
    )


def status_badge(s):
    cls = {"ok": "ok", "baseline_failed": "bf", "reference_failed": "rf"}.get(s, "")
    zh = {"ok": "通过", "baseline_failed": "初始解失败", "reference_failed": "参考解失败"}.get(s, s)
    return f'<span class="badge {cls}">{zh}</span>'


def build_html(rows, ok, ex):
    total = len(rows)
    n_ok = len(ok)
    n_bf = sum(1 for r in rows if r["status"] == "baseline_failed")
    n_rf = sum(1 for r in rows if r["status"] == "reference_failed")
    med_ref = median([num(r.get("reference_to_final")) for r in ok])
    med_base = median([num(r.get("baseline_to_final")) for r in ok])
    n_opt = sum(1 for r in ok if r.get("final_source") == "optimized")
    n_faster = sum(1 for r in ok if (num(r.get("baseline_to_final")) or 0) > 1)
    n_beat_ref = sum(1 for r in ok if (num(r.get("reference_to_final")) or 0) > 1)
    mem_down = sum(
        1 for r in ok
        if r.get("final_source") == "optimized"
        and num(r.get("final_peak_bytes")) is not None
        and num(r.get("baseline_peak_bytes")) is not None
        and num(r.get("final_peak_bytes")) < num(r.get("baseline_peak_bytes"))
    )

    labels, counts = buckets(ok)
    maxc = max(counts) if counts else 1
    bars = "".join(
        f'<div class="bar-row"><span class="bar-lab">{l}</span>'
        f'<div class="bar"><div class="bar-fill" style="width:{c * 100 // maxc}%"></div></div>'
        f'<span class="bar-n">{c}</span></div>'
        for l, c in zip(labels, counts)
    )

    rows_sorted = sorted(ok, key=lambda r: -(num(r.get("baseline_to_final")) or 0))
    trs = []
    for r in rows_sorted:
        trs.append(
            "<tr>"
            f"<td>{html.escape(r['task_id'])}</td>"
            f"<td>{status_badge(r['status'])}</td>"
            f"<td>{html.escape(r.get('final_source', ''))}</td>"
            f"<td>{fmt(num(r.get('reference_seconds')), 5)}</td>"
            f"<td>{fmt(num(r.get('baseline_seconds')), 5)}</td>"
            f"<td>{fmt(num(r.get('final_seconds')), 5)}</td>"
            f"<td>{fmt(num(r.get('baseline_to_final')))}</td>"
            f"<td>{fmt(num(r.get('reference_to_final')))}</td>"
            f"<td>{num(r.get('final_peak_bytes')) and int(num(r.get('final_peak_bytes'))) or '—'}</td>"
            "</tr>"
        )

    example = ""
    if ex:
        example = (
            "<h2>逐行剖析示例（题 " + html.escape(ex["task_id"]) + "）</h2>"
            "<p>EffiLearner 的核心：先跑出<b>哪一行最慢、哪一行最耗内存</b>，再把它反馈给模型做优化。</p>"
            "<div class='cols'>"
            "<div class='col'><h3>初始解（baseline）</h3><pre>" + html.escape(ex["baseline_code"]) + "</pre></div>"
            "<div class='col'><h3>逐行剖析反馈</h3><pre class='fb'>" + html.escape(ex["feedback"]) + "</pre></div>"
            "<div class='col'><h3>优化解（optimized）</h3><pre>" + html.escape(ex["optimized_code"]) + "</pre></div>"
            "</div>"
            "<p class='muted'>该题：优化相对初始解 " + ex["baseline_to_final"] + "×，相对官方参考解 " + ex["reference_to_final"] + "×。</p>"
        )

    return f"""<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>EffiLearner · EffiBench 300 题结果</title>
<style>
*{{box-sizing:border-box}}
body{{font-family:-apple-system,'Segoe UI','Microsoft YaHei',sans-serif;margin:0;background:#f5f6f8;color:#1f2430}}
.wrap{{max-width:1080px;margin:0 auto;padding:28px 20px 60px}}
h1{{font-size:22px;margin:0 0 6px}}
.sub{{color:#667;margin:0 0 24px}}
.tiles{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin-bottom:28px}}
.tile{{background:#fff;border:1px solid #e6e8ee;border-radius:10px;padding:16px}}
.tile-v{{font-size:26px;font-weight:700;color:#2563eb}}
.tile-l{{font-size:13px;color:#667;margin-top:4px}}
h2{{font-size:17px;margin:32px 0 12px}}
.bar-row{{display:flex;align-items:center;gap:10px;margin:6px 0}}
.bar-lab{{width:80px;font-size:12px;color:#556;text-align:right}}
.bar{{flex:1;background:#eef0f4;border-radius:6px;height:20px;overflow:hidden}}
.bar-fill{{height:100%;background:#2563eb}}
.bar-n{{width:36px;font-size:12px;color:#556}}
table{{width:100%;border-collapse:collapse;background:#fff;font-size:13px}}
th,td{{border:1px solid #e6e8ee;padding:6px 8px;text-align:right}}
th{{background:#f0f2f6;position:sticky;top:0}}
td:nth-child(1),th:nth-child(1){{text-align:left}}
td:nth-child(3),th:nth-child(3){{text-align:left}}
.badge{{display:inline-block;padding:2px 8px;border-radius:10px;font-size:12px;color:#fff}}
.badge.ok{{background:#16a34a}}
.badge.bf{{background:#d97706}}
.badge.rf{{background:#dc2626}}
.cols{{display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px}}
.col{{background:#fff;border:1px solid #e6e8ee;border-radius:10px;padding:12px}}
.col h3{{margin:0 0 8px;font-size:13px;color:#334}}
pre{{margin:0;font-size:11.5px;line-height:1.5;overflow:auto;white-space:pre-wrap;word-break:break-word}}
pre.fb{{background:#0f172a;color:#cbd5e1;padding:10px;border-radius:8px}}
.muted{{color:#778;font-size:12px}}
@media(max-width:760px){{.cols{{grid-template-columns:1fr}}}}
</style></head><body><div class="wrap">
<h1>EffiLearner · EffiBench 300 题结果（DeepSeek）</h1>
<p class="sub">数据源：results.csv · 计时口径 E=12 去极值平均 · 加速比 = 耗时之比（&gt;1 表示更快）</p>
<div class="tiles">
{stat_tile(str(total), "总题数")}
{stat_tile(str(n_ok) + "（" + str(round(n_ok * 100 / total)) + "%）", "通过")}
{stat_tile(fmt(med_base), "中位加速 · vs 初始解")}
{stat_tile(fmt(med_ref), "中位加速 · vs 官方参考解")}
{stat_tile(str(n_opt) + "/" + str(n_ok), "选用优化版")}
{stat_tile(str(n_faster) + "/" + str(n_ok), "优化后比初始快")}
{stat_tile(str(n_beat_ref) + "/" + str(n_ok), "最终解比参考解快")}
{stat_tile(str(mem_down) + "/" + str(n_ok), "内存峰值下降")}
</div>
<p class="muted">失败构成：官方参考解自己跑不过 {n_rf} 题；模型初始解跑不过 {n_bf} 题。</p>
<h2>加速比分布（优化 vs 初始解，仅通过题）</h2>
<div class="bar-row" style="max-width:520px">{bars}</div>
<h2>通过题明细（按"vs 初始解加速比"从高到低）</h2>
<table><thead><tr>
<th>题号</th><th>状态</th><th>选用</th><th>参考解(s)</th><th>初始解(s)</th><th>最终解(s)</th><th>vs初始</th><th>vs参考</th><th>峰值内存(B)</th>
</tr></thead><tbody>{''.join(trs)}</tbody></table>
{example}
</div></body></html>"""


def build_summary(rows, ok):
    total = len(rows)
    n_ok = len(ok)
    n_bf = sum(1 for r in rows if r["status"] == "baseline_failed")
    n_rf = sum(1 for r in rows if r["status"] == "reference_failed")
    med_ref = median([num(r.get("reference_to_final")) for r in ok])
    med_base = median([num(r.get("baseline_to_final")) for r in ok])
    n_opt = sum(1 for r in ok if r.get("final_source") == "optimized")
    n_faster = sum(1 for r in ok if (num(r.get("baseline_to_final")) or 0) > 1)
    return f"""# EffiLearner 复现结果（EffiBench 300 题 · DeepSeek）

## 一句话结论

在筛选后的 EffiBench 300 题上，逐行剖析反馈驱动的优化使最终解相对初始解**中位加速 {fmt(med_base)}×**、相对官方参考解**中位加速 {fmt(med_ref)}×**。

## 关键数字

| 指标 | 数值 |
|---|---|
| 总题数 | {total} |
| 通过 | {n_ok}（{round(n_ok * 100 / total)}%）|
| 官方参考解自己跑不过 | {n_rf} |
| 模型初始解跑不过 | {n_bf} |
| 中位加速 · 最终 vs 初始解 | {fmt(med_base)}× |
| 中位加速 · 最终 vs 官方参考解 | {fmt(med_ref)}× |
| 选用优化版 | {n_opt}/{n_ok} |
| 优化后比初始快（>1×） | {n_faster}/{n_ok} |

## 数据在哪

数据在 `../deepseek_300_results/`：

- `results.csv` —— 300 题总表（本报告的数据源）。
- `{{题号}}.json` —— 单题完整记录：`versions.reference/baseline/optimized` 三版评测，`versions.baseline.feedback` 是**逐行剖析反馈**（哪一行最慢/最耗内存）。
- `code_{{题号}}/` —— 该题生成的代码：`baseline.json`（初始解）、`optimized.json`（优化解）。

本目录（`result_viewer/`）：

- `report.html` —— 可视化报告（浏览器直接打开）。
- `summary.md` —— 本文件。
- `make_report.py` —— 重新生成上面两个文件的脚本。

## 逐行剖析示例

见 `report.html` 底部，或直接读 `../deepseek_300_results/{{题号}}.json → versions.baseline.feedback`。
"""


def main():
    rows = load_rows()
    ok = [r for r in rows if r["status"] == "ok"]
    ex = pick_example(ok)
    ex = read_example(ex) if ex else None
    (HERE / "summary.md").write_text(build_summary(rows, ok), encoding="utf-8")
    (HERE / "report.html").write_text(build_html(rows, ok, ex), encoding="utf-8")
    print("Wrote report.html and summary.md into result_viewer/")


if __name__ == "__main__":
    main()
