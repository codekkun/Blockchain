"""Local-Rate V2.1 figures, from the published CSVs only."""

from math import ceil

from compare_study import table
from local_v21 import DEST, LONG, SHORT
from plot_local_rate import BLUE, GOLD, INK, LIGHT, MUTED, TEAL, Figure

KEYS = (
    ("Fixed-30", "固定 30 · 4 s", BLUE),
    ("Fixed-50-200ms", "固定 50 · 200 ms", "#475788"),
    (LONG, "V2-50", TEAL),
    (SHORT, "V2-30", GOLD),
)


def losses(rows):
    f = Figure("同一套负载下，每次重复有多少笔登记未在 1 秒内有效提交？", 530)
    f.label(
        32,
        77,
        "每次重复计分 40,730 笔，含四条轨迹的低载和高峰。每行的五个方格分别对应五次重复。",
        16,
        MUTED,
    )
    f.label(35, 125, "策略", 16, MUTED)
    for k in range(5):
        f.label(265 + k * 120, 125, f"第 {k + 1} 次", 16, MUTED, "middle")
    f.label(912, 125, "合计损失", 16, MUTED, "end")
    f.label(1080, 125, "全程按时率", 16, MUTED, "end")
    for j, (policy, label, color) in enumerate(KEYS):
        y = 145 + j * 73
        f.label(35, y + 34, label, 18, color, weight=650)
        by_rep = {r["rep"]: r for r in rows if r["policy"] == policy}
        for k in range(5):
            r = by_rep[str(k + 1)]
            missing = int(r["sent"]) - int(r["ok"])
            idx = 0 if missing == 0 else 1 if missing <= 40 else 2 if missing <= 203 else 3
            f.rect(211 + k * 120, y, 108, 54, ["#dcf2ed", "#eef2f5", "#ffe8cf", "#963d1a"][idx])
            f.label(265 + k * 120, y + 34, f"{missing:,}", 19, "white" if idx == 3 else INK, "middle", 650)
        s = by_rep["all"]
        f.label(912, y + 34, f"{int(s['sent']) - int(s['ok']):,}", 18, INK, "end", 650)
        f.label(1080, y + 34, f"{float(s['okPct']):.3f}%", 18, INK, "end", 650)
    f.line(32, 444, 1088, 444, LIGHT)
    for j, (s, color) in enumerate(
        zip(("0 笔", "1–40 笔", "41–203 笔", "204 笔及以上"), ("#dcf2ed", "#eef2f5", "#ffe8cf", "#963d1a"))
    ):
        f.rect(35 + j * 230, 469, 22, 15, color)
        f.label(70 + j * 230, 483, s, 16, MUTED)
    f.label(35, 513, "损失包括版本冲突、未进块及有效但逾期的请求。颜色只区分未按时笔数区间。", 14, MUTED)
    return f.svg()


def lag_plot(rows, detail):
    f = Figure("从 250 降至 100 TPS 后，Peer 落后多少块？", 585)
    f.label(
        32,
        76,
        "每条线表示一次重复，落后块数为排序节点高度减两 Peer 中较低的高度。点为采样值，连线辅助阅读。",
        16,
        MUTED,
    )
    left = 91
    scale = 21
    end = ceil(max(int(r["sinceDropMs"]) for r in rows if r["policy"] == SHORT) / 5000) * 5
    scale = min(scale, 750 / (end + 5))
    bottom = 460
    cap = ceil(max(int(r["lag"]) for r in rows if r["policy"] == SHORT) / 50) * 50 or 50
    f.rect(left + 5 * scale, 120, 15 * scale, bottom - 120, "#edf7f6")
    f.label(left + 12.5 * scale, 109, "100 TPS 计分窗口", 15, TEAL, "middle")
    for k in range(6):
        y = bottom - 68 * k
        f.line(left, y, left + (end + 5) * scale, y, LIGHT)
        f.label(left - 12, y + 5, int(cap * k / 5), 15, MUTED, "end")
    for k in range(-5, end + 1, 5):
        x = left + (5 + k) * scale
        f.label(x, 483, k, 15, MUTED, "middle")
        if k in (0, 15, 17):
            f.line(x, 120, x, bottom, MUTED, "4 4")
    colors = ("#006c9a", "#859099", "#9965a4", "#b24b1c", "#007669")
    f.label(867, 126, "V2-30", 18, INK, weight=650)
    f.label(1080, 126, "按时 / 1,500 笔", 15, MUTED, "end")
    for j, color in enumerate(colors):
        r = next(q for q in detail if q["rep"] == str(j + 1) and q["policy"] == SHORT)
        xy = []
        for sample in rows:
            if sample["trial"] != r["trial"] or int(sample["sinceDropMs"]) < -5000:
                continue
            x = left + (5 + int(sample["sinceDropMs"]) / 1000) * scale
            y = bottom - 340 * int(sample["lag"]) / cap
            xy.append(f"{x:.2f},{y:.2f}")
            f.parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="3.5" fill="{color}"/>')
        f.parts.append(
            f'<polyline points="{" ".join(xy)}" fill="none" stroke="{color}" stroke-width="2.6"/>'
        )
        y = 159 + 59 * j
        f.rect(868, y, 15, 15, color)
        f.label(892, y + 14, f"第 {j + 1} 次", 16, INK)
        f.label(1080, y + 14, f"{int(r['ok']):,}", 17, INK, "end", 650)
        f.label(892, y + 36, f"空闲切块 {r['idle']} 次", 14, MUTED)
    f.label(380, 517, "相对计划降速时刻的秒数", 16, MUTED, "middle")
    f.label(32, 556, "第 15 秒计分结束，第 17 秒停止续发。保留停发后的采样点，以观察队列消退。", 15, MUTED)
    return f.svg()


if __name__ == "__main__":
    (DEST / "losses.svg").write_bytes(losses(table(DEST, "totals")).encode("utf8"))
    (DEST / "lag.svg").write_bytes(lag_plot(table(DEST, "lag"), table(DEST, "fall")).encode("utf8"))
