'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const Lab = require('../demo/core');

function trial(policy, rep = 1, lowP95Ms = 400) {
    return {policy, rep, lowP95Ms, seed: 900 + rep, count: 10,
        changes: [{effective: 1234, count: 50}, {effective: 7512, count: 30}],
        bins: Array.from({length: 90}, () => [100, 90, 7, 3, 40, 80, 90])};
}

test('deadline counts are grouped by issue second; late successes are not lost', () => {
    const t = trial('V1');
    assert.deepEqual(Lab.summarize(t, 1000, 0, 5), {
        sent:500, valid:450, mvcc:35, missing:15, timely:400, late:50, tps:80
    });
    assert.equal(Lab.summarize(t, 500).tps, 40);
    assert.equal(Lab.summarize(t, 2000).late, 0);
    assert.throws(() => Lab.summarize(t, 999));
    assert.throws(() => Lab.summarize(t, 500, 5, 5));
});

test('admission is 5/6, ties use counts, and no choice can be correct', () => {
    const trials = Array.from({length:6}, (_, i) => [
        trial('Fixed-30', i+1, i === 0 ? null : 400), trial('V1', i+1, 398),
        trial('Grace-30', i+1, i < 2 ? 401 : 200)
    ]).flat();
    trials[2].bins[3][5]++;
    const rows = Lab.rank(trials, 1000, 400);
    assert.deepEqual(rows.map(t => [t.policy, t.passes, t.selected]), [
        ['Grace-30', 4, false], ['Fixed-30', 5, true], ['V1', 6, true]
    ]);
    assert.equal(Lab.rank(trials, 1000, 100).some(t => t.selected), false);
    assert.deepEqual(rows.map(r=>r.minimum),[401,400,398]);
    assert.equal(Lab.rank(trials, 1000, 410).filter(t => t.selected).length, 1);
    assert.equal(Lab.csv(rows, '同步短峰', 1000, 400).trim().split('\n').length, 19);
});

test('paired peak comparisons use the same seed and keep the first peak separate', () => {
    const a = trial('Grace-30'), b = trial('V1');
    const scene = {stages:[[10,100],[10,250],[15,100],[10,250],[20,100],[10,250],[15,100]], trials:[a,b]};
    a.bins[10][5] += 5;
    a.bins[35][5] += 10;
    a.bins[69][5] += 10;
    b.bins[70][5] += 5; // Outside the first five seconds of peak 3
    assert.deepEqual(Lab.compare(scene, 1000, 'Grace-30', 'V1')[0],
        {rep:1, first:1, later:2, delta:20, diff:20/90});
    assert.equal(Lab.signFlip([1, 2, 3, 4, 5, 6]), 2/64);
    assert.equal(Lab.signFlip([0, 0, 0, 0, 0, 0]), 1);
    b.seed++;
    assert.throws(() => Lab.compare(scene, 1000, 'Grace-30', 'V1'));
});

test('switches take effect at observed configuration time', () => {
    const t = trial('Grace-30');
    assert.deepEqual([0, 1233, 1234, 7511, 7512].map(ms => Lab.at(t, ms)), [10,10,50,50,30]);
});

test('an invalidated update retains the previous version', () => {
    const tx = {read:[51,1],before:[51,5],position:[52,8],after:[51,5],code:11};
    assert.deepEqual(Lab.inspect(tx), {valid:false, after:[51,5], code:11, verified:true});
    assert.equal(Lab.inspect({...tx, code:0}).verified, false);
    assert.equal(Lab.inspect({...tx, after:tx.position}).verified, false);
    assert.equal(Lab.inspect({...tx, read:tx.before, code:0, after:tx.position}).verified, true);
});

function shortRun() {
    const requests = [];
    for (let j=0; j<180; j++) {
        const h = j < 40 ? j+7 : j < 110 ? 48+Math.floor((j-40)/5) : j-110+63;
        const size = j >= 40 && j < 110 ? 50 : 10;
        for (let w=0; w<10; w++) {
            const sent = 100*j;
            const idx = (10*j+w)%size;
            const commit = sent+100*(Math.floor((size-idx-1)/10)+1);
            requests.push([w,j+1,sent,commit+1,1,h,idx,commit,0]);
        }
    }
    return {format:'fedchain.switch.v1', revision:'a'.repeat(40), modified:false, seed:42,
        startHeight:7, endHeight:133, changes:[[47,4000,4040,50,200],[62,11000,11040,10,4000]], requests};
}

test('stopping comparison holds the same 900 scored requests and uses matched seeds', () => {
    const rows = Array.from({length:8}, (_,i) => [0,2].map(tail => ({
        rep:i+1, count:30, timeout:'4s', seed:100+i, tail, valid:900, scored:900,
        notInBlock:0, mvcc:0, first890OK:889, last10OK:tail+i, valid1000:889+tail+i,
        late:11-tail-i, outsideWindow:0
    }))).flat().reverse();
    const {pairs,totals} = Lab.stopping(rows, 30, '4s');
    assert.equal(totals[0].last,28);
    assert.equal(totals[1].last,44);
    assert.equal(pairs[0].first,0);
    assert.equal(pairs[0].delta,2);
    assert.throws(()=>Lab.stopping(rows, 50, '200ms'));
    rows[0].seed++;
    assert.throws(()=>Lab.stopping(rows, 30, '4s'));
});

test('local smoke import reconstructs a complete sequence and rejects invalid input', () => {
    const r = shortRun();
    r.requests[0][4] = 0;
    r.requests[0][8] = 11;
    const summary = Lab.readSmoke(r);
    assert.equal(summary.valid, 1799);
    assert.equal(summary.mvcc, 1);
    assert.equal(summary.p95, 501);
    assert.deepEqual(summary.groups.map(g=>g.sizes.length), [40,14,70]);
    for (const edit of [
        d => d.changes.reverse(), d => d.changes[0][3] = 100, d => d.revision = '<svg>',
        d => d.requests.pop(), d => d.requests[1] = d.requests[0],
        d => d.requests[0][6] = 2, d => d.requests[0][2] = -3,
        d => d.requests[0][4] = 1, d => d.requests[0][5] = 47
    ]) {
        const invalid = structuredClone(r);
        edit(invalid);
        assert.throws(() => Lab.readSmoke(invalid));
    }
});

test('peer replies must match both of the last valid updates to the selected key', () => {
    const r = shortRun();
    const previous = 'a'.repeat(24), current = 'b'.repeat(24);
    r.model = {org:'org21', versions:[
        {height:113, index:2, seq:161, id:previous}, {height:123, index:2, seq:171, id:current}
    ], replies:[1,2].map(peer=>({peer,current,previous,seq:171}))};
    assert.equal(Lab.readSmoke(r).model.org,'org21');
    for (const edit of [
        d => d.model.replies[1].current = previous, d => d.model.versions[1].index = 1,
        d => d.model.versions[0].id = '<svg>', d => d.model.org = 'org22',
        d => d.model.replies[0].peer = 2, d => d.model.versions.reverse()
    ]) {
        const invalid = structuredClone(r);
        edit(invalid);
        assert.throws(() => Lab.readSmoke(invalid));
    }
});
