'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
process.env.NODE_PATH = path.join(__dirname, '../.deps/caliper/node_modules');
require('module').Module._initPaths();
const {request} = require('../experiments/workload');

test('the seed and request schedule reproduce identical payloads across arms', () => {
    for (let i = 0; i < 10; i++) {
        for (let j = 1; j <= 15; j++) {
            const arms = ['W1', 'W2', 'W3', 'W4'].map(mode => request(mode, 123, i, j, 1000));
            assert.deepEqual(arms[0], request('W1', 123, i, j, 1000));
            assert.notEqual(arms[0][1], request('W1', 124, i, j, 1000)[1]);
            for (const args of arms) {
                assert.equal(args[1], arms[0][1]);
                assert.deepEqual(args.slice(3), arms[0].slice(3));
                assert.equal(JSON.parse(args[5]).length, 100);
                assert.equal(Buffer.byteLength(JSON.stringify(args)), Buffer.byteLength(JSON.stringify(arms[0])));
            }
        }
    }
    assert.throws(() => request('typo', 123, 0, 1, 1000));
});

test('W4 gives every upload its own preloaded key with the same argument size as W3', () => {
    const keys = new Set();
    for (let worker = 0; worker < 10; ++worker) {
        for (let seq = 1; seq <= 1875; ++seq) {
            const args = [42, worker, seq, 1797498660406];
            const a = request('W3', ...args), b = request('W4', ...args);
            assert.equal(a[0].length, b[0].length);
            assert.equal(a[1], b[1]);
            assert.deepEqual(a.slice(3), b.slice(3));
            assert.equal(a[2].length, b[2].length);
            keys.add(b[0]);
        }
    }
    assert.equal(keys.size, 18750);
    assert.throws(() => request('W4', 42, 0, 4096, 0));
});

test('synchronous block-level key distribution and per-worker isolation', () => {
    const unique = {W1: [1,2,3,4,5], W2: [10,10,10,10,10], W3: [10,20,30,40,50]};
    for (const mode of Object.keys(unique)) {
        const keys = [], ids = new Set();
        for (let seq = 1; seq <= 300; seq++) {
            for (let worker = 0; worker < 10; worker++) {
                const [key, hash] = request(mode, 42, worker, seq, 0);
                keys.push(key);
                ids.add(hash);
                if (mode === 'W3') assert.equal(Math.floor(Number(key.slice(3))/10), worker);
            }
        }
        assert.equal(ids.size, 3000);
        for (const size of [10,20,30,40,50]) {
            for (let off = 0; off < keys.length; off += size) {
                assert.equal(new Set(keys.slice(off,off+size)).size, unique[mode][size/10-1]);
            }
        }
    }
});
