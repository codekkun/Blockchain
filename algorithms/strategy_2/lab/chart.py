"""Render a standalone comparison from the verified 60 s trials, using only stdlib."""
import argparse
from pathlib import Path

from .verify import RESULTS, group_trials, verify


def chart(cells):
    modes = [("fixed", "固定 10", "#596C85"), ("v001", "原版 v001", "#2A65CA"),
             ("v002", "改进 v002", "#00796B")]
    groups = [(rate, rep) for rate in (100, 200, 300)
              for rep in range(max(len(cells.get((m, rate), [])) for m, _, _ in modes))]
    height = 170 + 126 * len(groups)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="1020" height="{height}" '
             f'viewBox="0 0 1020 {height}" role="img">',
             '<title>排序节点限 0.15 核的全程总进块吞吐、确认延迟与覆盖率</title>',
             '<rect width="100%" height="100%" rx="14" fill="#F6F8FC"/>',
             '<g font-family="Microsoft YaHei, Noto Sans CJK SC, sans-serif">']

    def label(x, y, text, size=16, color="#152A43", bold=False, anchor="start"):
        parts.append(f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" '
                     f'font-weight="{600 if bold else 400}" text-anchor="{anchor}">{text}</text>')

    label(28, 41, "每秒能处理多少笔交易？", 25, bold=True)
    label(985, 39, "Fabric 2.2.15    /    Orderer 0.15 核    /    每轮发压 60 秒",
          16, "#445976", anchor="end")
    for x, title in [(30, "输入 TPS"), (151, "策略"), (290, "总进块 TPS（含排空）"),
                     (737, "平均确认时间"), (895, "确认覆盖率")]:
        label(x, 84, title, 16, "#445976", True)
    scale = 350 / max(200, max(row["total"] for rows in cells.values() for row in rows))
    for i, (rate, rep) in enumerate(groups):
        top = 98 + i * 126
        parts.append(f'<rect x="16" y="{top}" width="988" height="118" fill="white" rx="8"/>')
        label(30, top + 56, rate, 24, bold=True)
        label(30, top + 80, "首轮" if not rep else f"复验 {rep}", 15, "#445976")
        for j, (mode, name, color) in enumerate(modes):
            y = top + 30 + 35 * j
            label(151, y, name, 17, color, True)
            rows = cells.get((mode, rate), [])
            if len(rows) <= rep:
                label(290, y, "无数据")
                continue
            r = rows[rep]
            width = r["total"] * scale
            parts.append(f'<rect x="290" y="{y-14}" width="{width:.1f}" height="15" rx="3" fill="{color}"/>')
            label(round(300 + width), y, f'{r["total"]:.2f}', 16, color, True)
            reliable = r["coverage"] >= .95
            value = "无样本" if r["all_delay"] is None else f'{r["all_delay"]:.3f} s'
            label(835, y, value + ("" if reliable else "*"), anchor="end")
            label(975, y, f'{r["coverage"]:.1%}', 16, "#152A43" if reliable else "#AC4206",
                  anchor="end")
    label(30, height - 31, "每笔业务交易首次进块计一次，含有效和无效交易。* 回执覆盖不足 95%，仅列样本均值，不用来比较延迟。",
          16, "#445976")
    return "\n".join(parts + ["</g>", "</svg>", ""])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", type=Path, default=RESULTS)
    args = parser.parse_args()
    trials = [s for f in sorted(args.results.glob("*/scores.csv")) for s in verify(f.parent)]
    svg = chart(group_trials(trials))
    (args.results / "comparison.svg").write_text(svg, encoding="utf8", newline="\n")
