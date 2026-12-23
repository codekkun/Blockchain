'use strict';
// Same SDK events and file layout as KUN monitor/{window,trace}.cjs.
// All timestamps use the observer's shared Linux monotonic epoch (lab.millis).
const fs = require('fs');
const path = require('path');
const Module = require('module');
const { Transaction } = require('fabric-network/lib/transaction');
const offset = Number(process.env.FC_MONOTONIC_OFFSET);
if (!Number.isSafeInteger(offset)) throw new Error('Missing native clock offset');
const millis = () => Number(process.hrtime.bigint() / 1000000n) + offset;
// Caliper 0.5.0 uses Date.now() both for fixed-rate pacing and for runDuration.
// Keep these on the same monotonic clock as the ledger observer across WSL wall-clock steps.
// Only processes launched for this benchmark load this module. The host clock is untouched.
Date.now = millis;
// fabric-network 2.2.12 listens before awaiting the Orderer ack. Attach a
// diagnostic rejection handler immediately, otherwise Node may kill a worker
// on an early conflict/timeout. Do not replace or resolve the original promise:
// waitForEvents() must still observe the original failure.
const { TransactionEventHandler } =
    require('fabric-network/lib/impl/event/transactioneventhandler');
const listen = TransactionEventHandler.prototype.startListening;
TransactionEventHandler.prototype.startListening = function (...args) {
    this.notificationPromise.catch(err => {
        if (!err.transactionCode) console.warn('Fabric event error', err.name, this.transactionId);
    });
    return listen.apply(this, args);
};
const file = (name, ext) => path.join(process.env.FCF_DIR, name + '-' + process.pid + ext);

const load = Module._load;
Module._load = function (name, ...rest) {
    const type = load.call(this, name, ...rest);
    if (name === './caliper-worker' && type.prototype.runDuration) {
        Module._load = load;
        const run = type.prototype.runDuration;
        type.prototype.runDuration = function (...args) {
            const start = this.internalTxObserver.getCurrentStatistics().getRoundStartTime();
            const t0 = start;
            const task = run.apply(this, args);
            fs.writeFileSync(file('start', '.txt'), String(t0), {flag: 'wx'});
            return task;
        };
    }
    return type;
};

let out;
const submit = Transaction.prototype.submit;
Transaction.prototype.submit = async function (...args) {
    if (this.name !== 'UpdateLocalModel') return submit.apply(this, args);
    out ??= fs.createWriteStream(file('tx', '.jsonl'), {flags: 'ax'});
    const id = this.getTransactionId();
    const before = performance.now();
    out.write(JSON.stringify([id, millis(), args[0], args[1]]) + '\n');
    const cost = performance.now() - before;
    let status = 'VALID', message = '';
    try {
        return await submit.apply(this, args);
    } catch (err) {
        message = String(err.message).slice(0, 350);
        status = err.transactionCode ||
            (/timeout|timed out|deadline exceeded/i.test(message) ? 'TIMEOUT' : 'ERROR');
        throw err;
    } finally {
        out.write(JSON.stringify([id, millis(), status, message, cost, 0]) + '\n');
    }
};
