"""Create the report's scalable figures from the same tables as the offline demo."""
import argparse
from html import escape
from math import ceil
from statistics import mean

from audit import require
import drain
from compare_study import PUBLISHED, compute, indexed_series, table
from study import POLICIES

INK = "#14294b"
MUTED = "#4e6581"
LINE = "#d4dfef"
BLUE = "#214fc3"
TEAL = "#007565"
RUST = "#ad451d"
LABELS = {"waves": "同步短峰", "stagger": "错峰短峰", "plateau": "连续长峰"}


class Figure:
    """Small SVG writer so offline verification needs only the standard library."""

    def __init__(self, title, info, h):
        self.svg = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1120 {h}" width="1120" height="{h}" '
            'role="img" aria-labelledby="heading info">',
            f'<title id="heading">{escape(title)}</title><desc id="info">{escape(info)}</desc>',
            '<style>text{font-family:Segoe UI,Arial,Microsoft YaHei,PingFang SC,Noto Sans CJK SC,sans-serif;'
            'font-variant-numeric:tabular-nums}</style>',
            '<rect width="100%" height="100%" fill="#ffffff"/>'
        ]
        self.text(24, 41, title, 29, INK, True)
        self.text(24, 76, info, 20, MUTED)

    def text(self, x, y, s, size=20, color=INK, bold=False, anchor="start"):
        self.svg.append(f'<text x="{x:.2f}" y="{y:.2f}" font-size="{size}" fill="{color}" '
                        f'font-weight="{700 if bold else 400}" text-anchor="{anchor}">{escape(str(s))}</text>')

    def rect(self, x, y, w, h, color):
        self.svg.append(f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" fill="{color}"/>')

    def line(self, points, color=LINE, width=1, dashed=False):
        xy = " ".join(f"{x:.2f},{y:.2f}" for x,y in points)
        dash = ' stroke-dasharray="9 5"' if dashed else ""
        self.svg.append(f'<polyline points="{xy}" stroke="{color}" stroke-width="{width}" fill="none"{dash}/>')

    def finish(self):
        return "\n".join(self.svg+["</svg>", ""])


def matrix(choices):
    index = {(r["scenario"], r["policy"]):r for r in choices
             if r["deadlineMs"] == 1000 and r["budgetMs"] == 400}
    fig = Figure("每秒有多少笔登记在一秒内生效？",
                 "每格显示六轮均值和低负载回执 P95 不超过 400 毫秒的轮数。至少五轮达标才能入选。", 526)
    fig.rect(24, 102, 1072, 50, INK)
    fig.text(44, 135, "策略", 21, "white", True)
    for i, s in enumerate(LABELS):
        fig.text(401+i*278, 135, LABELS[s], 21, "white", True, "middle")
    for j, p in enumerate(POLICIES):
        y = 152+52*j
        fig.text(44, y+34, p, 22, INK, True)
        for i, s in enumerate(LABELS):
            r = index[s,p]
            x = 262+278*i
            pick = r["selected"]
            if pick:
                fig.rect(x, y, 278, 52, "#dff5ef")
            color = TEAL if pick else (INK if r["eligible"] else MUTED)
            fig.text(x+116, y+34, f'{r["tps"]:.2f}', 23, color, True, "end")
            fig.text(x+177, y+33, f'{r["passes"]}/6', 20, color, False, "end")
            if pick:
                fig.text(x+199, y+33, "入选", 19, TEAL, True)
            fig.line([(x,y), (x,y+52)])
        fig.line([(24,y+52), (1096,y+52)])
    fig.text(24, 502, "单位为笔/秒。按未舍入的总笔数比较。入选只代表当前场景和预算下的实测结果。", 19, MUTED)
    return fig.finish()


def timeline(directory):
    changes = indexed_series(directory, "changes")
    bins = indexed_series(directory, "seconds")
    fig = Figure("同步短峰第 1 次重复的区块容量与未按时生效笔数",
                 "浅蓝底色为计划高峰。下图按发送秒统计逾期生效、版本冲突及未进块的合计笔数。", 510)

    def x(t):
        return 88 + 11*t

    policies = ("Grace-30", "V1")
    lost = {}
    for policy in policies:
        rows = bins["waves", 1, policy]
        require(len(rows) == 90, "Expected all 90 seconds")
        lost[policy] = [int(r["sent"])-int(r["ok1000"]) for r in rows]
    ymax = max(20, 20*ceil(max(map(max,lost.values()))/20))
    for t in (10,35,65):
        for top in (137, 334):
            fig.rect(x(t), top, 110, 120, "#eaf1fc")
    for start, maximum, steps, label in ((137, 50, [10,30,50], "每块笔数上限"),
                                        (334, ymax, [0, ymax//2, ymax], "未按时生效（笔）")):
        fig.text(24, start-20, label, 20, INK, True)
        for val in steps:
            pos = start+120-120*val/maximum
            fig.text(73, pos+7, val, 17, MUTED, anchor="end")
            fig.line([(x(0),pos),(x(90),pos)])
    for i,(policy,color) in enumerate(zip(policies,(BLUE, RUST))):
        x0 = 740+210*i
        fig.line([(x0,110),(x0+51,110)], color, 4, i == 1)
        fig.text(x0+61,117,policy,20,color,True)
        old = 10
        points = [(x(0),257-old*2.4)]
        for event in changes["waves",1,policy]:
            t = int(event["effectiveMs"])/1000
            count = int(event["count"])
            require(0 <= t <= 90, "Timeline excludes changes outside the selected window")
            points.extend([(x(t), 257-2.4*old),(x(t),257-2.4*count)])
            old = count
        points.append((x(90),257-2.4*old))
        fig.line(points, color, 4, i == 1)
        for t,n in enumerate(lost[policy]):
            h = n*120/ymax
            if h:
                fig.rect(x(t)+i*5,454-h,5,h,color)
    for t in range(0,91,10):
        fig.text(x(t),484,f"{t} s",17,MUTED,anchor="middle")
    return fig.finish()


def paired(comparisons):
    primary, = [r for r in comparisons if r["scenario"] == "waves" and r["base"] == "V1" and
                r["subset"] == "all"]
    differences = list(map(int, primary["countDifferences"].split()))
    require(len(differences) == 6, "Primary contrast requires six pairs")
    fig = Figure("同步短峰下，每轮多完成了多少笔登记？",
                 "每根柱为同批 Grace-30 减去 V1 的一秒内有效登记数。正值表示 Grace-30 完成得更多。", 454)
    minimum = min(0, min(differences))
    maximum = max(0, max(differences))
    left, right = 180, 925
    step = (right-left)/max(1, maximum-minimum)
    zero = left-minimum*step
    for i, d in enumerate(differences):
        y = 127+i*45
        fig.text(24,y+7,f"第 {i+1} 次",20,MUTED)
        fig.line([(left,y),(right,y)])
        color = BLUE if d >= 0 else RUST
        fig.rect(zero+min(0,d)*step,y-10,abs(d)*step,20,color)
        fig.text(zero+d*step+(10 if d >= 0 else -10), y+7, f"{d:+d}" if d else 0, 20, color,
                 True, "start" if d >= 0 else "end")
    fig.line([(zero,101),(zero,380)], INK, 1.5)
    fig.line([(24,390),(1096,390)])
    fig.text(24,427,f'平均差 {mean(differences):+.1f} 笔/轮，折合 {primary["meanDeltaTPS"]:+.2f} 笔/秒。',
             22, INK, True)
    fig.text(1095,427,f'双侧符号翻转检验 p = {primary["signFlipP"]:.5f}',20,MUTED,anchor="end")
    return fig.finish()


def stopping(scores):
    fig = Figure("最后 10 笔的生效时间如何随停发条件变化？",
                 "横线长度表示每轮最后一组有效登记耗时中位数的中位数。右侧列出一秒内生效笔数，八轮共 80 笔。", 465)
    stats = {(r["count"], r["timeout"], r["tail"]):r for r in scores["groups"]}
    maximum = max(1000, max((r["medianLast10Ms"] or 0) for r in scores["groups"]))
    scale = 595/maximum
    fig.text(24, 119, "容量 / 超时", 20, INK, True)
    fig.text(222, 119, "立即停发", 20, RUST, True)
    fig.text(359, 119, "续发两秒", 20, BLUE, True)
    fig.text(767, 119, "耗时（毫秒）", 20, MUTED)
    fig.text(1090, 119, "按时生效", 20, MUTED, anchor="end")
    for i,(n,t) in enumerate(((30,"4s"),(30,"200ms"),(50,"4s"),(50,"200ms"))):
        y = 142+i*69
        fig.line([(24,y),(1096,y)])
        fig.text(24,y+42, f"{n} / {t}", 21, INK, True)
        for k,(tail,color) in enumerate(((0,RUST),(2,BLUE))):
            r = stats[n,t,tail]
            center = y+21+k*26
            count = sum(row["last10OK"] for row in scores["cohorts"]
                        if (row["count"],row["timeout"],row["tail"]) == (n,t,tail))
            fig.text(1090,center+6,f"{count} / 80",19,color,True,"end")
            if r["timedReps"]:
                ms = r["medianLast10Ms"]
                fig.rect(223,center-7,ms*scale,14,color)
                fig.text(235+ms*scale,center+6,f"{ms:g}",18,color,True)
            else:
                fig.text(235,center+6,"无有效样本",18,color)
    fig.line([(223+1000*scale,142),(223+1000*scale,418)], MUTED, 1.4, True)
    fig.text(24,448,"竖虚线为一秒。耗时只统计最终有效的登记，按时笔数以最后 10 笔的完整配额为分母。",19,MUTED)
    return fig.finish()


def history(directory):
    rows = table(directory, "trials")
    peaks = table(directory, "high_intervals")
    gap, onset = 0, 0
    for p, sign in (("Fixed-30", 1), ("V1", -1)):
        trials = [r for r in rows if r["scenario"] == "burst" and r["policy"] == p]
        starts = [r for r in peaks if r["scenario"] == "burst" and r["policy"] == p and
                  float(r["onsetSec"]) == 0]
        require(len(trials) == 3 and len(starts) == 12 and
                all(float(r["seconds"]) == 5 for r in starts), "Incomplete historical series")
        gap += sign*sum(int(r["valid1000"]) for r in trials)
        onset += sign*sum(int(r["valid1000"]) for r in starts)
    return gap, onset


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="regenerate in memory and check all report figures")
    args = parser.parse_args()
    gap, onset = history(PUBLISHED.parent / "dynamic-01")
    print("Historical burst deficit:", gap, "of which", onset, f"({100*onset/gap:.2f}%) in onset windows")
    main_data = compute(PUBLISHED)
    figures = {
        PUBLISHED/"choices.svg": matrix(main_data["choices"]),
        PUBLISHED/"timeline.svg": timeline(PUBLISHED),
        PUBLISHED/"paired.svg": paired(main_data["comparisons"]),
        drain.PUBLISHED/"stopping.svg": stopping(drain.compute(drain.PUBLISHED)),
    }
    for path, svg in figures.items():
        if args.check:
            require(path.read_text(encoding="utf8") == svg, f"Outdated plot: {path.name}")
        else:
            path.write_text(svg, encoding="utf8", newline="\n")
    print("Verified" if args.check else "Wrote", len(figures), "figures")


if __name__ == "__main__":
    main()
