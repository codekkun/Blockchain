'use strict';
// Linux native batches share the manager's monotonic epoch. Compose keeps the
// original Caliper timestamps because its peer logger runs in a separate VM.
const offset = Number(process.env.FC_MONOTONIC_OFFSET);
const monotonic = Number.isSafeInteger(offset) && process.platform === 'linux';
function millis() {
    return monotonic ? Number(process.hrtime.bigint() / 1000000n) + offset : Date.now();
}
module.exports = {millis, monotonic};
