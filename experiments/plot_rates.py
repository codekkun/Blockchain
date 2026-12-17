"""Draw the commit curve and 15 s backlog observations from compare_rates.py output."""
import argparse
import csv
from pathlib import Path
from statistics import mean


def render(rows):
    groups = {}
    for r in rows:
        groups.setdefault((int(r["count"]), int(r["rate"])), []).append(r)
    rates = sorted({rate for _, rate in groups})
    if not all((10, r) in groups for r in (150, 175, 200)) or max(rates) != 250:
        raise ValueError("Use the 150, 175 and 200 TPS sweep with the 250 TPS W4 reference")
    title = "W4 独立写入下的提交速率与未提交量"
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="1100" height="482" viewBox="0 0 1100 482" role="img">',
             f'<title>{title}</title>',
             '<desc>左图按区块容量比较观测窗口内的平均提交速率和各轮读数。右图展示容量 10 笔的平均未提交量随时间的变化。</desc>',
             '<rect width="1100" height="482" fill="white"/>',
             '<g font-family="Arial, Microsoft YaHei, Noto Sans CJK SC, sans-serif">']
    ink, dim, grid = "#132e45", "#445b6c", "#dee6ed"
    blue, teal, orange, violet = "#1c68ad", "#13816c", "#cf5b17", "#8351a6"

    def label(x, y, value, size=15, color=ink, bold=False, anchor="start"):
        weight = 700 if bold else 400
        parts.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" '
                     f'text-anchor="{anchor}" font-weight="{weight}">{value}</text>')

    def line(points, color, width=1, dashed=False):
        coords = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
        dash = ' stroke-dasharray="5 5"' if dashed else ''
        parts.append(f'<polyline points="{coords}" stroke="{color}" stroke-width="{width}" '
                     f'fill="none" stroke-linejoin="round"{dash}/>')

    def point(x, y, color, size=4, solid=True):
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{size}" stroke="{color}" '
                     f'stroke-width="1.5" fill="{color if solid else "white"}"/>')

    def legend(x, color, label_text):
        line([(x,107), (x+25,107)], color, 3)
        label(x+34,112,label_text,15,color,True)

    label(24, 34, title, 23, ink, True)
    label(24, 79, "每秒业务提交量（TPS）", 18, ink, True)
    label(582, 79, "每块 10 笔时，已发送但尚未提交的交易（笔）", 18, ink, True)
    legend(26,blue,"10 笔")
    legend(136,teal,"50 笔")
    label(265,112,"实心点为均值，空心点为各轮读数",14,dim)
    legend(585,blue,"150 TPS")
    legend(730,violet,"175 TPS")
    legend(875,orange,"200 TPS")
    left = lambda r: 84+(r-150)*4.15
    value = lambda t: 372-(t-120)*1.72
    for t in (125,150,175,200,225,250):
        y = value(t)
        line([(67,y),(519,y)],grid)
        label(58,y+5,t,14,dim,anchor="end")
    for r in rates:
        label(left(r),397,r,15,dim,anchor="middle")
    for count,color in [(50,teal),(10,blue)]:
        xy = []
        dx = 3 if count == 50 else -3
        for r in rates:
            sample = [float(a["blockTPS"]) for a in groups.get((count,r),[])]
            if not sample:
                continue
            x, y = left(r)+dx, value(mean(sample))
            xy.append((x,y))
            for i,t in enumerate(sample):
                point(x+(i-(len(sample)-1)/2)*5,value(t),color,3,False)
        line(xy,color,2.5)
        for x,y in xy:
            point(x,y,color)
    label(285,423,"发送目标（TPS）",15,dim,anchor="middle")

    fields = ("startBacklog","after15","after30","after45","endBacklog")
    curves = {r: [mean(float(row[k]) for row in groups[10,r]) for k in fields] for r in (150,175,200)}
    step = max(100, int(max(max(c) for c in curves.values()) / 500 + .99999) * 100)
    right = lambda i: 647+100*i
    backlog = lambda n: 370-234*n/(5*step)
    for i in range(6):
        y = backlog(i*step)
        line([(638,y),(1064,y)],grid)
        label(628,y+5,f"{i*step:,}",14,dim,anchor="end")
    for r,color in [(200,orange),(175,violet),(150,blue)]:
        xy = [(right(i), backlog(n)) for i,n in enumerate(curves[r])]
        line(xy,color,2.5)
        for x,y in xy:
            point(x,y,color)
    for i in range(5):
        label(right(i),397,i*15,15,dim,anchor="middle")
    label(847,423,"预热结束后的观测时间（秒）",15,dim,anchor="middle")
    label(24,463,"每轮观测 60 秒。250 TPS 沿用上一批 W4 实验。175 TPS 仅测 10 笔容量。右图各时刻取同条件各轮均值。",15,dim)
    return "\n".join([*parts,'</g>','</svg>',''])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    with (args.folder/"backlog.csv").open(encoding="utf8", newline="") as f:
        svg = render(list(csv.DictReader(f)))
    (args.folder/"rates.svg").write_text(svg, encoding="utf8")
