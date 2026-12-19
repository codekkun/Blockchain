"""Render paired W3 goodput and actual configuration timelines as self-contained SVGs."""
import argparse
import csv
from html import escape
from pathlib import Path
from statistics import mean

from dynamic import POLICIES

INK = "#122d44"
GRAY = "#486176"
FIXED = "#61839d"
OLD = "#bf5a16"
NEW = "#087666"
GRID = "#dbe5ec"
SCENARIOS = (("long", "持续高峰"), ("burst", "短时突发"))


class Chart:
    def __init__(self, title, height):
        self.items = [f'<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="{height}" '
                      f'viewBox="0 0 1120 {height}" role="img"><title>{escape(title)}</title>',
                      '<rect width="100%" height="100%" fill="white"/>',
                      '<g font-family="Arial, Microsoft YaHei, Noto Sans CJK SC, sans-serif">']
        self.label(26, 38, title, 23, bold=True)

    def label(self, x, y, text, size=15, color=INK, align="start", bold=False):
        self.items.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" '
                          f'text-anchor="{align}" font-weight="{700 if bold else 400}">{escape(str(text))}</text>')

    def rect(self, x, y, w, h, color):
        self.items.append(f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h}" fill="{color}"/>')

    def point(self, x, y, color):
        self.items.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="3.8" fill="white" stroke="{color}" stroke-width="2"/>')

    def line(self, coords, color):
        xy = " ".join(f"{x:.2f},{y:.2f}" for x, y in coords)
        self.items.append(f'<polyline points="{xy}" fill="none" stroke="{color}" stroke-width="2.4" '
                          'stroke-linejoin="round"/>')

    def svg(self):
        return "\n".join(self.items+["</g></svg>", ""])


def comparison(trials):
    chart = Chart("W3 动态实验   /   1 秒内有效提交的登记数（笔 / 秒）", 498)
    chart.label(26, 69, "柱长与右侧数字表示各轮均值，空心圆表示单轮结果。两条轨迹都在 180 秒内发送 27,000 笔。", 15, GRAY)
    for j, (name, title) in enumerate(SCENARIOS):
        x = 28 + j*546
        left = x+99
        chart.label(x, 115, title, 20, bold=True)
        chart.label(x+103, 114, ("1 次 × 60 秒", "4 次 × 15 秒")[j], 15, GRAY)
        for t in (0, 30, 60, 90, 120, 150):
            axis = left+2.27*t
            chart.rect(axis, 135, 1, 278, GRID)
            chart.label(axis, 435, t, 14, GRAY, "middle")
        for i, policy in enumerate(POLICIES):
            values = [float(t["good1000TPS"]) for t in trials if t["scenario"]==name and t["policy"]==policy]
            y = 159 + 56*i
            color = (OLD if policy=="Feedback" else NEW) if i >= 3 else FIXED
            chart.label(x, y+7, "原反馈" if policy=="Feedback" else policy, 16, color, bold=True)
            chart.rect(left, y-10, 2.27*mean(values), 20, color)
            for k, v in enumerate(values):
                chart.point(left+2.27*v, y+(k-(len(values)-1)/2)*6, color)
            chart.label(x+513, y+6, f"{mean(values):.2f}", 16, INK, "end", True)
    chart.label(26, 476, "分子按发送时间归组，从实际发送计至 Org1 有效提交。冲突、未进块和超过 1 秒才生效的请求均不计入。", 15, GRAY)
    return chart.svg()


def timeline(trials, changes, segments):
    chart = Chart("从负载上升到区块容量实际生效", 660)
    chart.label(26, 67, "以 Org1 提交配置块的时间绘制。每行从下到上对应每块上限 10 至 50 笔。R1–R3 为三批独立重复。", 15, GRAY)
    px = lambda sec: 143 + sec*5.17
    for k, (name, title) in enumerate(SCENARIOS):
        y = 102+268*k
        chart.label(26, y+5, title, 18, bold=True)
        chart.rect(px(0), y+18, px(180)-px(0), 193, "#f4f7fa")
        fixed = next(t for t in trials if t["scenario"]==name)
        for s in segments:
            if (s["label"],s["batch"],str(s["rate"])) == (fixed["label"],fixed["batch"],"250"):
                a,b = float(s["startSec"]),float(s["endSec"])
                chart.rect(px(a), y+18, px(b)-px(a), 193, "#d9e9f9")
        for sec in range(0,181,15):
            chart.rect(px(sec),y+18,1,193,GRID)
            chart.label(px(sec), y+232, sec, 14, GRAY, "middle")
        for index, policy in enumerate(("Feedback","V1")):
            color = OLD if not index else NEW
            rows = [t for t in trials if t["policy"]==policy and t["scenario"]==name]
            for n,r in enumerate(rows):
                baseline = y+45+32*(n+3*index)
                chart.label(28,baseline-4,"原反馈" if not index else "V1",14,color,bold=True)
                chart.label(96,baseline-4,f'R{r["rep"]}',14,color)
                points = [(px(0),baseline)]
                last_y = baseline
                for e in changes:
                    if e["label"] != r["label"] or e["batch"] != r["batch"]:
                        continue
                    sec = float(e["effectiveMs"])/1000
                    if sec >= 180:
                        continue
                    x = px(max(0,sec))
                    new_y = baseline - (int(e["count"])-10)*.55
                    points.extend(((x,last_y),(x,new_y)))
                    last_y = new_y
                chart.line(points+[(px(180),last_y)],color)
    chart.rect(143, 628, 21, 13, "#d9e9f9")
    chart.label(172, 640, "高峰 250 TPS，其他时段 100 TPS", 14, GRAY)
    chart.label(1074, 640, "观测窗开始后的时间（秒）", 14, GRAY, "end")
    return chart.svg()


def render(folder):
    def table(name):
        with (folder / (name+".csv")).open(encoding="utf8", newline="") as f:
            return list(csv.DictReader(f))
    trials = table("trials")
    return {"goodput.svg": comparison(trials),
            "timeline.svg": timeline(trials, table("changes"), table("segments"))}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    for name, svg in render(args.folder).items():
        (args.folder / name).write_text(svg, encoding="utf8")
