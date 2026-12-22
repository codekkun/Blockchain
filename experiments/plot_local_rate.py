"""Draw two figures solely from the published Local-Rate tables. No external packages."""
from html import escape
from math import ceil
from local_results import PUBLISHED, table

INK = "#162e44"
MUTED = "#496478"
TEAL = "#007669"
BLUE = "#326596"
GOLD = "#b24b1c"
LIGHT = "#e7eef4"
POLICIES = ("Fixed-10","Fixed-50-200ms","Fixed-50-50ms","Dual","Local-Idle","Local-Rate")
NAMES = ("固定 10 · 4 s","固定 50 · 200 ms","固定 50 · 50 ms","Dual","Local-Idle","Local-Rate")


class Figure:
    def __init__(self, title, height):
        self.parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="{height}" '
                      f'viewBox="0 0 1120 {height}" font-family="Segoe UI, Microsoft YaHei, sans-serif">',
                      f"<title>{escape(title)}</title>"]
        self.rect(0,0,1120,height,"white")
        self.label(32,44,title,25,weight=700)

    def label(self,x,y,s,size=15,color=INK,anchor="start",weight=400):
        self.parts.append(f'<text x="{x}" y="{y}" fill="{color}" text-anchor="{anchor}" '
                          f'font-size="{size}" font-weight="{weight}">{escape(str(s))}</text>')

    def rect(self,x,y,w,h,color):
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w:.2f}" height="{h}" fill="{color}" rx="3"/>')

    def line(self,x1,y1,x2,y2,color,dash="none"):
        self.parts.append(f'<line x1="{x1:.2f}" x2="{x2:.2f}" y1="{y1}" y2="{y2}" '
                          f'stroke="{color}" stroke-dasharray="{dash}"/>')

    def svg(self):
        return "\n".join(self.parts+["</svg>", ""])


def comparison(rows):
    d = {(r["scenario"],r["policy"]):r for r in rows}
    plot = Figure("20 → 250 TPS 升峰实验   |   平峰回执与高峰限时登记", 724)
    plot.label(32,75,"每组一轮。平峰统计成功回执 P95，高峰统计 4,000 笔请求中 1 秒内有效提交的比例。",16,MUTED)
    cap = 50*ceil(max(float(d[s,p]["lowP95"]) for s in ("sync","stagger") for p in POLICIES)/50)
    for j,(scenario,name) in enumerate([("sync","同步发送"),("stagger","错开发送")]):
        top = 122+284*j
        plot.label(32,top,name,19,weight=700)
        plot.label(234,top,"平峰 P95（ms）· 越短越好",16,weight=600)
        plot.label(650,top,"高峰按时率 · 越长越好",16,weight=600)
        for k,p in enumerate(POLICIES):
            r = d[scenario,p]
            y = top+35+36*k
            color = TEAL if p=="Local-Rate" else BLUE if p.startswith("Fixed") else GOLD
            plot.label(32,y+5,NAMES[k],16,color,weight=700 if p=="Local-Rate" else 500)
            for x,n,m in ((234,float(r["lowP95"]),cap),(650,float(r["highPct"]),100)):
                plot.rect(x,y-7,290,14,LIGHT)
                plot.rect(x,y-7,n*290/m,14,color)
            plot.label(588,y+5,r["lowP95"],16,INK,"end")
            plot.label(1088,y+5,f'{float(r["highPct"]):.2f}%  ·  {r["highOK"]}',15,INK,"end")
        plot.line(234+290*150/cap,top+15,234+290*150/cap,top+235,MUTED,"3 3")
    plot.label(32,698,f"左侧量程为 0–{cap} ms，虚线为 150 ms。右侧量程为 0–100%，末列列出按时笔数。",15,MUTED)
    return plot.svg()


def timeline(rows, changes):
    plot = Figure("Local-Rate   |   负载升高前后，每块实际装了多少笔？", 620)
    plot.label(32,76,"横轴为相对计划升峰时刻的秒数，圆点表示排序节点切出的业务区块。每行采用同一时间和容量刻度。",16,MUTED)
    def px(t):
        return 120+930*(t+2)/5
    for i,(scenario,label) in enumerate((("sync","同步发送"),("stagger","错开发送"))):
        y = 142+i*230
        plot.label(32,y-27,label,18,weight=700)
        plot.rect(px(0),y,px(3)-px(0),130,"#edf5fb")
        for n in (0,10,30,50):
            plot.label(93,y+135-2.6*n,str(n),14,MUTED,"end")
            plot.line(120,y+130-2.6*n,1050,y+130-2.6*n,LIGHT)
        for sec in range(-2,4):
            plot.label(px(sec),y+154,f"{sec} s",14,MUTED,"middle")
        plot.line(px(0),y-6,px(0),y+130,MUTED)
        for c in changes:
            t = float(c["atMs"])/1000-12
            if c["scenario"]==scenario and -2 <= t <= 3:
                plot.line(px(t),y-6,px(t),y+130,GOLD,"4 3")
        for r in rows:
            t = float(r["cutMs"])/1000-12
            if r["scenario"]==scenario and r["policy"]=="Local-Rate" and -2 <= t <= 3:
                x,yp = px(t),y+130-2.6*int(r["count"])
                color = TEAL if r["high"]=="True" else BLUE
                plot.parts.append(f'<circle cx="{x:.2f}" cy="{yp:.1f}" r="4" fill="{color}"/>')
    for x,color,txt in ((32,BLUE,"低档切块"),(204,TEAL,"高档切块"),(383,GOLD,"虚线为本地模式切换")):
        plot.rect(x,575,14,14,color)
        plot.label(x+23,588,txt,15)
    plot.label(1084,588,"浅色背景为 250 TPS，之前为 20 TPS",15,MUTED,"end")
    return plot.svg()


def render(dest):
    return {"comparison.svg":comparison(table(dest,"scores")),
            "timeline.svg":timeline(table(dest,"cuts"),table(dest,"transitions"))}


if __name__ == "__main__":
    for name, svg in render(PUBLISHED).items():
        (PUBLISHED/name).write_bytes(svg.encode("utf8"))
