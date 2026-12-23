'use strict';
const {WorkloadModuleBase} = require('@hyperledger/caliper-core');
const {createHash} = require('crypto');
const fs = require('fs');
const path = require('path');
const {millis, monotonic} = require('./clock');

function request(mode, seed, worker, seq, planned) {
    const base = seq % 10;
    const index = {W1: base, W2: (seq + worker) % 10, W3: 10 * worker + base}[mode];
    if (index === undefined && mode !== 'W4') throw Error('Unknown workload ' + mode);
    // Preserve W3's key width (4 bytes for worker 0, 5 for the others).
    // Preload these exact keys once; each is then updated only once per trial.
    if (mode === 'W4' && (seq < 1 || seq > 0xfff)) throw Error('W4 per-worker quota exceeds 4095');
    const org = mode === 'W4' ? 'w' + (worker || '') + seq.toString(16).padStart(3, '0') : 'org' + index;
    // A request has the same ID and vector in every member of a paired trial.
    const hash = createHash('sha256').update([seed, worker, seq].join('/')).digest('hex').slice(0, 24);
    let state = parseInt(hash.slice(0, 8), 16);
    const vector = Array.from({length: 100}, () => {
        state = (Math.imul(1664525, state) + 1013904223) >>> 0;
        return state / 4294967296;
    });
    // Compensate for differing key lengths in both org and URL.
    const url = './' + org + '/' + hash + '_'.repeat(2 * (5 - org.length));
    return [org, hash, url, String(seq), String(planned), JSON.stringify(vector)];
}

class Upload extends WorkloadModuleBase {
    async initializeWorkloadModule(...args) {
        await super.initializeWorkloadModule(...args);
        this.seq = 0;
        this.file = path.join(process.env.FC_DIR, 'client-' + this.workerIndex + '.jsonl');
        if (this.roundArguments.recordInput) {
            this.issued = path.join(process.env.FC_DIR, 'issued-' + this.workerIndex + '.jsonl');
        }
    }

    async submitTransaction() {
        const {mode, seed} = this.roundArguments;
        const worker = this.workerIndex;
        const seq = ++this.seq;
        const planned = require('./pace').planned();
        const params = request(mode, seed, worker, seq, planned);
        const [org, hash] = params;
        const before = millis();
        const submitted = this.sutAdapter.sendRequests({
            contractId: 'fedchain', contractFunction: 'UpdateLocalModel',
            invokerIdentity: 'Admin@org1.example.com', contractArguments: params, readOnly: false
        });
        if (this.issued) fs.appendFileSync(this.issued, JSON.stringify([seq, before]) + '\n');
        const status = await submitted;
        const after = millis();
        const record = {worker, seq, planned, org, hash, txid: status.GetID(),
            sent: monotonic || this.issued ? before : status.GetTimeCreate(),
            final: monotonic ? after : status.GetTimeFinal(), status: status.GetStatus()};
        fs.appendFileSync(this.file, JSON.stringify(record) + '\n');
    }
}

module.exports = {request, createWorkloadModule: () => new Upload()};
