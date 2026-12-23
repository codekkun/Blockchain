"""Figures derived solely from the paired, per-run measurements."""

from math import log10

from cpu015_v31 import ARMS, RATES
from plot_local_rate import BLUE, GOLD, LIGHT, MUTED, TEAL, Figure

COLORS = (GOLD, TEAL, BLUE, "#733990")
NAMES = ("固定 10", "V3.1", "固定 50", "外部策略")
MOTION = ("低载 50", "高峰 250", "回落 50")


def legend(fig):
    for i, (name, c) in enumerate(zip(NAMES, COLORS, strict=True)):
        x = 586 + i * 127
        fig.rect(x, 31, 15, 15, c)
        fig.label(x + 22, 44, name, 16, c, weight=600)


def sweep(out):
    fig = Figure("W1 静态负载   /   Orderer 0.15 核", 761)
    legend(fig)
    fig.label(
        32,
        80,
        "每档 60 秒，点为 3 次实测中位数。含存在背书失败的诊断轮次，确认延迟仅统计有回执的样本。",
        16,
        MUTED,
    )
    idx = {(r["policy"], r["scenario"]): r for r in out["groups"]}

    def panel(x, y, title, key, ticks, log=False):
        fig.label(x - 42, y, title, 18, weight=600)

        def v(a):
            if log:
                return round(
                    y
                    + 225
                    - 183
                    * (log10(max(a, ticks[0])) - log10(ticks[0]))
                    / (log10(ticks[-1]) - log10(ticks[0])),
                    1,
                )
            return round(y + 225 - 183 * a / ticks[-1], 1)

        for tick in ticks:
            yy = v(tick)
            fig.line(x, yy, x + 440, yy, LIGHT)
            fig.label(x - 12, yy + 5, f"{tick:g}", 14, MUTED, "end")

        def u(rate):
            return x + (rate - 50) * 1.76

        for rate in RATES:
            fig.label(u(rate), y + 250, rate, 14, MUTED, "middle")
        if key in ("total", "steady"):
            fig.line(x, v(50), x + 440, v(300), "#96aab8", "5 6")
        for j in [2, 1, 3, 0]:
            c = COLORS[j]
            coords = []
            for rate in RATES:
                value = idx[ARMS[j], f"T{rate:03}"][key]
                if value is None:
                    continue
                coords.append((u(rate), v(value)))
            points = " ".join(f"{a:.1f},{b}" for a, b in coords)
            fig.parts.append(f'<polyline fill="none" stroke="{c}" stroke-width="2.2" points="{points}"/>')
            for a, b in coords:
                fig.parts.append(
                    f'<circle cx="{a:.1f}" cy="{b}" r="{[3, 5, 7, 4][j]}" fill="white" stroke="{c}" stroke-width="2"/>'
                )

    panel(80, 126, "全程进块 TPS   ·   计入排空", "total", [0, 80, 160, 240, 320])
    panel(635, 126, "稳态进块 TPS   ·   第 10–60 秒", "steady", [0, 80, 160, 240, 320])
    panel(
        80,
        421,
        "平均确认延迟（秒）   ·   对数刻度",
        "all_delay",
        [0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 25, 50, 100],
        True,
    )
    panel(635, 421, "有效登记 TPS   ·   仅计 VALID", "valid", [0, 8, 16, 24, 32])
    fig.label(
        560,
        729,
        "横轴为输入 TPS，灰色虚线表示进块速度跟上输入。各档的覆盖率和离散程度见数据表。",
        15,
        MUTED,
        "middle",
    )
    return fig.svg()


def dynamic(out):
    fig = Figure("同一轮内升峰再回落   /   50 → 250 → 50 TPS", 579)
    legend(fig)
    fig.label(
        32,
        80,
        "每段 20 秒，按计划发送阶段归组，条长为三次实测中位数。左图按段独立缩放，右图使用相同刻度。",
        15,
        MUTED,
    )
    fig.label(196, 124, "已确认请求的平均延迟（毫秒）  ↓", 17, weight=600)
    fig.label(667, 124, "1 秒内确认的有效登记（笔 / 秒）  ↑", 17, weight=600)
    for k, phase in enumerate(("low", "peak", "return")):
        g = {r["policy"]: r for r in out["dynamic"] if r["phase"] == phase}
        top = 151 + k * 133
        fig.label(30, top + 42, MOTION[k].split()[0], 19, weight=600)
        fig.label(30, top + 66, MOTION[k].split()[1] + " TPS", 15, MUTED)
        cap = max(1, max((r["delay_s"] or 0) * 1000 for r in g.values()))
        for j, p in enumerate(ARMS):
            c = COLORS[j]
            yy = top + j * 27
            fig.label(101, yy + 13, NAMES[j], 14, c, weight=600)
            for x, val, maximum, places in [
                (196, g[p]["delay_s"] * 1000 if g[p]["delay_s"] is not None else None, cap, 0),
                (667, g[p]["valid_1s_tps"], 26, 2),
            ]:
                width = 319 * (val or 0) / maximum
                fig.rect(x, yy, width, 15, c)
                fig.label(
                    round(x + width + 9, 1),
                    yy + 13,
                    "无样本" if val is None else f"{val:,.{places}f}",
                    14,
                    c,
                    weight=600,
                )
        if k < 2:
            fig.line(30, top + 113, 1080, top + 113, LIGHT)
    return fig.svg()
