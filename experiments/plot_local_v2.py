"""Generate two deterministic figures from Local-Rate V2 tables."""

from math import ceil
from statistics import median

from compare_study import table
from local_v2 import DEST
from plot_local_rate import BLUE, GOLD, INK, LIGHT, MUTED, TEAL, Figure

ARMS = (
    ("Fixed-30", "固定 30 · 4 s"),
    ("Fixed-50-50ms", "固定 50 · 50 ms"),
    ("Fixed-50-200ms", "固定 50 · 200 ms"),
    ("Rate-V1", "Local-Rate V1"),
    ("Rate-V2", "Local-Rate V2"),
)


def burst(rows):
    rows = [r for r in rows if r["scenario"] == "burst"]
    cap = ceil(max(float(r["p95"]) for r in rows) / 50) * 50
    f = Figure("四次短峰  |  低载与高载的回执延迟", 480)
    f.label(32, 77, "回执 P95（ms），越低越好。浅色点是 5 次独立重复，竖线和数字为中位数。", 16, MUTED)
    for col, rate in enumerate(("100", "250")):
        x = 218 + 445 * col
        f.label(x, 124, rate + " TPS", 18, weight=700)
        for tick in range(0, cap + 1, 100 if cap <= 600 else 200):
            tx = x + tick * 335 / cap
            f.line(tx, 146, tx, 405, LIGHT)
            f.label(tx, 426, tick, 14, MUTED, "middle")
        for j, (arm, name) in enumerate(ARMS):
            selected = [int(r["p95"]) for r in rows if r["rate"] == rate and r["policy"] == arm]
            y = 168 + 54 * j
            color = TEAL if arm == "Rate-V2" else GOLD if arm == "Rate-V1" else BLUE
            if not col:
                f.label(32, y + 6, name, 17, color, weight=700 if arm == "Rate-V2" else 500)
            f.line(x, y, x + 335, y, LIGHT)
            for k, v in enumerate(selected):
                f.parts.append(
                    f'<circle cx="{x + v * 335 / cap:.2f}" cy="{y + 7 * (k - 2)}" r="4.5" '
                    f'fill="{color}" opacity="0.53"><title>r{k + 1} · {v} ms</title></circle>'
                )
            m = median(selected)
            f.rect(x + m * 335 / cap - 1.5, y - 18, 3, 36, color)
            f.label(x + 401, y + 6, int(m), 18, color, "end", 700)
    f.label(
        32,
        461,
        "每轮按计划请求序号合并同速率时段，仅统计成功回执。按时率和未成功请求另见分组表。",
        15,
        MUTED,
    )
    return f.svg()


def fall(scores, transitions):
    f = Figure("错峰回落  |  从 250 降至 100 TPS 后，控制器何时退出高档？", 625)
    f.label(
        32,
        78,
        "每行代表一次实测，档位已经独立重放核对。零点为发压端计划降速时刻，跨时钟偏移仅作近似诊断。",
        16,
        MUTED,
    )
    f.rect(32, 100, 16, 13, GOLD)
    f.label(56, 112, "高档", 15, MUTED)
    f.rect(123, 100, 16, 13, "#d6eee9")
    f.label(147, 112, "低档", 15, MUTED)
    f.label(992, 113, "高档占时", 15, INK, "end", 600)
    f.label(1085, 113, "切换次数", 15, INK, "end", 600)
    x0 = 200
    for sec in range(0, 16, 3):
        x = x0 + 45 * sec
        f.label(x, 142, f"{sec} s", 14, MUTED, "middle")
        f.line(x, 155, x, 565, LIGHT)
    for j, arm in enumerate(("Rate-V1", "Rate-V2")):
        rows = [r for r in scores if r["scenario"] == "fall" and r["rate"] == "100" and r["policy"] == arm]
        for k, r in enumerate(rows):
            y = 162 + 222 * j + 37 * k
            f.label(32, y + 17, arm + "   第 " + r["rep"] + " 轮", 15, INK)
            f.rect(x0, y, 675, 22, "#d6eee9")
            edges = [a for a in transitions if a["trial"] == r["trial"]]
            up = [float(a["atMs"]) for a in edges if a["high"] == "True"]
            down = [float(a["atMs"]) for a in edges if a["high"] == "False"]
            for left, right in zip(up, down + [30000]):
                a, b = max(left, 15000), min(right, 30000)
                if b > a:
                    f.rect(x0 + (a - 15000) * 0.045, y, (b - a) * 0.045, 22, GOLD)
            f.label(992, y + 17, f"{float(r['highTimePct']):.1f}%", 16, INK, "end")
            f.label(1085, y + 17, r["changes"], 16, INK, "end")
    f.label(
        32,
        603,
        "切换仅在有新请求到达时进行。图中只展示 100 TPS 的 15 秒计分段，省略段末续发的两秒。",
        15,
        MUTED,
    )
    return f.svg()


if __name__ == "__main__":
    scores = table(DEST, "scores")
    (DEST / "burst.svg").write_bytes(burst(scores).encode("utf8"))
    (DEST / "fall.svg").write_bytes(fall(scores, table(DEST, "transitions")).encode("utf8"))
