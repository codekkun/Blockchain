'use strict';

// The explorer and Node tests share these pure calculations. Every score
// is derived from issue-second counts, not rounded values from a chart.
const Lab = (() => {
    const columns = ['sent', 'valid', 'mvcc', 'missing', 'ok500', 'ok1000', 'ok2000'];
    const sum = xs => xs.reduce((a, b) => a + b, 0);
    const mean = xs => xs.length ? sum(xs) / xs.length : null;

    function summarize(trial, deadline, start = 0, end = 90) {
        const idx = columns.indexOf('ok' + deadline);
        if (idx < 0 || start >= end || start < 0 || end > trial.bins.length) throw Error('无效的统计区间');
        const cohort = trial.bins.slice(start, end);
        const [sent, valid, mvcc, missing, timely] = [0, 1, 2, 3, idx].map(i => sum(cohort.map(b => b[i])));
        return {sent, valid, mvcc, missing, timely, late: valid - timely, tps: timely / (end - start)};
    }

    function rank(trials, deadline, budget) {
        const rows = Array.from(new Set(trials.map(t => t.policy)), policy => {
            const items = trials.filter(t => t.policy === policy).sort((a, b) => a.rep - b.rep);
            const rounds = items.map(t => ({...summarize(t, deadline), ...t}));
            const timely = sum(rounds.map(r => r.timely));
            const sent = sum(rounds.map(r => r.sent));
            const p95s = items.map(t => t.lowP95Ms).filter(Number.isFinite).sort((a,b) => a-b);
            const minimum = items.length === 6 ? p95s[4] ?? null : null;
            const passes = p95s.filter(v => v <= budget).length;
            const eligible = passes >= 5 && items.length === 6;
            return {policy, rounds, passes, minimum, eligible, timely, sent, tps: timely / (90 * items.length),
                mvcc: sum(rounds.map(r => r.mvcc)), missing: sum(rounds.map(r => r.missing)),
                late: sum(rounds.map(r => r.late)), selected: false};
        }).sort((a, b) => b.timely - a.timely || (a.policy < b.policy ? -1 : 1));
        const first = rows.find(r => r.eligible);
        for (const row of rows) row.selected = row.eligible && first.timely === row.timely;
        return rows;
    }

    function timeRanges(stages) {
        let start = 0;
        return stages.map(([length, rate]) => {
            const span = {start, end: start + length, rate};
            start += length;
            return span;
        });
    }

    function at(trial, ms) {
        let count = trial.count;
        for (const event of trial.changes) {
            if (event.effective > ms) break;
            count = event.count;
        }
        return count;
    }

    function compare(scene, deadline, left, right) {
        const peaks = timeRanges(scene.stages).filter(s => s.rate === 250);
        const get = (t, p) => summarize(t, deadline, p.start, p.start + 5).timely;
        return scene.trials.filter(t => t.policy === left).sort((a, b) => a.rep - b.rep).map(a => {
            const b = scene.trials.find(t => t.policy === right && t.rep === a.rep);
            if (!b || b.seed !== a.seed) throw Error('配对种子不符');
            const counts = peaks.map(p => get(a, p) - get(b, p));
            const delta = summarize(a, deadline).timely - summarize(b, deadline).timely;
            return {rep: a.rep, delta, diff: delta / 90, first: counts[0] / 5,
                later: counts.length > 1 ? sum(counts.slice(1)) / (5 * (counts.length - 1)) : null};
        });
    }

    function signFlip(deltas) {
        if (!deltas.length || deltas.length > 12) throw Error('重复次数不符合设计');
        const observed = Math.abs(sum(deltas));
        const total = 2 ** deltas.length;
        let extreme = 0;
        for (let mask = 0; mask < total; mask++) {
            const current = sum(deltas.map((v, i) => mask & (1 << i) ? -v : v));
            if (Math.abs(current) >= observed) extreme++;
        }
        return extreme / total;
    }

    function inspect(tx) {
        const eq = (a, b) => a[0] === b[0] && a[1] === b[1];
        const valid = eq(tx.read, tx.before);
        const after = valid ? tx.position : tx.before;
        const code = valid ? 0 : 11;
        return {valid, code, after, verified: tx.code === code && eq(tx.after, after)};
    }

    function csv(rows, scenario, deadline, budget) {
        const columns = ['场景', '策略', '重复', '生效期限_ms', '低负载回执P95上限_ms', '实际发出',
            '期限内生效', '期限内有效TPS', '逾期生效', '版本冲突', '未进块', '低负载回执P95_ms',
            '切换次数', '最大发送偏差_%', '策略达标轮数', '最低准入预算_ms', '策略入选'];
        const values = rows.flatMap(row => row.rounds.map(t => [scenario, row.policy, t.rep, deadline, budget,
            t.sent, t.timely, t.tps.toFixed(5), t.late, t.mvcc, t.missing, t.lowP95Ms,
            t.changes.length, t.error, row.passes, row.minimum, row.selected ? '是' : '否']));
        return '\uFEFF' + [columns, ...values].map(row => row.join(',')).join('\r\n') + '\r\n';
    }

    function readSmoke(doc) {
        const check = (v, msg) => { if (!v) throw Error(msg); };
        const integer = Number.isSafeInteger;
        check(doc?.format === 'fedchain.switch.v1' && typeof doc.revision === 'string' &&
            /^[a-f0-9]{40}$/.test(doc.revision) && typeof doc.modified === 'boolean' && integer(doc.seed),
            '请选择 quick.py 导出的短测文件。');
        const {startHeight:start, endHeight:end, requests, changes} = doc;
        check(integer(start) && integer(end) && start > 0 && end > start + 2 && end-start <= 1802 &&
            Array.isArray(requests) && requests.length === 1800 && Array.isArray(changes) && changes.length === 2,
            '期望 1,800 条请求记录和两次配置切换。');
        let lastBlock = start-1, lastTime = 0;
        const events = changes.map((r, i) => {
            check(Array.isArray(r) && r.length === 5 && r.every(integer), '配置块格式有误。');
            const [height, command, observed, count, timeout] = r;
            check(height > lastBlock && height < end && command >= Math.max(lastTime, i ? 11000 : 4000) &&
                observed >= command && count === (i ? 10 : 50) && timeout === (i ? 4000 : 200),
                '切换顺序或参数与短测计划不符。');
            lastBlock = height;
            lastTime = observed;
            return {height, observed, count, timeout, lag:observed-command};
        });
        const groups = [{count:10,timeout:4000}, ...events].map(e => ({...e, sizes:[], valid:0, mvcc:0}));
        const seen = new Set(), receipts = [], blocks = new Map(), updates = [];
        const model = doc.model;
        if (model !== undefined) {
            check(typeof model?.org === 'string' && /^org(?:0|[1-9][0-9]?)$/.test(model.org) &&
                Array.isArray(model.versions) && model.versions.length === 2 &&
                Array.isArray(model.replies) && model.replies.length === 2, '模型查询记录格式有误。');
        }
        let missing = 0;
        for (const r of requests) {
            check(Array.isArray(r) && r.length === 9 && r.slice(0,5).every(integer), '请求格式有误。');
            const [w, seq, sent, final, ok, h, idx, commit, code] = r;
            const key = 180*w+seq;
            check(w>=0 && w<10 && seq>=1 && seq<=180 && !seen.has(key) && sent >= 0 && final >= sent &&
                (ok===0 || ok===1), '请求配额、回执或时序有误。');
            seen.add(key);
            if (ok && sent >= 2000 && sent < 18000) receipts.push(final-sent);
            if (h === null) {
                check(!ok && r.slice(5).every(x => x === null), '未进块请求仍有账本位置。');
                missing++;
                continue;
            }
            check(r.slice(5).every(integer) && h >= start && h < end && idx >= 0 && commit >= sent &&
                (code === 0 || code === 11) && (!ok || code === 0), '区块位置、时序或验证代码有误。');
            const block = blocks.get(h) ?? {commit, positions:new Set(), valid:0};
            check(!block.positions.has(idx) && block.commit === commit, '同一块的序号或时间不一致。');
            block.positions.add(idx);
            block.valid += code === 0;
            blocks.set(h, block);
            if (model && code === 0 && model.org === 'org'+(10*w+seq%10)) {
                updates.push({height:h,index:idx,seq});
            }
        }
        let phase = 0, previous = 0;
        const points = [];
        for (let h = start; h < end; h++) {
            if (events[phase]?.height === h) {
                check(!blocks.has(h), '配置块包含意外的模型交易。');
                check(events[phase].observed >= previous, '配置块观测时间逆序。');
                previous = events[phase].observed;
                phase++;
                continue;
            }
            const g = groups[phase], b = blocks.get(h);
            check(b && b.positions.size <= g.count && Math.max(...b.positions) < b.positions.size,
                '区块不连续或超过当前笔数上限。');
            check(b.commit >= previous, '账本观测时间逆序。');
            previous = b.commit;
            g.sizes.push(b.positions.size);
            g.valid += b.valid;
            g.mvcc += b.positions.size-b.valid;
            points.push({h, phase, size:b.positions.size, commit:b.commit});
        }
        const valid = sum(groups.map(g => g.valid)), mvcc = sum(groups.map(g => g.mvcc));
        check(valid + mvcc + missing === 1800, '请求总数与重算结果不符。');
        if (model) {
            const last = updates.sort((a,b) => a.height-b.height || a.index-b.index).slice(-2);
            check(last.length === 2 && model.versions.every((r,i) =>
                typeof r?.id === 'string' && /^[a-f0-9]{24}$/.test(r.id) && r.height === last[i].height &&
                r.index === last[i].index && r.seq === last[i].seq), '模型版本与有效登记的账本位置不一致。');
            const [before, after] = model.versions;
            check(before.id !== after.id && model.replies.every((r,i) => r?.peer === i+1 &&
                r.current === after.id && r.previous === before.id && r.seq === after.seq),
                '双节点查询记录与登记结果不一致。');
        }
        receipts.sort((a,b) => a-b);
        return {points, groups, events, valid, mvcc, missing, model, revision:doc.revision.slice(0,7),
            modified:doc.modified, p95:receipts[Math.ceil(receipts.length*.95)-1] ?? null};
    }

    function stopping(rows, count, timeout) {
        const select = tail => rows.filter(r => r.count === count && r.timeout === timeout && r.tail === tail)
            .sort((a,b) => a.rep-b.rep);
        const groups = [select(0), select(2)];
        for (const group of groups) {
            if (group.length !== 8 || group.some((t,i) => t.rep !== i+1 ||
                t.scored !== 900 || t.last10OK+t.first890OK !== t.valid1000 ||
                t.valid1000+t.late+t.mvcc+t.notInBlock !== t.scored ||
                t.last10OK < 0 || t.last10OK > 10 || t.first890OK < 0 || t.first890OK > 890)) {
                throw Error('尾块实验记录不完整');
            }
        }
        const pairs = groups[0].map((stop,i) => {
            const more = groups[1][i];
            if (more.seed !== stop.seed) throw Error('尾块实验配对种子不符');
            return {rep:i+1, stop, more, delta:more.valid1000-stop.valid1000,
                first:more.first890OK-stop.first890OK, last:more.last10OK-stop.last10OK};
        });
        const totals = groups.map(group => {
            const add = k => sum(group.map(r => r[k]));
            return {last:add('last10OK'), first:add('first890OK'), all:add('valid1000'),
                valid:add('valid'), outside:add('outsideWindow')};
        });
        return {pairs, totals};
    }

    return {columns, mean, sum, summarize, rank, compare, signFlip, at, timeRanges, inspect, csv, readSmoke, stopping};
})();
if (typeof module !== 'undefined') module.exports = Lab;
