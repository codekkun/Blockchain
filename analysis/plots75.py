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
d=root/'results/01_figure7/summary_001'
figs=d/'figures';figs.mkdir(exist_ok=True)
def data(f):return list(csv.DictReader((d/'tables'/f).open(encoding='utf-8-sig')))
a=data('summary.csv')
metrics=['total_block_tps','latency_s','caliper_total_tps','caliper_success_latency_s']
colors=['#164D92','#078478','#C36418','#8349AD','#C32E50']
for j,(key,title,unit) in enumerate(zip(metrics,['发送窗口内的总进块吞吐量','全部链上确认的平均延迟','Caliper 整轮总吞吐量','Caliper 成功交易平均延迟'],['TPS','毫秒','TPS','毫秒'])):
 dual=j in [0,2]
 fig,axs=plt.subplots(2 if dual else 1,1,figsize=(10,8 if dual else 5.8),squeeze=False,gridspec_kw={'height_ratios':[1.4,1]} if dual else {})
 fig.subplots_adjust(left=.11,right=.95,bottom=.16,top=.81 if dual else .75,hspace=.38)
 for h,ax in enumerate(axs[:,0]):
  ax.grid(axis='y',color='#dee6ec');ax.set_axisbelow(True)
  ax.spines[['top','right','left']].set_visible(False)
  ax.spines['bottom'].set_color('#bccad4')
  ax.set_xticks([50,100,150,200,250])
  ax.set_ylabel('与目标之差（TPS）' if h else unit)
  if not h:ax.set_ylim(bottom=0,auto=True)
  else:ax.axhline(0,color='#8292a1',lw=1,ls='--')
  for i,c in enumerate(colors):
   g=[r for r in a if int(r['size'])==10*(i+1)]
   x=[int(r['target_tps']) for r in g]
   scale=1000 if j%2 else 1
   y=[float(r[key+'_mean'])*scale-h*t for r,t in zip(g,x)]
   err=[float(r[key+'_sd'])*scale for r in g]
   ax.errorbar(x,y,yerr=err,label=f'{10*(i+1)} 笔',color=c,marker='os^DP'[i],markersize=10-i if dual else 6,markerfacecolor='none' if dual else c,linewidth=1.8,linestyle=['-','--','-.',':','-'][i],capsize=3)
 axs[0,0].set_ylim(bottom=0)
 assert axs[0,0].get_ylim()[1]>200 if dual else axs[0,0].get_ylim()[1]>450
 axs[-1,0].set_xlabel('目标输入速率（TPS，10 个进程合计）')
 fig.text(.055,.925,title,fontsize=19,color='#122d48',weight='bold')
 fig.legend(*axs[0,0].get_legend_handles_labels(),loc='upper left',bbox_to_anchor=(.05,.902),ncol=5,frameon=False)
 fig.text(.055,.027,'各点为 3 批算术平均，误差线为 ±1 个样本标准差。'+('下图为均值减目标值，部分点完全重合。' if dual else '误差线不表示置信区间。'),fontsize=10,color='#496479')
 fig.savefig(figs/(key+'.png'),dpi=170)
 fig.savefig(root/f'runtime/plot-tmp/check{j}.png',dpi=48)
 plt.close(fig)
rows=[]
for k in metrics:
 g=[r for r in a if r['target_tps']=='200' and r['size'] in ('10','50')]
 for suffix in ['r1','r2','r3','mean']:
  x,y=[float(r[k+'_'+suffix]) for r in g]
  rows.append([k,suffix,x,y,y-x,(y/x-1)*100])
with (d/'tables/change_200.csv').open('w',encoding='utf-8-sig',newline='') as f:
 w=csv.writer(f);w.writerow(['metric','repeat','size10','size50','absolute_change','relative_pct']);w.writerows(rows)
