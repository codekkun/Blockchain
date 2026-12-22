'use strict';
(() => {
    const $ = sel => document.querySelector(sel);
    const data = window.FEDCHAIN;
    const title = {waves: '同步短峰', stagger: '错峰短峰', plateau: '连续长峰'};
    const help = {
        plateau: '先低负载运行 15 秒，随后是 30 秒高峰，最后回落 45 秒。',
        waves: '十个进程同步发送。三个高峰各持续 10 秒，峰间相隔 15 秒和 20 秒。',
        stagger: '沿用同步短峰的日程与请求内容，十个进程在每个发送周期内错开发送。'
    };
    const policies = {
        'Fixed-30': '每块最多 30 笔，最长等待 4 秒。',
        'Fixed-50': '每块最多 50 笔，最长等待 4 秒。',
        'Fixed-50-200ms': '每块最多 50 笔，最长等待缩短到 200 毫秒。',
        Feedback: '从 10 笔开始，高负载积压时每次增加 10 笔。',
        V1: '高负载积压时直接升到 50 笔，负载回落后降到 10 笔。',
        'Grace-30': '沿用 V1 的扩容规则，峰后暂时保留 30 笔容量。'
    };
    const headings = {
        lesson: ['训练节点集中提交更新，什么时候值得动态调整？', '模拟 100 个节点登记模型版本，每秒请求从 20 笔升至 250 笔。先比八种策略，再看更短的固定超时能否改变结论。'],
        compare: ['哪种配置能让更多模型登记按时生效？', '100 个模拟机构反复登记模型版本。先检查低负载时的回执延迟，再比较期限内生效的登记数量。'],
        replay: ['高峰来临时，区块容量怎么变？', '两种策略分别处理同一组请求。阴影标出计划高峰，阶梯线按观察到配置块的时刻变化。'],
        ledger: ['为什么进了区块，登记还会失败？', '沿着同一机构的交易记录，比较背书时读取的版本和验证前的最新版本，判断写入是否生效。'],
        tail: ['多发两秒，前面的登记会更快生效吗？', '独立补充实验，每秒 100 笔。两组都只统计同样的 900 笔登记，一组随后停发，另一组再发 200 笔。'],
        smoke: ['实际装块笔数会跟着上限变化吗？', '18 秒内发送 1,800 笔登记，切换配置两次。可查看独立短测样本，或导入本机刚完成的实链结果。'],
        method: ['如何公平比较区块配置？', '研究联邦学习场景的链上登记环节，用合成的模型信息触发真实的链码调用、排序与账本验证。']
    };
    const arrow = '<span aria-hidden="true">→</span>';
    const download = '<svg width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 2v10m-4-4 4 4 4-4M3 13v4h14v-4"/></svg>';
    const number = v => v.toLocaleString('zh-CN');
    const fixed = n => n.toFixed(2);
    const signed = n => (n > 0 ? '+' : '') + fixed(n);
    const esc = s => String(s).replace(/[&<>"']/g, k =>
        ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[k]));
    const option = (v, label, current) => `<option value="${esc(v)}"${v === current ? ' selected' : ''}>${esc(label)}</option>`;
    const selected = yes => `aria-pressed="${yes}"`;
    const sec = ms => (ms / 1000).toFixed(3);
    const version = pair => pair.join(' : ');
    let timer;
    const state = {view: 'compare', scenario: 'waves', deadline: 1000, budget: 400, cap: 30, timeout: '4s',
        rep: 1, left: 'Grace-30', right: 'V1', ms: 35000, speed: 2, step: 2, example: 0};
    const scene = () => data.scenarios[state.scenario];
    const deadlineName = () => (state.deadline / 1000) + ' 秒';
    const trace = () => Lab.timeRanges(scene().stages);
    const reps = () => [...new Set(scene().trials.map(t => t.rep))].sort((a, b) => a - b);
    const choosePolicy = p => data.policies.map(v => option(v, v, p)).join('');
    const examples = () => data.cases.filter(c => c.scenario === state.scenario)
        .sort((a, b) => Number(b.policy === 'V1') - Number(a.policy === 'V1'));

    function show() {
        if (!data || data.counts.join() !== Lab.columns.join()) throw Error('数据文件缺失或版本不匹配');
        const n = Object.values(data.scenarios).reduce((a, b) => a + b.trials.length, 0);
        $('nav [href="#tail"]').hidden = !data.tail;
        $('nav [href="#lesson"]').hidden = !data.lesson;
        const id = location.hash.slice(1);
        const home = data.lesson ? 'lesson' : 'compare';
        state.view = Object.hasOwn(headings, id) && (id !== 'tail' || data.tail)
            && (id !== 'lesson' || data.lesson) ? id : home;
        $('#mode').textContent = state.view === 'lesson' ? '升峰实验 · 24 轮' : id === 'smoke' ? '实链短测 · 1 轮' :
            state.view === 'tail' ? '补充实验 · 64 轮' : `主实验 · ${n} 轮`;
        const rev = state.view === 'lesson' ? data.lesson.revision : state.view === 'tail' ? data.tail.revision : data.revision;
        $('#source').textContent = 'Hyperledger Fabric 2.2.15' + (id === 'smoke' ? ' · 短测单独计数' :
            ' · 测量版本 ' + rev.slice(0, 7));
        for (const a of document.querySelectorAll('nav a')) {
            if (a.hash === '#' + state.view) a.setAttribute('aria-current', 'page');
            else a.removeAttribute('aria-current');
        }
        document.title = document.querySelector('nav [aria-current]').textContent + ' · FedChain';
        const [heading, intro] = headings[state.view];
        $('#intro').innerHTML = `<div><h1>${heading}</h1><p>${intro}</p></div>${state.view === 'compare' ?
            `<button id="download" class="outline">${download} 导出本场景 CSV</button>` : ''}`;
        renderFilters();
        render();
        window.scrollTo(0, 0);
    }

    function renderFilters() {
        const id = state.view;
        $('#filters').hidden = id === 'method' || id === 'smoke' || id === 'lesson';
        if ($('#filters').hidden) return;
        const picker = (key, label, choices) =>
            `<div class="filter"><span>${label}</span><div class="toggle" role="group" aria-label="${label}">
            ${choices.map(([v, name]) => `<button data-${key}="${v}" ${selected(v === state[key])}>${name}</button>`).join('')}
            </div></div>`;
        if (id === 'tail') {
            $('#filters').innerHTML = picker('cap', '每块笔数上限', [[30,'30 笔'],[50,'50 笔']]) +
                picker('timeout', '打包超时', [['4s','4 秒'],['200ms','200 毫秒']]) +
                '<p>比较 8 次配对重复，每次只改变停发条件。</p>';
            return;
        }
        const deadlines = [[500, '0.5 秒'], [1000, '1 秒'], [2000, '2 秒']];
        $('#filters').innerHTML = picker('scenario', '负载场景', Object.entries(title)) +
            (id === 'ledger' ? '' : picker('deadline', '生效期限', deadlines)) +
            (id === 'compare' ? `<div class="filter budget">
                <label for="budget">低负载回执 P95 上限</label>
                <div><input type="range" id="budget" min="100" max="1000" step="1" value="${state.budget}">
                <output id="budgetValue" for="budget">${state.budget} ms</output>
                <button data-reset class="link">重置</button></div></div>` : '') +
            (id === 'replay' ? `<label class="filter"><span>配对重复</span>
                <select id="rep">${reps().map(v => option(v, '第 ' + v + ' 次', state.rep)).join('')}</select></label>` : '') +
            (id === 'ledger' && examples().length ? `<label class="filter samples"><span>冲突样本</span>
                <select id="example">${examples().map((c, i) => option(i, `${c.policy} · 第 ${c.rep} 次 · ${c.org}`, state.example)).join('')}</select></label>` : '');
    }

    function render() {
        pause();
        if (state.view === 'lesson') window.renderLesson($('#view'), data.lesson, data.short);
        else ({compare, replay, ledger, method, smoke, tail})[state.view]();
    }

    function dotChart(rows) {
        const values = rows.flatMap(r => r.rounds.map(t => t.tps));
        const lo = Math.min(...values), hi = Math.max(...values);
        const step = [0.5, 1, 2, 3, 5, 10, 20, 30, 50, 100].find(s => Math.ceil(hi / s) - Math.floor(lo / s) <= 5);
        const min = Math.floor(lo / step) * step, max = Math.max(min + step, Math.ceil(hi / step) * step);
        const at = x => (x - min) * 100 / (max - min);
        const ticks = Array.from({length: 1 + Math.round((max - min) / step)}, (_, i) => min + i * step);
        const grid = ticks.map(t => `<i class="gridline" style="left:${at(t)}%"></i>`).join('');
        return `<div class="dots">
            <div class="dotrow axes"><span>策略</span><div class="track">${ticks.map(t =>
                `<span style="left:${at(t)}%">${t}</span>`).join('')}</div><span>均值</span><span>达标</span></div>
            ${rows.map(r => {
                const ts = r.rounds.map(v => v.tps);
                const a = at(Math.min(...ts)), b = at(Math.max(...ts));
                return `<div class="dotrow ${r.selected ? 'win' : r.eligible ? 'admit' : 'miss'}">
                    <span class="policy" title="${policies[r.policy]}">${r.policy}</span>
                    <div class="track" aria-hidden="true">${grid}
                        <i class="stem" style="left:${a}%;width:${b-a}%"></i>
                        ${r.rounds.map((v, i) => `<i class="dot" style="left:${at(v.tps)}%;top:calc(50% + ${(i%3-1)*6}px)"
                            title="第 ${v.rep} 次 · ${fixed(v.tps)} TPS"></i>`).join('')}
                        <i class="diamond" style="left:${at(r.tps)}%" title="均值 ${fixed(r.tps)} TPS"></i>
                    </div><strong>${fixed(r.tps)}</strong>
                    <span class="passes">${r.passes}/${r.rounds.length}${r.selected ? ' ✓' : ''}</span></div>`;
            }).join('')}
        </div>`;
    }

    function choice(rows) {
        const winners = rows.filter(v => v.selected);
        const lead = winners[0];
        const size = rows.filter(v => v.eligible).length;
        const lowest = Math.min(...rows.map(r => r.minimum).filter(Number.isFinite));
        let content;
        if (!lead) content = `<h2>暂无符合条件的策略</h2>
            <p>每种策略都少于五次达到 ${state.budget} ms 的要求。
            ${Number.isFinite(lowest) ? `本场景中，回执预算放宽到 ${lowest} ms 时才有候选。` :
                '当前数据不足以筛选候选策略。'}</p>`;
        else {
            const second = rows.find(r => r.eligible && !r.selected);
            const extra = winners.length > 1 ? '按未舍入的交易数比较，以上策略并列。' :
                second ? `比次位 ${second.policy} 平均每轮多 ${fixed((lead.timely-second.timely)/lead.rounds.length)} 笔按时生效的登记。` :
                '只有这一种策略达到低负载延迟要求。';
            content = `<h2>${winners.map(w => w.policy).join('、')}</h2>
                <div class="big">${fixed(lead.tps)} <small>TPS</small></div>
                <p>${extra}${winners.length === 1 ? ` 该策略达到五轮的最低预算为 ${lead.minimum} ms。` : ''}</p>`;
        }
        return `<aside class="choice">
            <div class="eyebrow">${winners.length > 1 ? '并列入选' : '当前选择'} · ${size} 种符合约束</div>
            <div aria-live="polite">${content}</div>
            <div class="rule">六次重复中至少五次达到回执要求，再按${deadlineName()}内有效 TPS 选出最高者。</div>
            <button class="light" data-pair="Grace-30" data-base="V1">回放新旧策略 ${arrow}</button>
        </aside>`;
    }

    function pairCard() {
        const pairs = Lab.compare(scene(), state.deadline, 'Grace-30', 'V1');
        const avg = name => Lab.mean(pairs.map(r => r[name]));
        const better = pairs.filter(p => p.delta > 0).length;
        const p = Lab.signFlip(pairs.map(r => r.delta));
        const stat = (label, value) => `<div><span>${label}</span><strong>${signed(value)} <small>TPS</small></strong></div>`;
        const primary = state.deadline === 1000 && state.scenario === 'waves';
        return `<section class="paper paired"><h2>峰后保留 30 笔容量，有帮助吗？</h2>
            <p>${primary ? '预设主比较' : '补充比较'} · Grace-30 减去 V1，按同一批次配对。正值表示 Grace-30 在期限内生效的登记更多。</p>
            <div class="stats">${stat('90 秒全程均差', avg('diff'))}${stat('首峰前 5 秒均差', avg('first'))}
            ${pairs[0].later !== null ? stat('后两峰各前 5 秒均差', avg('later')) : ''}
            <div><span>正差次数</span><strong>${better} / ${pairs.length}</strong></div></div>
            <div class="pairlist" aria-label="逐轮配对差">
            ${pairs.map(row => `<button data-pair="Grace-30" data-base="V1" data-rep="${row.rep}">
                第 ${row.rep} 次 <b class="${row.diff < 0 ? 'loss' : ''}">${signed(row.diff)}</b> ${arrow}</button>`).join('')}</div>
            <p class="small">各轮差值单位为 TPS，点击可回放该轮。${primary ?
                `双侧符号翻转检验 p = ${p}，要求零假设下差值符号可交换。仅有六个配对，需结合实际差值判断。` :
                '该对比用于检查场景或期限改变后的表现。'}</p></section>`;
    }

    function tableDetails(rows) {
        return `<section class="paper detail"><h2>逐轮结果与请求去向</h2>
            <p>按实际发送时间划分 90 秒窗口。四类结果合计为实际发出笔数，达标与否只看低负载阶段的成功回执。</p>
            ${rows.map(row => `<details><summary><strong>${row.policy}</strong>
                <span>${policies[row.policy]}</span><b>${fixed(row.tps)} TPS</b></summary>
                <div class="scroll"><table><thead><tr><th>重复</th><th>发出</th><th>按时生效</th><th>逾期生效</th>
                <th>版本冲突</th><th>未进块</th><th>低负载 P95</th><th>切换</th><th>有效 TPS<br>期限内</th><th>回放</th></tr></thead>
                <tbody>${row.rounds.map(t => `<tr><td>${t.rep}${t.error > 5 ? '*' : ''}</td>
                    ${[t.sent, t.timely, t.late, t.mvcc, t.missing].map(x => `<td>${number(x)}</td>`).join('')}
                    <td class="${t.lowP95Ms > state.budget ? 'loss' : ''}">${t.lowP95Ms === null ? '缺失' : t.lowP95Ms+' ms'}</td>
                    <td>${t.changes.length}</td><td>${fixed(t.tps)}</td>
                    <td><button class="link" data-pair="${row.policy}" data-base="${row.policy === 'V1' ? 'Grace-30' : 'V1'}" data-rep="${t.rep}">查看 ${arrow}</button></td></tr>`).join('')}
                </tbody></table></div></details>`).join('')}
            <p class="small">星号表示某段发送速率偏差超过 5%。本页保留所有已通过数据完整性检查的重复。</p>
            </section>`;
    }

    function compare() {
        const rows = Lab.rank(scene().trials, state.deadline, state.budget);
        $('#view').innerHTML = `<div class="compare-grid"><section class="paper ranking">
            <div class="chart-head"><h2>${deadlineName()}内有效吞吐量 <small>TPS</small></h2>
            <span class="legend"><i class="dot"></i>单次重复 <i class="diamond"></i>平均值</span></div>
            <p>${help[state.scenario]}</p>${dotChart(rows)}
            <p class="small">横线表示实测范围，重叠的点纵向错开。达标列表示低负载回执 P95 ≤ ${state.budget} ms 的轮数。</p>
            </section>${choice(rows)}</div>${pairCard()}${data.tail ? tailLink(rows) : ''}${tableDetails(rows)}`;
    }

    function tailLink(rows) {
        const fixed = rows.find(r => r.policy === 'Fixed-30');
        const end = fixed.rounds.map(t => Lab.summarize(t, state.deadline, 89, 90));
        return `<section class="paper"><div class="chart-head"><h2>停止发压可能影响最后一块</h2>
            <a class="outline" href="#tail">查看独立对照 ${arrow}</a></div>
            <p>当前场景中，Fixed-30 共 ${number(fixed.late)} 笔逾期生效，其中
            ${number(Lab.sum(end.map(t=>t.late)))} 笔在最后一秒发出。此处包含全部 90 秒的数据。
            补充实验另用一组固定请求，检验停发条件的影响。</p></section>`;
    }

    const pairTrials = () => [state.left, state.right].map(policy =>
        scene().trials.find(t => t.rep === state.rep && t.policy === policy));

    function plot(trials) {
        const w = Math.max(360, Math.min(1170, $('.replay')?.clientWidth - 48 || innerWidth-100));
        const compact = w < 620;
        const left = compact ? 39 : 66, width = w-left-22, x = s => left + s * width / 90;
        const cap = c => 143 - c * 2.15;
        const counts = trials.map(t => t.bins.map((b, j) => Lab.summarize(t, state.deadline, j, j+1).timely));
        const ceiling = Math.max(300, Math.ceil(Math.max(...counts.flat()) / 100) * 100);
        const y = n => 341 - n * 134 / ceiling;
        const line = (points, i) => `<path d="${points}" stroke="var(--${i ? 'orange' : 'blue'})" stroke-width="${i ? 2.8 : 3.6}"
            ${i ? 'stroke-dasharray="7 4"' : ''} fill="none" stroke-linejoin="round"/>`;
        const axis = (ticks, scale) => ticks.map(n => `<path d="M${left} ${scale(n)}h${width}" stroke="#d4deea"/>
            <text x="${left-9}" y="${scale(n)+5}" text-anchor="end">${n}</text>`).join('');
        const step = w < 400 ? 30 : compact ? 15 : 10;
        return `<svg id="timeline" role="img" viewBox="0 0 ${w} 381" aria-label="按配置块观测时间画出的区块笔数上限和每秒发出后按时生效的交易数">
            ${trace().filter(p => p.rate === 250).map(p => `<rect x="${x(p.start)}" y="22" width="${x(p.end)-x(p.start)}" height="319" fill="#eaf0fb"/>`).join('')}
            <text x="5" y="15" class="chart-label">区块笔数上限</text>
            <text x="5" y="186" class="chart-label">每秒发出后按时生效的笔数</text>
            ${axis([10, 30, 50], cap)}${axis([0, ceiling/2, ceiling], y)}
            ${trials.map((t, i) => {
                const path = `M${left} ${cap(Lab.at(t, 0))}` + t.changes.filter(e => e.effective > 0 && e.effective < 90000)
                    .map(e => `H${x(e.effective/1000)}V${cap(e.count)}`).join('') + `H${x(90)}`;
                return line(path, i) + line(counts[i].map((v, j) => `${j ? 'L' : 'M'}${x(j+.5)} ${y(v)}`).join(''), i);
            }).join('')}
            ${Array.from({length: 1+90/step}, (_, i) => `<text x="${x(i*step)}" y="367" text-anchor="middle">${i*step}s</text>`).join('')}
            <line id="cursor" x1="0" x2="0" y1="22" y2="344" stroke="#182a43" stroke-width="1.6"/>
            <rect x="${left}" y="18" width="${width}" height="327" fill="transparent" style="cursor:crosshair" id="seekarea"/>
        </svg>`;
    }

    function showSecond() {
        const ms = state.ms, second = Math.floor(ms/1000);
        $('#time').textContent = sec(ms) + ' s';
        $('#slider').value = ms;
        $('#slider').setAttribute('aria-valuetext', sec(ms) + ' 秒');
        const hit = $('#seekarea');
        $('#cursor').setAttribute('transform', `translate(${hit.x.baseVal.value+hit.width.baseVal.value*ms/90000} 0)`);
        const rate = trace().find(p => p.start <= second && second < p.end).rate;
        $('#cohort').textContent = `第 ${second} 至 ${second+1} 秒发出 · 目标 ${rate} TPS`;
        $('#totals').innerHTML = pairTrials().map((t, i) => {
            const b = Lab.summarize(t, state.deadline, second, second+1);
            const cap = Lab.at(t, ms);
            return `<div class="metricrow line${i}"><b>${t.policy}</b><strong>${cap} 笔 / 块</strong>
                <span>发出 <b>${b.sent}</b></span><span>按时 <b>${b.timely}</b></span>
                <span>逾期 <b>${b.late}</b></span><span>冲突 <b>${b.mvcc}</b></span><span>未进块 <b>${b.missing}</b></span></div>`;
        }).join('');
        document.querySelectorAll('[data-jump]').forEach(b => {
            const tr = b.closest('tr');
            if (tr) tr.classList.toggle('highlight', +b.dataset.jump === ms);
        });
    }

    function pause() {
        clearInterval(timer);
        timer = null;
        if ($('#play')) $('#play').textContent = '▶ 播放';
    }

    function seek(ms) {
        state.ms = Math.max(0, Math.min(ms, 89999));
        showSecond();
    }

    function play() {
        if (timer) return pause();
        if (state.ms >= 89999) seek(0);
        const start = performance.now(), origin = state.ms;
        $('#play').textContent = 'Ⅱ 暂停';
        timer = setInterval(() => {
            const ms = origin + Math.round((performance.now()-start)*state.speed);
            seek(ms);
            if (ms >= 89999) pause();
        }, 100);
    }

    function eventTable(trials) {
        const events = trials.flatMap((t, i) => t.changes.map(e => ({i, policy: t.policy, ...e})))
            .sort((a, b) => a.effective - b.effective);
        return `<section class="paper"><h2>从控制决策到配置生效</h2>
            ${events.length ? `<p>点击生效时刻定位到图中。输入速率与在途数取自触发决策时的观测，区块号属于各自的试验轮次。</p>
            <div class="scroll"><table><thead><tr><th>策略</th><th>决策时刻</th><th>输入 TPS</th><th>在途请求</th>
            <th>笔数上限</th><th>配置块</th><th>生效时刻</th><th>耗时</th></tr></thead><tbody>
            ${events.map(e => `<tr><td class="line${e.i}">${e.policy}</td><td>${sec(e.decision)} s</td>
                <td>${fixed(e.rate)}</td><td>${e.q}</td><td>${e.current} → ${e.count}</td><td>#${e.block}</td>
                <td><button class="link" data-jump="${e.effective}">${sec(e.effective)} s ↗</button></td>
                <td>${e.effective-e.decision} ms</td></tr>`).join('')}</tbody></table></div>` :
                '<p>本轮选择的两种策略均未执行配置切换。</p>'}</section>`;
    }

    function replay() {
        const trials = pairTrials();
        const links = examples().map((c, i) => +c.rep === state.rep && trials.some(t => t.policy === c.policy) ?
            `<button class="link" data-case="${i}">核验 ${c.policy} 在 ${sec(c.transactions[2].sentMs)} s 发出的冲突交易 ${arrow}</button>` : '');
        $('#view').innerHTML = `<section class="paper replay">
            <div class="selectors">
                ${trials.map((t,i) => `<label class="line${i}"><i class="line"></i><select id="${i ? 'right' : 'left'}"
                    aria-label="对比策略 ${i+1}">${choosePolicy(t.policy)}</select></label>`).join('')}
                <span><i class="band"></i> 高峰 250 TPS</span>
                <div class="jumps">${trace().filter(p => p.rate === 250).map((p,i) =>
                    `<button class="link" data-jump="${p.start*1000}">峰 ${i+1} · ${p.start}s</button>`).join('')}</div>
            </div>
            <div class="scroll plot">${plot(trials)}</div>
            <div class="player">
                <button id="play" class="primary">▶ 播放</button>
                <output id="time" for="slider"></output>
                <input id="slider" aria-label="定位到观测时间" type="range" min="0" max="89999" step="1">
                <button id="prev" aria-label="后退一秒" class="link">−1 s</button>
                <button id="next" aria-label="前进一秒" class="link">+1 s</button>
                <select id="speed" aria-label="速率">${[1, 2, 5, 10].map(v => option(v, v + '×', state.speed)).join('')}</select>
            </div>
            <div class="dynamic"><h3 id="cohort"></h3><div id="totals"></div></div>
            ${links.join('')}
            <p class="small">笔数上限取光标时刻的值。每秒统计按请求发出时刻归组，结果允许稍后才返回。生效期限为 ${deadlineName()}。${help[state.scenario]}</p>
            </section>${eventTable(trials)}`;
        showSecond();
    }

    function ledger() {
        const example = examples()[state.example];
        if (!example) {
            $('#view').innerHTML = '<section class="paper">该场景暂无可展示的冲突样本。</section>';
            return;
        }
        const txs = example.transactions;
        const step = Math.min(state.step, txs.length-1);
        const tx = txs[step], result = Lab.inspect(tx);
        const verifyText = result.verified ? '与账本记录一致' : '与账本记录不符';
        const tag = result.valid ? '写入生效' : '版本冲突';
        const stages = [['背书时读取', tx.read], ['验证前最新版本', tx.before], ['验证后保留版本', result.after]];
        $('#view').innerHTML = `<section class="paper ledger">
            <div class="chart-head"><h2>机构 ${esc(example.org)} 的版本变化</h2><span class="hint">区块号 : 块内序号</span></div>
            <p>${title[example.scenario]} · ${example.policy} · 第 ${example.rep} 次重复 · 交易按账本顺序排列，点击任一行即可核验。</p>
            <div class="casegrid"><div class="scroll"><table class="txs"><thead><tr><th>交易位置</th><th>读版本</th><th>验证结果</th></tr></thead>
            <tbody>${txs.map((t,i) => `<tr data-row="${i}" ${i === step ? 'class="highlight"' : ''}>
                <td><button data-step="${i}" ${selected(i===step)} class="link">#${version(t.position)}</button></td>
                <td>${version(t.read)}</td><td class="${t.code ? 'loss' : 'success'}">${t.code ? '冲突 11' : '有效 0'}</td></tr>`).join('')}</tbody></table></div>
            <div class="inspection" aria-live="polite">
                <div class="chart-head"><h3>交易 #${version(tx.position)}</h3>
                    <b class="${result.valid ? 'success' : 'loss'}">${tag}</b></div>
                <div class="steps">${stages.map(([label, v], i) => `<div>
                    <span>${label}</span><strong>${version(v)}</strong></div>${i < 2 ? arrow : ''}`).join('')}</div>
                <p>${result.valid ? '读版本与验证前的最新版本相同。本次写入生效，版本更新为这笔交易的位置。' :
                    '背书时读到的版本已过期。另一笔交易先更新了这个机构键，本次交易进了区块，却没有覆盖最新值。'}</p>
                <div class="verification">按版本推算的验证代码为 ${result.code}，${verifyText}。</div>
                <div class="walk">
                    <button class="outline" data-step="${step-1}" ${step===0?'disabled':''}>← 上一笔</button>
                    <span>${step+1} / ${txs.length}</span>
                    <button class="outline" data-step="${step+1}" ${step===txs.length-1?'disabled':''}>下一笔 →</button>
                </div>
            </div></div>
            <div class="trace"><span>发出 ${sec(tx.sentMs)} s</span><span>观察到提交 ${sec(tx.commitMs)} s</span>
                <span>交易 ID</span><code>${esc(tx.txid)}</code></div>
            ${tx.sentMs >= 0 && tx.sentMs < 90000 ? `<button class="link" data-pair="${example.policy}" data-base="${example.policy === 'V1' ? 'Grace-30' : 'V1'}" data-rep="${example.rep}" data-time="${tx.sentMs}">回放这笔交易发出时的负载 ${arrow}</button>` : ''}
            </section>
            <section class="paper"><h2>这段记录能说明什么？</h2>
                <p>每个场景、每个策略至多保留一段可追溯的冲突样本。所选记录用于解释状态为什么没变，无法用来估算冲突率。完整的交易分类和统计见策略对比页。</p>
                <p>复核文件位于 <code>docs/results/reserve-01/cases.json</code>。对应批次为 <code>${esc(example.batch)}</code>，轮次为 <code>${esc(example.label)}</code>。</p>
            </section>`;
    }

    let imported = null;
    function tail() {
        const {pairs, totals:[stop, more]} = Lab.stopping(data.tail.trials, state.cap, state.timeout);
        const delta = n => (n>0 ? '+' : '') + n;
        const range = t => t.last10Valid ? (t.last10MinBlockSize === t.last10MaxBlockSize ?
            t.last10MinBlockSize : t.last10MinBlockSize + '–' + t.last10MaxBlockSize) : '无';
        const ms = t => t.last10MedianMs ?? '无';
        const bar = (name, key) => `<div class="tail-row"><b>${name}</b>
            <div class="tencells">${pairs.map(p => `<div>
            <div class="well"><i style="height:${p[key].last10OK*10}%"></i></div>
            <strong>${p[key].last10OK}</strong></div>`).join('')}</div></div>`;
        const diff = [['全部 900 笔', 'all'], ['前 890 笔', 'first'], ['最后 10 笔', 'last']];
        $('#view').innerHTML = `<section class="paper tail-study">
            <div class="chart-head"><h2>最后 10 笔中，有多少在一秒内生效？</h2>
            <span class="legend">每列为一次配对 · 单位为笔</span></div>
            <p>十个进程各自发出的第 130 笔组成最后一组。图中数字为按时生效的笔数，满格为 10 笔。</p>
            <div class="tail-grid">
            <div class="tail-bars"><div class="tail-row labels"><b>重复</b>
            <div class="tencells">${pairs.map(p=>`<span>${p.rep}</span>`).join('')}</div></div>
            ${bar('立即停发', 'stop')}${bar('续发两秒', 'more')}</div>
            <div class="tail-count"><h3>八次累计按时生效笔数</h3>
            <div class="scroll"><table><thead><tr><th>每轮范围</th><th>停发</th><th>续发</th><th>差值</th></tr></thead>
            <tbody>${diff.map(([name,k]) => `<tr><td>${name}</td><td>${number(stop[k])}</td><td>${number(more[k])}</td>
            <td><strong>${delta(more[k]-stop[k])}</strong></td></tr>`).join('')}</tbody></table></div>
            <p class="small">差值取续发减去停发。前 890 笔与最后 10 笔相加得到每轮全部 900 笔。</p></div></div>
            </section>
            <section class="paper"><h2>最后 10 笔所在的区块装满了吗？</h2>
            <p>只看最终有效的登记，按最后一组所在的数据块统计装块笔数，横跨不同大小的块时显示范围。耗时取这组从发送到观察到生效的中位数。</p>
            <div class="scroll"><table><thead><tr><th>重复</th><th>停发装块</th><th>续发装块</th><th>停发耗时 (ms)</th><th>续发耗时 (ms)</th>
            <th>前 890 笔差值</th><th>最后 10 笔差值</th><th>总差值</th></tr></thead><tbody>
            ${pairs.map(p => `<tr><td>第 ${p.rep} 次</td><td>${range(p.stop)}</td><td>${range(p.more)}</td>
            <td>${ms(p.stop)}</td><td>${ms(p.more)}</td><td>${delta(p.first)}</td><td>${delta(p.last)}</td><td>${delta(p.delta)}</td></tr>`).join('')}
            </tbody></table></div>
            <p class="small">每组观测共 7,200 笔。停发组最终生效 ${number(stop.valid)} 笔，续发组最终生效 ${number(more.valid)} 笔。
            两组共有 ${stop.outside+more.outside} 笔在计划时间窗外发出，仍按预定序号计分。</p></section>
            <section class="paper"><h2>为什么单独改变停发时间？</h2>
            <p>预热 400 笔加上参与计分的 900 笔，共 1,300 笔。每块最多 30 笔时，如果前面的块都装满，最后就会剩 10 笔。此时停发，排序节点可能要等到打包超时。若后面还有登记到达，旧请求可能更早随满块提交。</p>
            <p>改变上方的容量和超时，检查差异是否集中在最后 10 笔。这组实验只解释恒定输入下的结束条件，独立于主实验的 108 轮。可运行 <code>python experiments/drain.py check</code> 复核全部 64 轮。</p>
            </section>`;
    }

    function smokeChart(z) {
        const width = Math.max(355, Math.min(1150, innerWidth-132)), left = 36;
        const span = width-left-24, bottom = 215, top = 46;
        const step = span / z.points.length;
        const y = n => bottom-n*(bottom-top)/50;
        let i = 0;
        const labels = z.groups.map((g,k) => {
            const x = left+i*step, w = g.sizes.length*step;
            i += g.sizes.length;
            if (!g.sizes.length) return '';
            const label = w < 117 ? g.count+' 笔' : `上限 ${g.count} 笔`;
            return `<line x1="${x}" x2="${x+w}" y1="${y(g.count)}" y2="${y(g.count)}" stroke="#b94616" stroke-width="2" stroke-dasharray="5 3"/>
                ${k ? `<line x1="${x}" x2="${x}" y1="31" y2="${bottom}" stroke="#8c9fbc" stroke-dasharray="3 3"/>` : ''}
                ${w >= 45 ? `<text x="${x+w/2}" y="19" text-anchor="middle" class="chart-label">${label}</text>` : ''}`;
        }).join('');
        return `<svg id="blocks" viewBox="0 0 ${width} 249" role="img" aria-label="每根柱表示一个数据块，按区块号从小到大排列">
            ${[0,10,30,50].map(n => `<text text-anchor="end" x="27" y="${y(n)+5}">${n}</text><path d="M${left} ${y(n)}h${span}" stroke="#d4deea"/>`).join('')}
            ${z.points.map((v,j) => `<rect x="${left+j*step}" y="${y(v.size)}" width="${step*.84}" height="${bottom-y(v.size)}"
                fill="${v.phase === 1 ? '#067566' : '#2454cc'}"><title>区块 #${v.h} · ${v.size} 笔 · ${sec(v.commit)} s</title></rect>`).join('')}
            ${labels}<text x="${left}" y="240">#${z.points[0].h}</text>
            <text text-anchor="end" x="${width-14}" y="240">#${z.points.at(-1).h}</text></svg>`;
    }

    function worldState(model) {
        if (!model) return '';
        const [before, after] = model.versions;
        const item = r => `进程内序号 ${r.seq}（区块 ${r.height}，块内序号 ${r.index}）`;
        return `<section class="paper readback"><h2>两个节点查到了哪一版模型？</h2>
            <p>发压结束后，分别在两个组织的节点调用 <code>GetLocalModelMetaInfo</code>，查询模拟机构
            <strong>${model.org}</strong>。按账本顺序，其最后两笔有效登记依次为${item(before)}和${item(after)}。</p>
            <div class="scroll"><table><thead><tr><th>来源</th><th>进程内序号</th><th>当前模型标识</th><th>前一版标识</th></tr></thead>
            <tbody><tr><td>有效交易重放</td><td>${after.seq}</td><td><code>${after.id}</code></td><td><code>${before.id}</code></td></tr>
            ${model.replies.map(r => `<tr><td>Org${r.peer} 节点查询</td><td>${r.seq}</td>
            <td><code>${r.current}</code></td><td><code>${r.previous}</code></td></tr>`).join('')}</tbody></table></div>
            <p class="small">两个节点返回的标识与账本记录一致。标识由实验种子、进程号和请求序号生成，用于追踪模拟登记。它不表示模型精度，也不能验证模型文件内容。</p>
            </section>`;
    }

    function smoke() {
        const z = imported || Lab.readSmoke(data.smoke);
        const values = [['最终生效',z.valid], ['版本冲突',z.mvcc], ['未进块',z.missing], ['成功回执 P95',z.p95 === null ? '缺失' : z.p95+' ms']];
        $('#view').innerHTML = `<section class="paper">
            <div class="chart-head"><h2>${imported ? '本地导入的短测' : '内置实测样本'} <small>${z.revision}${z.modified ? ' · 采集时有未提交改动' : ''}</small></h2>
            <div class="loadfile">
                ${imported ? '<button class="link" id="restore">恢复内置样本</button>' : ''}
                <button id="import" class="primary">导入短测 JSON</button>
                <input type="file" id="upload" accept=".json,application/json" hidden>
            </div></div>
            <p id="upload-error" role="alert"></p>
            <div class="stats">${values.map(([k,v]) => `<div><span>${k}</span><strong>${typeof v === 'number' ? number(v) : v}</strong></div>`).join('')}</div>
            <h3>按账本顺序查看 ${z.points.length} 个数据块</h3>
            <p>每根柱是一块的交易笔数。橙色虚线表示配置上限，竖线标记两次切换。</p>
            <div class="blockchart">${smokeChart(z)}</div>
            <div class="scroll"><table><thead><tr><th>阶段</th><th>笔数上限</th><th>打包超时</th><th>数据块数</th>
            <th>平均笔数</th><th>最大笔数</th><th>有效交易</th><th>配置块</th><th>生效时刻</th></tr></thead>
            <tbody>${z.groups.map((g,i) => `<tr><td>${['初始','调大容量','恢复原值'][i]}</td>
            <td>${g.count}</td><td>${g.timeout} ms</td><td>${g.sizes.length}</td>
            <td>${g.sizes.length ? fixed(Lab.mean(g.sizes)) : '无'}</td><td>${g.sizes.length ? Math.max(...g.sizes) : '无'}</td>
            <td>${g.valid}</td><td>${i ? '#'+g.height : '起始'}</td><td>${i ? sec(g.observed)+' s' : '0 s'}</td></tr>`).join('')}</tbody></table></div>
            <p class="small">交易数包含 2 秒预热。P95 只统计预热后 16 秒内发起的成功调用。本页同时改变容量与打包超时，只用于展示配置能否实际生效。</p>
            </section>
            ${worldState(z.model)}
            <section class="paper"><h2>怎样换成自己的实测结果？</h2>
            <p>先按仓库里的 <code>experiments/RESERVE.md</code> 准备 Linux 或 WSL2 环境。在仓库根目录运行 <code>bash experiments/linux.sh quick.py</code>，等待终端输出报告路径。部署和对账另需时间。</p>
            <p>点击上方“导入短测 JSON”，选择 <code>short-replay.json</code>。浏览器在本机核对请求配额、配置顺序和区块位置并重算指标，无法独立证明文件来源。数据不会上传，刷新后恢复内置样本。</p>
            </section>`;
    }

    async function loadSmoke(file) {
        if (!file) return;
        const picker = $('#upload');
        try {
            if (file.size > 512*1024) throw Error('文件大于 512 KB，请确认选择的是短测结果。');
            const contents = await file.text();
            if (picker !== $('#upload')) return;
            imported = Lab.readSmoke(JSON.parse(contents));
            smoke();
        } catch (error) {
            if (picker !== $('#upload')) return;
            $('#upload-error').textContent = '未替换当前样本。' +
                (error instanceof SyntaxError ? '文件内容不是有效的 JSON。' : error.message);
            picker.value = '';
        }
    }

    function method() {
        const scenes = Object.values(data.scenarios);
        const trials = scenes.flatMap(s => s.trials);
        const stats = [
            ['实测请求（含预热）', number(data.requests)],
            ['观测期实际发出', number(Lab.sum(trials.map(t => Lab.summarize(t,1000).sent)))],
            ['在线配置切换', number(Lab.sum(trials.map(t => t.changes.length)))],
            ['偏差超过 5% 的轮次', number(trials.filter(t => t.error > 5).length)]
        ];
        $('#view').innerHTML = `${data.lesson ? `<section class="paper"><h2>课堂演示 · 固定配置够用吗？</h2>
            <p>FedChain 在链下训练和保存模型，在链上登记模型信息。课堂演示把高峰末尾的 100 笔看作本轮最终提交，每个模拟节点取一笔。截止时间指高峰结束后等待多久再统计。观察到有效写入才计入，不能用旧版本补位。该项为补充分析，不参与排名，未执行真实聚合。</p>
            <p>独立测试六种固定配置与两种动态策略。十个进程每次一起发出十笔，恰好能填满小块。计分前预热四秒，计分后继续发送两秒。每轮只统计同一批 240 笔平峰和 4,000 笔高峰请求。</p>
            <p>回执上限是业务要求，打包超时是排序节点允许的等待时间。改变滑杆只会重新筛选实测结果。先看不限时的成绩，再看预设的 200 毫秒。只有两类都达标才能比较按时数量。</p>
            <p>Dual 每半秒查看最近约两秒的发送速率。每秒达到 125 笔时切到 50 笔和 200 毫秒，连续两次低于 80 笔时恢复 10 笔和 100 毫秒。两次调整至少间隔五秒。本次只实测升峰。独立复测又比较了 20 和 50 毫秒两种固定打包超时，三次轮换顺序。用 <code>python experiments/rush_results.py</code> 复算八组实验，加 <code>--challenge</code> 复算短超时对照。</p>
            </section>` : ''}<section class="paper"><h2>主实验 · 108 轮容量对照</h2>
            <p>高峰过后立刻缩小区块，下一个高峰是否更容易积压？实验对比 Grace-30 与 V1 的一秒内有效吞吐量，另外用六种策略共同回答给定延迟要求时应该选哪一种。</p>
            <div class="stats">${stats.map(([label, value]) => `<div><span>${label}</span><strong>${value}</strong></div>`).join('')}</div>
            <div class="flow">${[['发送登记', '10 个 Caliper 进程，循环更新 100 个机构键。'],
            ['背书模拟', '两家组织的 Peer 读取旧版本，执行同一笔链码调用。'],
            ['排序打包', '一个排序节点按区块容量与超时参数切块。'],
            ['验证提交', '按交易 ID 对账，核验版本和最终验证代码。']]
            .map(([label, desc], i) => `<div><b>0${i+1}　${label}</b><p>${desc}</p></div>`).join('')}</div>
            </section>
            <section class="paper"><h2>保持请求内容、总量和运行次序可比</h2>
            <p>每轮预热 10 秒，再观测 90 秒。低负载 100 TPS 共 60 秒，高负载 250 TPS 共 30 秒。同一批次六种策略共用一套请求，六次重复平衡策略顺序。每批独立建网。</p>
            <div class="scroll"><table class="methods"><thead><tr><th>策略</th><th>容量与等待时间</th></tr></thead>
            <tbody>${Object.entries(policies).map(([p, d]) => `<tr><td>${p}</td><td>${d}</td></tr>`).join('')}</tbody></table></div>
            <p>三种在线策略从 10 笔开始，超时均为 4 秒。控制器约每 500 毫秒估计输入速率和在途数，连续两次建议相同并满足 5 秒冷却才切换。Grace-30 在负载回落且当前上限至少 30 时，从最近一次观察到每秒至少 125 笔起，最多保留 25 秒的 30 笔容量。</p>
            </section>
            <section class="paper"><h2>如何解读这些数值</h2>
            <dl><dt>期限内有效 TPS</dt><dd>观测期内发出，且在指定期限内由 Org1 观察到有效提交的登记数，除以 90 秒。允许在观测期结束后提交。超时生效、版本冲突、未进块均不计入分子。</dd>
            <dt>低负载回执 P95</dt><dd>对低负载阶段发起、客户端成功收到回执的调用，按耗时排序，取第 ⌈0.95 × 样本数⌉ 个值。该指标不包括失败请求，需和成功数量一起看。</dd>
            <dt>适用范围</dt><dd>单机 Linux 原生 Fabric 网络，所有计时基于同一台机器的单调时钟。数据包含日志传递开销。没有运行完整模型训练，无法据此推断跨地域网络、训练精度或生产环境表现。</dd>
            <dt>离线复核</dt><dd>当前页面读取随附实测数据。可在仓库根目录运行 <code>python experiments/compare_study.py --check</code> 重算选择结果，运行 <code>python experiments/replay_study.py</code> 逐笔重放脱敏记录。</dd></dl>
            </section>`;
    }

    function exportCSV() {
        const rows = Lab.rank(scene().trials, state.deadline, state.budget);
        const text = Lab.csv(rows, title[state.scenario], state.deadline, state.budget);
        const link = document.createElement('a');
        link.href = URL.createObjectURL(new Blob([text], {type: 'text/csv;charset=utf-8'}));
        link.download = `FedChain-${state.scenario}-${state.deadline}ms-P95-${state.budget}ms.csv`;
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 3000);
    }

    function initialTime() {
        state.ms = state.scenario === 'plateau' ? 15000 : 35000;
    }

    function resetExample() {
        state.step = 2;
        state.example = 0;
    }

    document.addEventListener('click', e => {
        const target = e.target;
        const btn = target.closest('button, [data-row]');
        if (target.id === 'seekarea') {
            const rect = target.getBoundingClientRect();
            pause();
            seek(Math.round(90000*(e.clientX - rect.left)/rect.width));
        }
        if (!btn || btn.disabled) return;
        const d = btn.dataset;
        if (d.cap || d.timeout) {
            if (d.cap) state.cap = +d.cap;
            if (d.timeout) state.timeout = d.timeout;
            renderFilters();
            render();
            $(d.cap ? '[data-cap][aria-pressed="true"]' : '[data-timeout][aria-pressed="true"]').focus({preventScroll:true});
        } else if (d.scenario || d.deadline || 'reset' in d) {
            if (d.scenario) {
                state.scenario = d.scenario;
                resetExample();
                initialTime();
            }
            if (d.deadline) state.deadline = +d.deadline;
            if ('reset' in d) {
                state.budget = 400;
                state.deadline = 1000;
            }
            renderFilters();
            render();
            const selector = d.scenario ? '[data-scenario="' + state.scenario + '"]' :
                d.deadline ? '[data-deadline="' + state.deadline + '"]' : '[data-reset]';
            $(selector).focus({preventScroll:true});
        } else if (d.pair) {
            state.left = d.pair;
            state.right = d.base;
            state.rep = +(d.rep || 1);
            initialTime();
            if ('time' in d) state.ms = +d.time;
            location.hash = 'replay';
        } else if ('case' in d) {
            state.example = +d.case;
            state.step = 2;
            location.hash = 'ledger';
        } else if ('step' in d || 'row' in d) {
            state.step = +(d.step ?? d.row);
            const walk = btn.closest('.walk');
            ledger();
            const next = walk && $('.walk button[data-step="' + (state.step + (btn.textContent.includes('上') ? -1 : 1)) + '"]:enabled');
            (next || $('.txs [aria-pressed="true"]')).focus({preventScroll:true});
        } else if ('jump' in d) {
            pause();
            seek(+d.jump);
            if (btn.closest('tr')) $('.replay').scrollIntoView({block:'start'});
        } else if (btn.id === 'import') $('#upload').click();
        else if (btn.id === 'restore') { imported = null; smoke(); }
        else if (btn.id === 'download') exportCSV();
        else if (btn.id === 'play') play();
        else if (btn.id === 'prev' || btn.id === 'next') {
            pause();
            seek(state.ms + (btn.id === 'prev' ? -1000 : 1000));
        }
    });

    document.addEventListener('input', ({target:t}) => {
        if (t.id === 'budget') {
            state.budget = +t.value;
            $('#budgetValue').textContent = state.budget + ' ms';
            compare();
        } else if (t.id === 'slider') {
            pause();
            seek(+t.value);
        }
    });
    document.addEventListener('change', ({target:t}) => {
        if (t.id === 'upload') loadSmoke(t.files[0]);
        else if (t.id === 'rep') {
            state.rep = +t.value;
            render();
        } else if (t.id === 'left' || t.id === 'right') {
            const other = t.id === 'left' ? 'right' : 'left';
            if (state[other] === t.value) state[other] = state[t.id];
            state[t.id] = t.value;
            render();
            $('#' + t.id).focus({preventScroll:true});
        } else if (t.id === 'speed') {
            state.speed = +t.value;
            if (timer) { pause(); play(); }
        } else if (t.id === 'example') {
            state.example = +t.value;
            state.step = 2;
            ledger();
        }
    });
    document.addEventListener('visibilitychange', () => { if (document.hidden) pause(); });
    $('.skip').addEventListener('click', e => {
        e.preventDefault();
        $('#main').focus();
    });
    window.addEventListener('hashchange', show);
    window.addEventListener('resize', () => {
        if (state.view === 'smoke' && $('.blockchart')) {
            $('.blockchart').innerHTML = smokeChart(imported || Lab.readSmoke(data.smoke));
        }
        if (state.view === 'replay' && $('.plot')) {
            $('.plot').innerHTML = plot(pairTrials());
            showSecond();
        }
    });
    try { show(); }
    catch (error) {
        $('#view').textContent = '无法读取完整实验数据，请将 demo 目录整体保留或打开单文件版。';
        throw error;
    }
})();
