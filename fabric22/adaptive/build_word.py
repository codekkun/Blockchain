import csv
import statistics
from pathlib import Path
from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from docx.opc.constants import RELATIONSHIP_TYPE as RT

root = Path(__file__).resolve().parent
doc = Document()
sec = doc.sections[0]
sec.page_width, sec.page_height = Inches(8.5), Inches(11)
sec.top_margin = sec.bottom_margin = sec.left_margin = sec.right_margin = Inches(1)
for style in doc.styles:
    if style.type == WD_STYLE_TYPE.PARAGRAPH:
        style.font.name = 'Times New Roman'
        style.font.color.rgb = RGBColor.from_string('141414')
        font = style.element.get_or_add_rPr().rFonts
        font.set(qn('w:eastAsia'), 'Microsoft YaHei')
        for attr in ('asciiTheme', 'hAnsiTheme', 'eastAsiaTheme', 'cstheme'):
            font.attrib.pop(qn('w:'+attr), None)
n = doc.styles['Normal']
n.font.size = Pt(12)
n.paragraph_format.line_spacing = 1.1
n.paragraph_format.space_after = Pt(6)
doc.styles['Title'].font.size = Pt(19)
for border in doc.styles['Title'].element.xpath('./w:pPr/w:pBdr/w:bottom'):
    border.set(qn('w:val'), 'nil')
for name, size in [('Heading 1', 15), ('Heading 2', 13)]:
    s = doc.styles[name]
    s.font.size, s.font.bold = Pt(size), True
    s.paragraph_format.space_before, s.paragraph_format.space_after = Pt(10), Pt(6)
foot = sec.footer.paragraphs[0]
foot.alignment = WD_ALIGN_PARAGRAPH.CENTER
fld = OxmlElement('w:fldSimple')
fld.set(qn('w:instr'), 'PAGE')
foot._p.append(fld)

def p(s, style=None):
    return doc.add_paragraph(s, style)

def h(s):
    doc.add_heading(s, 1)

def sub(s):
    doc.add_heading(s, 2)

def link(paragraph, label, url):
    a = OxmlElement('w:hyperlink')
    a.set(qn('r:id'), paragraph.part.relate_to(url, RT.HYPERLINK, is_external=True))
    run = OxmlElement('w:r')
    prop = OxmlElement('w:rPr')
    color = OxmlElement('w:color')
    color.set(qn('w:val'), '21516F')
    prop.append(color)
    run.append(prop)
    t = OxmlElement('w:t')
    t.text = label
    run.append(t)
    a.append(run)
    paragraph._p.append(a)

def table(headers, rows, widths):
    t = doc.add_table(rows=1, cols=len(headers))
    t.style, t.autofit = 'Table Grid', False
    for col,w in zip(t.columns,widths):
        col.width = Inches(w)
    t.rows[0]._tr.get_or_add_trPr().append(OxmlElement('w:tblHeader'))
    for i, vals in enumerate([headers]+rows):
        row = t.rows[0] if i == 0 else t.add_row()
        row._tr.get_or_add_trPr().append(OxmlElement('w:cantSplit'))
        for j, (cell,value) in enumerate(zip(row.cells,vals)):
            cell.width = Inches(widths[j])
            cell.text = str(value)
            cellp = cell.paragraphs[0]
            cellp.paragraph_format.space_after = Pt(4)
            cellp.paragraph_format.space_before = Pt(3)
            if j:
                cellp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            for run in cellp.runs:
                run.font.size = Pt(11)
                run.bold = i == 0
            if i == 0:
                sh = OxmlElement('w:shd')
                sh.set(qn('w:fill'), 'E7EEF4')
                cell._tc.get_or_add_tcPr().append(sh)
    return t

def read(name):
    with (root/name).open(newline='') as f:
        return list(csv.DictReader(f))

trials = read('validation-trials.csv')
stages = read('validation-stages.csv')
modes = ['10','50','linear','history','feedback']
labels = ['固定 10 笔','固定 50 笔','比例调整','历史选档','积压反馈']
assert len(trials) == 15 and all(x['checked'] == 'True' for x in trials)
def mean(rows,key):
    return statistics.mean(float(r[key]) for r in rows)

doc.add_paragraph('FedChain 自适应区块容量实验', 'Title')
p('策略选择、实验设计、结果解释与结论')
p('我们测试了一个问题。模型更新请求有时多、有时少，Fabric 能否按当前负载调整每个区块的交易数上限，让更多交易得到处理？验证中，自适应策略的整轮总吞吐量均高于固定 10 笔基线。若只看真正生效的模型更新，积压反馈和固定 50 笔的平均表现几乎相同。')

h('一、我们为什么选择这三种策略')
q=p('FedChain 的图 7 研究了交易到达速度和区块容量如何影响链上性能。我们沿用公开仓库的模型上传脚本与智能合约，在本地 Fabric 上进一步测试能否随负载在线调整容量。本文的区块容量指每块最多装多少笔交易。“200 TPS 的输入负载”表示每秒尝试发送 200 笔请求。 ')
link(q,'论文图 7','https://www.vldb.org/pvldb/vol17/p966-hu.pdf#page=11')
sub('比例调整，看请求来得有多快')
p('按最近 TPS 的约 0.2 倍设置容量，再取最接近的 10 笔档位，范围为 10 到 50 笔。例如观察到 200 TPS，就选 40 笔。这个规则容易理解，目的是让高负载时的每个区块容纳更多请求。')
sub('历史选档，看以前在哪一档跑得更好')
q=p('用前期 75 次固定容量测试做一张表。先挑出总吞吐量中位数距离最高值不超过 2% 的候选，再从中选客户端成功吞吐量平均最高的容量。结果是 50、100、150 TPS 选 10 笔，200、250 TPS 选 20 笔。借鉴了 Aqid、Chacko 和 Jacobsen 利用历史性能优化 Fabric 配置的思路，具体查表规则由我们设计。 ')
link(q,'参考研究','https://portal.fis.tum.de/en/publications/utilizing-different-predictive-methods-to-optimize-hyperledger-fa/')
sub('积压反馈，同时看发送速度和未完成请求')
p('低于 125 TPS 时选 10 笔。负载较高时，已发送且尚未完成的请求超过上界就加 10 笔，低于下界就减 10 笔，处于两者之间则保持。以 200 TPS 为例，超过 24 笔就增大容量，少于 8 笔就缩小容量。这项策略试图根据系统当前处理情况调整。')

doc.add_page_break()
h('二、我们怎样做实验')
p('我们在单机上的 Hyperledger Fabric 2.2.15 网络中运行压测。网络有 2 个组织，各有 1 个负责验证和记账的节点，另有 1 个负责交易排序的节点。10 个压测进程持续调用 FedChain 的模型更新接口，请求携带模拟的模型信息。')
p('每轮发送 75 秒，依次经过 50、100、150、200、250 TPS 五档，每档持续 15 秒。同一轮内各策略使用一样的负载顺序，下一轮更换顺序。控制器根据过去约 2 秒的实际发送速率决策。连续两次建议一致，且离上次发起切换至少 5 秒，才提交容量变更。切换期间继续发送请求。容量变更写入链上，打包等候上限全程固定为 4 秒。')
p('我们先跑了 15 次探索实验，再用三种新的负载顺序做了 15 次验证实验。下文主结果采用验证组。固定 10 笔是公开配置的基线，固定 50 笔用于检验自适应策略能否超过较大容量的固定配置。固定 20 笔参加了探索组。')
sub('怎样读懂三个指标')
p('输入 TPS 是每秒尝试发送的请求。Caliper 总吞吐量把成功和失败的请求都计入，按客户端统计的时间计算，超时或等待最后一批回执会拉长计时。')
p('有效吞吐量只数账本上真正生效的更新，整轮统计到最后一个业务区块提交，分母至少为 75 秒。例如两个请求同时读取同一机构的旧记录，第一个更新生效后，第二个仍按旧版本写入。它可以进块，但会被标记为“版本冲突”，模型记录不会被第二次更新。')
p('分段进块吞吐量是某个 15 秒内写入区块的交易数除以 15，包含无效交易。分段有效吞吐量只算该时间内生效的交易。上一段发出的请求可能在下一段进块，因此两列分段结果反映的是负载切换期间的表现。')
sub('我们怎样确认容量真的切换了')
p('从账本读取配置区块，记录容量和生效时间。30 次动态压测共发出 337,800 笔请求，记录到 67 次在线容量变更。验证首轮的积压反馈先后使用 10、20、30、10、20、30 笔，最后一次变更在约 75.6 秒才生效，表明配置提交也需要时间。')

doc.add_page_break()
h('三、整轮结果怎样解释')
rows = []
for m,label in zip(modes,labels):
    a = [r for r in trials if r['mode']==m]
    assert len(a)==3
    rows.append([label, *[f'{mean(a,k):.2f}' for k in ['totalTPS','ledgerTPS','changes']]])
table(['策略','总吞吐量（TPS）','有效吞吐量（TPS）','每轮平均切换次数'],rows,[1.37,1.58,1.73,1.82])
p('表中每个数值均为验证组的三轮平均。总吞吐量与有效吞吐量分别按客户端时间和账本提交时间计算。')
sub('历史选档的总吞吐量最高')
p('历史选档平均达到 147.47 TPS，比固定 10 笔的 142.20 TPS 高 3.70%。它也是切换次数最少的自适应策略，平均每轮 2.33 次。因为相邻负载常被映射到同一容量，它只需要在 10 和 20 笔之间切换。总吞吐量也受最后一个区块的等待影响，这个增幅不能单独归因于处理能力提升。')
sub('积压反馈和固定 50 笔的有效吞吐量接近')
p('两者分别是 13.98 和 13.95 TPS，只差约 0.2%。积压反馈的三轮有效吞吐量分别为 16.01、11.67、14.25 TPS，固定 50 笔分别为 13.87、15.11、12.88 TPS。积压反馈有两轮更高，一轮更低。它平均比固定 10 笔高约 51%，这个百分比依赖较低的基线。')
sub('比例调整跟得快，但切换较多')
p('比例调整的总吞吐量为 147.37 TPS，有效吞吐量为 13.92 TPS。它的有效表现接近固定 50 笔，平均每轮切换 5.33 次。因为它仅根据近期平均 TPS 选档，负载刚变化时，短时间读数可能落到中间档，随后又触发一次切换。')

doc.add_page_break()
h('四、不同 TPS 下，哪一种策略表现更好')
rates = range(50,251,50)
rows = []
for m,label in zip(modes,labels):
    rows.append([label]+[f"{mean([x for x in stages if x['mode']==m and int(x['target'])==r],'validTPS'):.2f}" for r in rates])
table(['目标输入 TPS','50','100','150','200','250'],rows,[1.6,.98,.98,.98,.98,.98])
p('表中是各负载窗口里每秒真正生效的更新数，取三轮平均。')
sub('中等负载下积压反馈领先，最高负载下固定 50 笔领先')
p('50 TPS 时，各策略都接近每秒 5 笔有效交易，差别很小。100、150、200 TPS 时，积压反馈的平均有效吞吐量最高。以 200 TPS 为例，积压反馈有 20.84 笔有效更新每秒，固定 50 笔有 20.31 笔，前者略高。')
p('250 TPS 时，固定 50 笔的进块吞吐量为 240.00 TPS，有效吞吐量为 22.20 TPS，均为最高。积压反馈分别为 220.07 和 16.02 TPS。配置需要先提交才能生效，负载每 15 秒就变化一次，部分扩容可能来不及发挥作用。同一机构的并发写入也会造成冲突。现有数据记录了这些现象，尚无法量出它们各自造成了多少差距。')
h('五、我们得出的结论')
p('第一，基于 FedChain 的公开模型上传代码，我们实现了根据负载在线改变 Fabric 区块容量，并从账本验证了容量实际生效。')
p('第二，在这三种验证负载顺序下，对比固定 10 笔，三种自适应策略平均总吞吐量提高约 3.4% 到 3.7%。对比固定 50 笔，积压反馈的整轮有效吞吐量基本持平。')
p('第三，容量策略的选择取决于负载和评价指标。历史选档在本次实验的总吞吐量均值最高，积压反馈在 100 到 200 TPS 的窗口内平均有效吞吐量较高，固定 50 笔在 250 TPS 表现最好。这些结果来自单机网络和每种策略三轮验证，可作为本地优化依据。')

doc.core_properties.title = 'FedChain 自适应区块容量实验'
doc.save(root/'FedChain 自适应区块容量实验报告.docx')
