"""Render the two parts of Peer commit throughput from the four W3/W4 groups."""
import argparse
import csv
from pathlib import Path


def render(groups):
    values = {(int(r["count"]), r["mode"]): r for r in groups}
    if len(groups) != 4 or set(values) != {(b, m) for b in (10, 50) for m in ("W3", "W4")}:
        raise ValueError("Expected the four W3/W4 conditions")
    if any(int(r["rate"]) != 250 or int(r["reps"]) != 3 for r in groups):
        raise ValueError("Expected 250 TPS and three repetitions")
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="960" height="380" viewBox="0 0 960 380" role="img">',
             '<title>W3 与 W4 的业务交易提交速率</title>',
             '<desc>蓝色为有效提交，橙色为无效提交。两段合计为观测窗口内的业务交易提交速率。</desc>',
             '<rect width="960" height="380" fill="white"/>',
             '<g font-family="Arial, Microsoft YaHei, Noto Sans CJK SC, sans-serif" fill="#19334b">']
    blue, orange = "#1467a5", "#ea9044"

    def label(x, y, value, anchor="start", size=16, bold=False):
        weight = 700 if bold else 400
        parts.append(f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}" '
                     f'font-weight="{weight}">{value}</text>')

    def rect(x, y, width, height, color):
        parts.append(f'<rect x="{x:.2f}" y="{y}" width="{width:.2f}" height="{height}" fill="{color}"/>')

    label(26, 35, "每秒提交的业务交易中，有多少笔生效？", size=22, bold=True)
    for x, color, title in [(676, blue, "有效提交"), (813, orange, "无效提交")]:
        rect(x, 21, 14, 14, color)
        label(x+22, 34, title)
    label(26, 65, "输入 250 TPS  ·  每轮连续观测 60 秒  ·  同一条件取三轮均值", size=15)
    for tick in range(0, 251, 50):
        x = 174 + tick*2.14
        rect(x, 104, 1, 218, "#d6dfe9")
        label(x, 95, tick, "middle", 14)
    label(809, 95, "有效 TPS", "end", 15, True)
    label(927, 95, "合计 TPS", "end", 15, True)
    for i, (count, mode) in enumerate(sorted(values)):
        row = values[count, mode]
        valid, total = float(row["validTPSMean"]), float(row["blockTPSMean"])
        if not 0 <= valid <= total:
            raise ValueError("Inconsistent commit rates")
        y = 114 + i*51 + (16 if i >= 2 else 0)
        label(26, y+21, f"{count} 笔")
        label(112, y+21, mode, bold=True)
        rect(174, y, 2.14*valid, 30, blue)
        rect(174+2.14*valid, y, 2.14*(total-valid), 30, orange)
        label(809, y+21, f"{valid:.2f}", "end", 17, True)
        label(927, y+21, f"{total:.2f}", "end", 17)
    rect(26, 211, 901, 1, "#d6dfe9")
    label(26, 355, "W3 循环使用 100 个机构键，W4 每轮使用 18,750 个不同键。停发后才提交的交易不计入图中。", size=15)
    return "\n".join([*parts, "</g>", "</svg>", ""])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    with (args.folder / "groups.csv").open(encoding="utf8", newline="") as source:
        svg = render(list(csv.DictReader(source)))
    (args.folder / "throughput.svg").write_text(svg, encoding="utf8")
