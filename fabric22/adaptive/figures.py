import os,sys,csv,json,statistics as st
from pathlib import Path
os.chdir(Path(__file__).parent)
os.environ['MPLCONFIGDIR']=str(Path('.mpl').absolute())
sys.path.insert(0,'../../../FedChainLab/.deps/plot')
import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
from matplotlib.backends.backend_pdf import PdfPages
import numpy as np
for fn in ('msyh','msyhbd'):fm.fontManager.addfont('C:/Windows/Fonts/'+fn+'.ttc')
navy='#102C43';muted='#496175';teal='#007D70';blue='#2C60CA';orange='#C55F1D'
mpl.rcParams.update({'font.family':'Microsoft YaHei','axes.spines.top':False,'axes.spines.right':False,'axes.spines.left':False,'axes.spines.bottom':False,'font.size':14,'text.color':navy,'xtick.color':muted,'ytick.color':navy,'axes.axisbelow':True,'xtick.major.size':0,'ytick.major.size':0,'axes.unicode_minus':False,'pdf.fonttype':42})
modes=['10','50','linear','history','feedback']
labels=['固定 10 笔','固定 50 笔','按比例调整','历史选档','积压反馈']
colors=['#8799AA','#344D65',orange,blue,teal]
T=list(csv.DictReader(open('validation-trials.csv')));S=list(csv.DictReader(open('validation-stages.csv')))
E=json.load(open('switches.json'))
def avg(key,m,r=None):
 return st.mean(float(a[key]) for a in (T if r==None else S) if a['mode']==m and (r==None or int(a['target'])==r))
def page(n,title,subtitle):
 global fig
 fig=plt.figure(figsize=(16,9),facecolor='white')
 fig.text(.055,.925,'FEDCHAIN    /    FABRIC  2.2.15                                     动态负载实验     /     '+n,color=teal,weight='bold',fontsize=14)
 fig.text(.055,.825,title,fontsize=30,weight='bold')
 fig.text(.055,.76,subtitle,fontsize=16,color=muted)
def save(fn,foot):
 fig.text(.055,.05,foot,fontsize=13,color=muted)
 fig.savefig(fn+'.png',dpi=160);pdf.savefig(fig);plt.close(fig)
pdf=PdfPages('实验图表.pdf')
page('01','历史选档的总吞吐量最高，积压反馈的有效吞吐量与固定 50 笔接近','每种策略测试三轮，每轮 75 秒。条形表示三轮均值，圆点表示单轮结果。')
for j,(key,limit,title) in enumerate([('totalTPS',181,'Caliper 总吞吐量（TPS）'),('ledgerTPS',19,'账本有效吞吐量（TPS）')]):
 ax=fig.add_axes([.155+j*.442,.19,.37,.465]);ax.set_xlim(0,limit);ax.set_ylim(4.55,-.55)
 ax.set_yticks(range(5),labels if j==0 else ['']*5);ax.tick_params(pad=10)
 ax.grid(axis='x',color='#e5ebef');ax.set_title(title,loc='left',pad=16,fontsize=17,weight='bold',color=navy)
 ax.set_xticks([0,30,60,90,120,150] if j==0 else [0,4,8,12,16])
 for i,m in enumerate(modes):
  v=avg(key,m);ax.barh(i,v,color=colors[i],height=.46,alpha=.83)
  for k,r in enumerate(a for a in T if a['mode']==m):ax.scatter(float(r[key]),i+.12*(k-1),color=navy,edgecolors='white',linewidth=1,s=49,zorder=3)
  ax.text(limit*.995,i,f'{v:.2f}',ha='right',va='center',weight='bold',fontsize=14)
save('01-overview','总吞吐量包含失败请求，受尾块等待影响。有效吞吐量仅统计账本验证通过的交易，包含最后一个业务区块的等待时间。')
page('02','200 TPS 时积压反馈领先，250 TPS 时固定 50 笔领先','每个负载持续 15 秒。按区块提交时刻统计各窗口每秒生效的模型更新数，取三轮平均。')
rates=list(range(50,251,50))
ax=fig.add_axes([.08,.16,.52,.495])
for i,m in enumerate(modes):
 vals=[avg('validTPS',m,r) for r in rates]
 ax.plot(rates,vals,lw=3,marker=['s','o','^','D','o'][i],ms=8,color=colors[i],label=labels[i],mec='white')
ax.grid(axis='y',color='#dce5ec');ax.set_xticks(rates);ax.set_ylim(0,25);ax.set_yticks(range(0,26,5));ax.set_xlabel('目标到达速率（TPS）',labelpad=10);ax.set_ylabel('有效吞吐量（TPS）',labelpad=10)
fig.text(.64,.645,'目标到达速率（TPS）',fontsize=16,weight='bold')
for j,r in enumerate(rates):fig.text(.68+.064*j,.57,str(r),ha='center',color=muted)
for i,m in enumerate(modes):
 fig.text(.64,.505-i*.079,labels[i],color=colors[i],weight='bold',fontsize=13)
 for j,r in enumerate(rates):
  v=avg('validTPS',m,r);best=v==max(avg('validTPS',mm,r) for mm in modes)
  fig.text(.68+.064*j,.465-i*.079,f'{v:.2f}',ha='center',fontsize=13,color=colors[i] if best else navy,weight='bold' if best else 'normal')
save('02-load','负载顺序每轮不同。跨窗口提交的交易计入后一窗口，75 秒后提交的尾块只计入整轮统计。该图反映动态切换过程。')
page('03','负载相同，三种策略实际切换区块容量的时机不同','验证组第一轮。上方数字为目标到达速率，阶梯线表示配置区块在 Peer 上提交后的每块交易数上限。')
for i,m in enumerate(modes[2:]):
 a=fig.add_axes([.17,.50-.18*i,.78,.145]);e=E['hold1-'+m]
 for k,r in enumerate(e['rates']):
  a.axvspan(k*15,(k+1)*15,color=['#e6eff5','#f4f7f9'][k%2])
  if i==0:a.text(k*15+7.5,64,str(r)+' TPS',ha='center',weight='bold',fontsize=14)
 xx,yy=zip(*e['switch']);a.step([*xx,77],[*yy,yy[-1]],where='post',lw=3,color=colors[i+2]);a.scatter(xx,yy,color=colors[i+2],s=39,zorder=3)
 a.set_xlim(0,77);a.set_ylim(3,58);a.set_yticks([10,30,50]);a.set_xticks(range(0,76,15));a.tick_params(labelbottom=i==2);a.set_ylabel(labels[i+2],rotation=0,labelpad=47,va='center',color=colors[i+2],weight='bold')
 if i==2:a.set_xlabel('时间（秒）')
save('03-switches','三种策略均从 10 笔开始，打包超时固定为 4 秒。积压反馈的最后一次配置在 75.6 秒生效，此时已结束发送。')
page('04','负载升至 250 TPS 时，固定 50 笔的进块吞吐量最高','按 Peer 提交区块的时刻统计，包含最终被标记为无效的交易。三轮均值，单位为笔 / 秒。')
rates=list(range(50,251,50))
ax=fig.add_axes([.08,.16,.52,.495])
for i,m in enumerate(modes):
 vals=[avg('blockTPS',m,r) for r in rates]
 ax.plot(rates,vals,lw=3,marker=['s','o','^','D','o'][i],ms=8,color=colors[i],label=labels[i],mec='white')
ax.grid(axis='y',color='#dce5ec');ax.set_xticks(rates);ax.set_ylim(0,260);ax.set_yticks(range(0,251,50));ax.set_xlabel('目标到达速率（TPS）',labelpad=10);ax.set_ylabel('进块吞吐量（TPS）',labelpad=10)
fig.text(.64,.645,'目标到达速率（TPS）',fontsize=16,weight='bold')
for j,r in enumerate(rates):fig.text(.68+.064*j,.57,str(r),ha='center',color=muted)
for i,m in enumerate(modes):
 fig.text(.64,.505-i*.079,labels[i],color=colors[i],weight='bold',fontsize=13)
 for j,r in enumerate(rates):
  v=avg('blockTPS',m,r);best=v==max(avg('blockTPS',mm,r) for mm in modes)
  fig.text(.68+.064*j,.465-i*.079,f'{v:.2f}',ha='center',fontsize=13,color=colors[i] if best else navy,weight='bold' if best else 'normal')
save('04-blocks','上一个窗口积压的交易可能在下一个窗口提交。因此，短时进块吞吐量可以高于该窗口的目标到达速率。')
pdf.close()
