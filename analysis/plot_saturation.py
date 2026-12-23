from pathlib import Path
import sys,os,csv,statistics
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'runtime/plot-deps'))
os.environ['MPLCONFIGDIR']=str(root/'runtime/plot-cache')
import matplotlib as mpl
mpl.use('Agg')
from matplotlib import pyplot as plt,font_manager
font=font_manager.FontProperties(fname='C:/Windows/Fonts/msyh.ttc')
mpl.rcParams.update({'font.family':font.get_name(),'axes.unicode_minus':False,'font.size':11})
b=root/'results/02_saturation/02_coarse/batch_001'
rows=list(csv.DictReader((b/'tables/summary.csv').open()))
fig,axes=plt.subplots(1,3,figsize=(12,4.1),layout='constrained')
x=[int(r['target']) for r in rows]
for ax,k,title,scale in zip(axes,['total','delay','pending'],['稳态总进块 (TPS)','稳态平均确认延迟 (ms)','发送结束时未完成数 (笔)'],[1,1000,1]):
    y=[float(r[k])*scale for r in rows]
    ax.plot(x,y,color='#185282',lw=2)
    if k=='total':ax.scatter(x,[float(r['actual']) for r in rows],marker='+',s=120,c='#15846b',label='实际输入',zorder=5)
    for t,v,r in zip(x,y,rows):
        ax.scatter(t,v,s=62,color='#185282' if r['n']=='3' else '#da6628',zorder=4)
        ax.annotate(f'{v:.1f}',(t,v),xytext=(0,10),textcoords='offset points',ha='center')
    ax.set(xticks=x,xlabel='目标输入 (TPS)',ylim=(0,max(y)*1.25),title=title)
    ax.grid(axis='y',alpha=.2)
    ax.spines[['top','right']].set_visible(False)
axes[0].legend(loc='upper left',frameon=False)
fig.suptitle('容量 10 笔  |  粗搜阶段记录      蓝点 3 轮，橙点仅 2 轮，中断轮已排除',fontsize=14)
fig.savefig(b/'figures/load.png',dpi=175)
