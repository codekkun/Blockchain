'use strict';

// Test the file opened by a browser against Python's public CSV results.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const Lab = require('../demo/core');

function read(name) {
    return fs.readFileSync(path.join(__dirname, '..', name), 'utf8').trim();
}

function table(name, study = 'reserve-01') {
    // Only these numeric, identifier and space-separated fields contain no CSV quoting.
    const text = read('docs/results/'+study+'/'+name+'.csv');
    assert.ok(!text.includes('"'));
    const [header, ...lines] = text.split(/\r?\n/);
    const cols = header.split(',');
    return lines.map(line => {
        const row = line.split(',');
        assert.equal(row.length, cols.length);
        return Object.fromEntries(cols.map((k,i)=>[k,row[i]]));
    });
}

const source = read('demo/data.js').split('\n').at(-1);
assert.ok(source.startsWith('window.FEDCHAIN=') && source.endsWith(';'));
const data = JSON.parse(source.slice('window.FEDCHAIN='.length, -1));

test('each scenario, deadline and budget breakpoint reproduces Python selections', () => {
    assert.equal(data.requests, 1566000);
    assert.deepEqual(data.counts, Lab.columns);
    assert.equal(Object.keys(data.scenarios).length, 3);
    const accounts = table('accounting');
    for (const [name,scene] of Object.entries(data.scenarios)) {
        const trials = scene.trials;
        assert.equal(trials.length,36);
        for (const r of table('budgets').filter(r=>r.scenario === name)) {
            const ranking = Lab.rank(trials,+r.deadlineMs,+r.fromBudgetMs);
            for (const field of ['selected', 'eligible']) {
                const names = ranking.filter(row=>row[field]).map(row=>row.policy);
                assert.equal(names.join(' '), r[field]);
            }
        }
        for (const r of table('choices').filter(r=>r.scenario === name)) {
            const row = Lab.rank(trials,+r.deadlineMs,+r.budgetMs).find(t=>t.policy === r.policy);
            assert.equal(row.timely,+r.deadlineCount);
            assert.equal(row.passes,+r.passes);
            const group = accounts.find(a=>a.scenario === name && a.policy === row.policy);
            assert.equal(row.minimum,group.minBudgetMs ? +group.minBudgetMs : null);
            assert.equal(row.selected,r.selected === 'True');
            assert.ok(Math.abs(row.tps-(+r.tps)) < .000006);
        }
    }
});

test('paired effects, sign flips and segmented exposure agree with independent tables', () => {
    const onsets = table('onset');
    for (const r of table('comparisons').filter(r=>r.subset === 'all')) {
        const rows = Lab.compare(data.scenarios[r.scenario], 1000, r.target, r.base);
        const deltas = rows.map(d=>d.delta);
        assert.equal(deltas.join(' '),r.countDifferences);
        assert.equal(Lab.signFlip(deltas),+r.signFlipP);
        for (const window of onsets.filter(t=>t.scenario === r.scenario &&
            t.base === r.base && t.subset === r.subset)) {
            const values = rows.map(d=>Math.round(d[window.peaks]*(window.peaks === 'first' ? 5 : 10)));
            assert.equal(values.join(' '),window.countDifferences);
        }
    }
    for (const r of table('starts')) {
        const t = data.scenarios[r.scenario].trials.find(t=>t.rep === +r.rep && t.policy === r.policy);
        assert.equal(Lab.at(t,+r.startMs),+r.capacity);
        const left = +r.startMs/1000;
        const c = Lab.summarize(t,1000,left,left+5);
        assert.equal(c.timely,+r.valid1000);
        assert.equal(c.mvcc,+r.mvcc);
        assert.equal(c.late,+r.late);
        assert.equal(c.missing,+r.missing);
    }
});

test('every retained history is consistent, including the on-stage example', () => {
    const example = data.cases.find(c=>c.scenario === 'waves' && c.policy === 'V1');
    assert.deepEqual(example.transactions[2].position,[528,0]);
    assert.equal(example.transactions[2].sentMs,11200);
    for (const c of data.cases) for (const tx of c.transactions) {
        assert.equal(Lab.inspect(tx).verified,true);
    }
});

test('stopping pairs and real switch import remain independent of the main 108 trials', () => {
    const demo = Lab.readSmoke(data.smoke);
    assert.equal(demo.valid+demo.mvcc+demo.missing,1800);
    assert.equal(demo.modified,false);
    assert.equal(demo.groups.length,3);
    assert.equal(demo.model.org,'org21');
    for (const item of demo.model.versions) {
        const id = require('node:crypto').createHash('sha256')
            .update([data.smoke.seed,2,item.seq].join('/')).digest('hex').slice(0,24);
        assert.equal(item.id,id);
    }
    assert.equal(data.tail.trials.length,64);
    const expected = table('pairs','drain-01');
    assert.equal(expected.length,32);
    for (const pair of expected) {
        const z = Lab.stopping(data.tail.trials,+pair.count,pair.timeout);
        const row = z.pairs[+pair.rep-1];
        assert.equal(row.delta,+pair.delta);
        assert.equal(row.first,+pair.first890Delta);
        assert.equal(row.last,+pair.last10Delta);
    }
});
