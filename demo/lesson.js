'use strict';
(() => {
    const names = {
        'Fixed-10': ['固定 10 笔', '4 秒'],
        'Fixed-20': ['固定 20 笔', '4 秒'],
        'Fixed-30': ['固定 30 笔', '4 秒'],
        'Fixed-50': ['固定 50 笔', '4 秒'],
        'Fixed-50-200ms': ['固定 50 笔', '200 ms'],
        'Fixed-50-20ms': ['固定 50 笔', '20 ms'],
        'Fixed-50-50ms': ['固定 50 笔', '50 ms'],
        'Fixed-50-100ms': ['固定 50 笔', '100 ms'],
        V1: ['动态 V1 · 10 → 50 笔', '4 秒'],
        Dual: ['双档 Dual · 10 → 50 笔', '100 → 200 ms']
    };
    const num = n => n.toLocaleString('zh-CN');
    const free = budget => budget === null || budget === Infinity;

    // Score the same three full rounds, including those over the receipt limit.
    function rankLesson(rows, budget) {
        const ranked = Array.from(new Set(rows.map(r => r.policy)), policy => {
            const rounds = rows.filter(r => r.policy === policy).sort((a, b) => a.rep - b.rep);
            if (!Object.hasOwn(names, policy) || rounds.length !== 3 || rounds.some((r, i) => r.rep !== i + 1))
                throw Error('请核对策略与重复编号');
            const times = rounds.map(r => r.lowP95).filter(Number.isFinite).sort((a, b) => a - b);
            const passes = free(budget) ? 3 : times.filter(t => t <= budget).length;
            const sum = key => rounds.reduce((s, r) => s + r[key], 0);
            return {policy, dynamic: policy === 'V1' || policy === 'Dual', rounds, median: times.length === 3 ? times[1] : null,
                passes, eligible: passes >= 2, high: sum('highOK'), ok: sum('ok'),
                conflicts: sum('highConflicts'), missing: sum('highMissing'), late: sum('highLate')};
        }).sort((a, b) => Number(b.eligible) - Number(a.eligible) || b.ok - a.ok);
        const best = ranked.find(r => r.eligible);
        for (const r of ranked) r.selected = r.eligible && r.ok === best.ok;
        return ranked;
    }

    function verdict(rows) {
        const fixed = rows.find(r => r.eligible && !r.dynamic);
        const dynamic = rows.find(r => r.eligible && r.dynamic);
        if (!fixed && !dynamic) return '没有策略满足回执要求';
        if (!fixed || !dynamic) return `仅${fixed ? '固定' : '动态'}策略入围，无法比较两类`;
        if (fixed.ok === dynamic.ok) return '两类最佳成绩持平';
        return `${fixed.ok > dynamic.ok ? '固定' : '动态'}策略多 ${num(Math.abs(fixed.ok - dynamic.ok))} 笔`;
    }

    function result(rows) {
        const fixed = rows.find(r => r.eligible && !r.dynamic);
        const dynamic = rows.find(r => r.eligible && r.dynamic);
        function score(first, label) {
            if (!first) return `<div><span>${label}</span><strong>无入围策略</strong></div>`;
            const tied = rows.filter(r => r.eligible && r.dynamic === first.dynamic && r.ok === first.ok);
            const best = tied.map(r => r.dynamic ? r.policy : names[r.policy].join(' / ')).join('、');
            return `<div><span>${label} · ${best}</span><strong>${num(first.ok)} 笔</strong></div>`;
        }
        return `<div><span>本组入围者 · 三轮共 12,720 笔中按时生效数</span><h2>${verdict(rows)}</h2></div>
            ${score(fixed, '固定最佳')}${score(dynamic, '动态最佳')}`;
    }

    function chart(rows, budget) {
        const limit = Math.max(250, free(budget) ? 0 : budget, ...rows.map(r => r.median));
        const marker = !free(budget) && budget <= limit ? `<i style="left:${100 * budget / limit}%"></i>` : '';
        return `<thead><tr><th>策略与每块上限</th><th>打包超时</th><th>平峰 P95 中位数（毫秒）</th>
            <th>达标轮数</th><th>高峰按时 / 12,000</th><th>全程按时笔数</th><th>筛选结果</th></tr></thead>
            <tbody>${rows.map(r => {
                const [name, timeout] = names[r.policy];
                return `<tr class="${r.selected ? 'lesson-best' : r.eligible ? '' : 'miss'}">
                    <th scope="row">${name}</th><td>${timeout}</td>
                    <td><div class="lesson-latency"><div aria-hidden="true">
                    <b style="width:${100 * r.median / limit}%"></b>${marker}</div>${r.median ?? '—'}</div></td>
                    <td>${free(budget) ? '不限' : r.passes + '/3'}</td><td>${num(r.high)} <small>(${(r.high / 120).toFixed(1)}%)</small></td>
                    <td><strong>${num(r.ok)}</strong></td><td>${r.selected ? '入选' : r.eligible ? '入围' : '未达标'}</td>
                </tr>`;
            }).join('')}</tbody>`;
    }

    function evidence(rows) {
        return `<details class="rounds"><summary>逐轮核验 · ${rows.length * 3} 轮实测与首次切换时间</summary>
            <p>每轮平峰 240 笔，高峰 4,000 笔。首次切换计时从高峰开始到观察到配置生效，横线表示未切换。</p>
            <div class="scroll" tabindex="0"><table aria-label="各策略逐轮记录"><thead><tr><th>策略</th><th>轮次</th>
            <th>平峰成功回执</th><th>平峰 P95（ms）</th><th>平峰按时</th><th>高峰按时</th><th>全程按时</th>
            <th>首次切换（ms）</th></tr></thead><tbody>${rows.flatMap(r => r.rounds.map(t =>
                `<tr><th scope="row">${r.policy}</th><td>${t.rep}</td><td>${t.lowSuccess}</td><td>${t.lowP95 ?? '—'}</td>
                 <td>${t.lowOK}</td><td>${num(t.highOK)}</td><td>${num(t.ok)}</td><td>${t.firstSwitchMs ?? '—'}</td></tr>`
            )).join('')}</tbody></table></div></details>`;
    }

    function outcomes(rows) {
        return `<details class="outcomes"><summary>高峰里没赶上的登记，发生了什么？</summary>
            <p>每种策略共 12,000 笔高峰请求。如果交易读取的版本在验证前已被更新，就会发生版本冲突。该交易仍会记录在区块中，写入不会生效。</p>
            <div class="scroll" tabindex="0"><table aria-label="高峰请求结果">
            <thead><tr><th>策略</th><th>按时生效</th><th>版本冲突</th><th>未进块</th><th>生效但逾期</th></tr></thead>
            <tbody>${rows.map(r=>`<tr><th scope="row">${r.policy}</th><td>${num(r.high)}</td>
                <td>${num(r.conflicts)}</td><td>${num(r.missing)}</td><td>${num(r.late)}</td></tr>`).join('')}</tbody>
            </table></div></details>`;
    }

    function rangeText(ranges) {
        const parts = [];
        for (const r of ranges) {
            const verdict = r.difference === null ? (!r.dynamic && !r.fixed ? '均未达标' :
                r.dynamic ? '仅动态达标' : '仅固定达标') :
                r.difference === 0 ? '两类持平' : r.difference > 0 ? '动态领先' : '固定领先';
            const prev = parts.at(-1);
            if (prev && prev.verdict === verdict) prev.to = r.toMs;
            else parts.push({from:r.fromMs,to:r.toMs,verdict});
        }
        return parts.map(p => {
            const from = p.from, to = p.to;
            const name = to === null ? '≥ ' + from : from === to ? from : from + '–' + to;
            return `<span><b>${name} ms</b> ${p.verdict}</span>`;
        }).join('');
    }

    function training(root, rows) {
        const cards = ['Fixed-10', 'Dual', 'Fixed-50-100ms'];
        const panel = root.querySelector('.training');
        panel.innerHTML = `<div class="training-controls"><label>独立重复
            <select id="round-id">${[1,2,3].map(i=>`<option value="${i}">第 ${i} 次</option>`).join('')}</select></label>
            <label for="cutoff">高峰结束后再等</label>
            <input type="range" id="cutoff" min="0" max="2000" step="10" value="1000">
            <output for="cutoff"></output><button class="link" id="reset-cutoff">恢复一秒</button>
            </div><div class="models"></div>
            <p class="training-key"><i></i>本轮最终登记已生效　<i></i>尚未生效或验证失败　·　每格代表一个模拟节点</p>
            <p>每个节点只看高峰内计划提交的最后一版，旧版不补位。这里核对的是是否在截止前写入过，后续更新可能已覆盖当前状态。</p>
            <p class="hint">这是对已有登记记录的补充分析。没有执行模型训练或聚合。另一页的策略排名按每笔各自的一秒期限计算，两项指标分开看。</p>`;
        const slider = panel.querySelector('#cutoff');
        const round = panel.querySelector('#round-id');
        panel.querySelector('.models').innerHTML = cards.map((policy, i) =>
            `<div class="model-card"><select aria-label="比较配置 ${i+1}">
            ${Object.keys(names).filter(k=>rows.some(r=>r.policy===k)).map(k=>`<option value="${k}" ${policy === k ? 'selected' : ''}>${names[k].join(' / ')}</option>`).join('')}
            </select><div class="model-body"></div></div>`).join('');
        function draw() {
            const cutoff = +slider.value;
            panel.querySelector('output').textContent = cutoff + ' ms';
            slider.setAttribute('aria-valuetext', cutoff + ' 毫秒');
            for (const c of panel.querySelectorAll('.model-card')) {
                const policy = c.querySelector('select').value;
                const r = rows.find(t=>t.rep === +round.value && t.policy === policy);
                const n = r.times.filter(t=>t !== null && t <= cutoff).length;
                c.querySelector('.model-body').innerHTML = `<div class="matrix" aria-hidden="true">${r.times.map((t,i)=>
                    `<i class="${t !== null && t <= cutoff ? 'ready' : ''}" title="org${i} · ${t === null ? '未生效' :
                    '高峰结束' + (t < 0 ? '前 ' : '后 ') + Math.abs(t) + ' ms 生效'}"></i>`).join('')}</div>
                    <div class="model-numbers"><span>已生效节点</span><strong>${n}<small> / 100</small></strong>
                    <span>平峰 P95</span><b>${r.lowP95 ?? '—'} ms</b></div>`;
            }
        }
        panel.onchange = draw;
        slider.oninput = draw;
        panel.querySelector('#reset-cutoff').onclick = () => {slider.value = 1000; draw();};
        draw();
    }

    function renderLesson(root, lesson, short) {
        let sample = lesson, currentBudget = 200;
        root.innerHTML = `<div class="lesson-tabs toggle" role="group" aria-label="课堂演示视图">
            <button aria-pressed="true">八种策略对比</button><button aria-pressed="false">固定超时再缩短</button><button aria-pressed="false">聚合前的 100 个节点</button></div>
            <section class="paper training" hidden></section>
            <section class="paper lesson">
            <p class="short-explain" hidden>独立复测 9 轮。高峰每 40 毫秒来一批，固定上限 50 笔，分别等 20 或 50 毫秒就打包。Dual 同场重测，三组成绩单独排名。</p>
            <div class="lesson-controls">
                <label for="lesson-budget">平峰成功回执 P95 上限</label>
                <input id="lesson-budget" min="100" max="1200" step="1" type="range" value="200">
                <output for="lesson-budget"></output>
                <div class="toggle" role="group" aria-label="快速设置回执上限（毫秒）">
                ${[150, 200, 300, 400, 'none'].map(v =>
                    `<button type="button" data-lesson-budget="${v}">${v === 'none' ? '不限' : v}</button>`).join('')}
                </div>
            </div>
            <div class="lesson-result" aria-live="polite" aria-atomic="true"></div>
            <div class="budget-summary"><div class="budget-ranges"></div><button class="link alternate"></button></div>
            <p class="lesson-rule"></p>
            <div class="scroll" tabindex="0"><table class="lesson-chart" aria-label="回执达标与按时登记对照"></table></div>
            <p class="hint">横条越短，平峰回执越快。全程包括平峰与高峰。各策略仅测三轮，两组实验分别排名。</p>
            <div class="lesson-evidence"></div>
        </section>`;
        const tabs = root.querySelectorAll('.lesson-tabs button');
        for (const [i,tab] of tabs.entries()) tab.onclick = () => {
            for (const b of tabs) b.setAttribute('aria-pressed', b === tab);
            root.querySelector('.lesson').hidden = i === 2;
            root.querySelector('.training').hidden = i !== 2;
            showSample(i === 1 ? short : lesson);
        };
        training(root, lesson.rows);
        const alternate = root.querySelector('.alternate');
        alternate.onclick = () => tabs[sample === short ? 0 : 1].click();
        const slider = root.querySelector('#lesson-budget');
        const buttons = root.querySelectorAll('[data-lesson-budget]');
        function showSample(next) {
            sample = next;
            document.querySelector('#mode').textContent = next === short ? '短超时复测 · 9 轮' : '升峰实验 · 24 轮';
            document.querySelector('#source').textContent = 'Hyperledger Fabric 2.2.15 · 测量版本 ' + next.revision.slice(0,7);
            root.querySelector('.short-explain').hidden = next !== short;
            root.querySelector('.budget-ranges').innerHTML = rangeText(next.ranges);
            const full = rankLesson(next.rows, null);
            root.querySelector('.lesson-evidence').innerHTML = outcomes(full) + evidence(full);
            update(currentBudget);
        }
        function update(budget) {
            currentBudget = budget;
            const rows = rankLesson(sample.rows, budget);
            const other = rankLesson(sample === short ? lesson.rows : short.rows, budget);
            alternate.textContent = (sample === short ? '同一上限看八种策略' : '同一上限看短超时复测') + ' · ' + verdict(other) + ' →';
            const value = free(budget) ? '不限' : budget + ' ms';
            slider.setAttribute('aria-valuetext', value);
            root.querySelector('.lesson output').textContent = value;
            for (const b of buttons) b.setAttribute('aria-pressed', b.dataset.lessonBudget === String(budget ?? 'none'));
            root.querySelector('.lesson-result').innerHTML = result(rows);
            root.querySelector('.lesson-rule').textContent = (free(budget) ? '所有策略均入围。' :
                '竖线为回执上限。每轮至少 95% 的平峰成功回执在上限内返回才达标，三轮中至少两轮达标才入围。') +
                '入围后按三轮全程按时笔数排名。';
            root.querySelector('.lesson-chart').innerHTML = chart(rows, budget);
        }
        slider.oninput = () => update(+slider.value);
        for (const b of buttons) b.onclick = () => {
            const v = b.dataset.lessonBudget;
            slider.value = v === 'none' ? slider.max : v;
            update(v === 'none' ? null : +v);
        };
        showSample(lesson);
    }

    if (typeof window !== 'undefined') Object.assign(window, {rankLesson, renderLesson});
    if (typeof module !== 'undefined') module.exports = {rankLesson};
})();
