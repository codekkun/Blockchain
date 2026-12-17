'use strict';
const fs = require('fs');
const path = require('path');
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
let planned;

exports.planned = () => planned;
exports.createRateController = (test, stats, worker) => {
    const dir = process.env.FC_DIR;
    const {stages} = test.getRateControlSpec().opts;
    const workers = test.getWorkersNumber();
    const offsets = [];
    let start = 0;
    for (const [seconds, rate] of stages) {
        const n = seconds * rate / workers;
        if (!Number.isInteger(n) || n <= 0) throw Error('Invalid per-worker quota');
        for (let j = 0; j < n; ++j) offsets.push(start + Math.round(j * 1000 * workers / rate));
        start += seconds * 1000;
    }
    const ready = path.join(dir, 'ready-' + worker);
    const clock = path.join(dir, 'origin');
    const samples = path.join(dir, 'samples-' + worker + '.csv');
    let origin, last = 0;
    function sample() {
        const now = Date.now();
        if (now - last >= 250) {
            fs.appendFileSync(samples, [now, stats.getTotalSubmittedTx(), stats.getTotalFinishedTx()].join(',') + '\n');
            last = now;
        }
    }
    return {
        async applyRateControl() {
            if (!origin) {
                fs.writeFileSync(ready, '', {flag: 'wx'});
                const deadline = Date.now() + 45000;
                while (!fs.existsSync(clock)) {
                    if (Date.now() > deadline) throw Error('Missing start signal');
                    await sleep(20);
                }
                origin = Number(fs.readFileSync(clock, 'utf8'));
            }
            planned = origin + offsets[stats.getTotalSubmittedTx()];
            if (!Number.isFinite(planned)) throw Error('Invalid schedule');
            await sleep(Math.max(0, planned - Date.now()));
            sample();
        },
        async end() {
            last = 0;
            sample();
        }
    };
};
