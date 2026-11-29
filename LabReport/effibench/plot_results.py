"""Optional plotting only: pip install reportlab. Benchmark itself uses stdlib only."""
from pathlib import Path
import csv,math
from reportlab.graphics.shapes import Drawing,String,Line,Rect
from reportlab.graphics.charts.barcharts import HorizontalBarChart
from reportlab.graphics.charts.legends import Legend
from reportlab.graphics import renderSVG
from reportlab.lib import colors
BASE=Path(__file__).resolve().parent
ROWS=list(csv.DictReader((BASE/'results'/'experiment_results_effilearner.csv').open(encoding='utf-8-sig')))

def plot(kind):
    d=Drawing(1100,850)
    d.add(Rect(0,0,1100,850,fillColor=colors.white,strokeColor=None))
    title='Runtime improvement on the selected 20 tasks' if kind=='time' else 'Python allocation tradeoff on the selected 20 tasks'
    subtitle='x = log2(initial / optimized time); larger is faster' if kind=='time' else 'x = log2(initial / optimized peak Python bytes); negative means MORE memory'
    d.add(String(30,815,title,fontName='Helvetica-Bold',fontSize=23,fillColor=colors.HexColor('#132e43')))
    d.add(String(30,785,subtitle,fontName='Helvetica',fontSize=13,fillColor=colors.HexColor('#496778')))
    rows=list(reversed(ROWS))
    ratios=[float(r['Baseline_to_Optimized']) if kind=='time' else float(r['Baseline_Peak_Bytes'])/float(r['Optimized_Peak_Bytes']) for r in rows]
    chart=HorizontalBarChart()
    chart.x=105;chart.y=90;chart.height=660;chart.width=850
    chart.data=[[math.log2(v) for v in ratios]]
    chart.categoryAxis.categoryNames=[r['Task_ID'] for r in rows]
    chart.categoryAxis.labels.fontName='Helvetica'
    chart.categoryAxis.labels.fontSize=10
    chart.categoryAxis.visibleLabels=False
    chart.valueAxis.valueMin=-2 if kind=='memory' else 0
    chart.valueAxis.valueMax=14 if kind=='memory' else 10
    chart.valueAxis.valueStep=2
    chart.valueAxis.labels.fontSize=10
    chart.bars[0].fillColor=colors.HexColor('#167c80') if kind=='time' else colors.HexColor('#4d65ac')
    chart.bars.strokeWidth=0
    chart.barSpacing=4
    d.add(chart)
    # Exact ratio annotation makes the transformed axis explicit and readable.
    for i,(r,ratio) in enumerate(zip(rows,ratios)):
        y=90+(i+.5)*660/20
        d.add(String(88,y-3,r['Task_ID'],textAnchor='end',fontName='Helvetica',fontSize=10,fillColor=colors.HexColor('#132e43')))
        d.add(String(975,y-3,f'{ratio:.2f}x',fontName='Helvetica',fontSize=10,fillColor=colors.HexColor('#132e43')))
    d.add(String(30,48,'Educational EffiLearner-style reproduction | deliberately simple GPT-authored baselines | E=12 trimmed mean',fontSize=11))
    d.add(String(30,27,'Not an unbiased full-benchmark estimate. Memory is tracemalloc peak allocations, not RSS / paper TMU.',fontSize=11,fillColor=colors.HexColor('#496778')))
    out=BASE/'results'/'figures';out.mkdir(exist_ok=True)
    renderSVG.drawToFile(d,str(out/f'{kind}_comparison.svg'))

if __name__=='__main__':
    plot('time');plot('memory')

