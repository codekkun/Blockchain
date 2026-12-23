'use strict';
// Read each business transaction once, including invalid transactions and their codes.
const fs = require('fs');
const path = require('path');
const {Gateway, Wallets} = require('fabric-network');
const {common, protos, orderer, rwset, kvrwset} = require('fabric-protos');

function decode(raw, height) {
    const block = common.Block.decode(raw);
    if (Number(block.header.number) !== height) throw Error('Wrong block height');
    return block.data.data.map((data, index) => {
        const payload = common.Payload.decode(common.Envelope.decode(data).payload);
        const head = common.ChannelHeader.decode(payload.header.channel_header);
        const code = block.metadata.metadata[2][index];
        if (head.type === 1) {
            const values = common.ConfigEnvelope.decode(payload.data).config.channel_group.groups.Orderer.values;
            return {height, code, count: orderer.BatchSize.decode(values.BatchSize.value).max_message_count,
                timeout: orderer.BatchTimeout.decode(values.BatchTimeout.value).timeout};
        }
        if (head.type !== 3) throw Error('Unexpected envelope type ' + head.type);
        const action = protos.Transaction.decode(payload.data).actions[0];
        const decoded = protos.ChaincodeActionPayload.decode(action.payload);
        const proposal = decoded.chaincode_proposal_payload;
        const input = protos.ChaincodeProposalPayload.decode(proposal).input;
        const spec = protos.ChaincodeInvocationSpec.decode(input).chaincode_spec;
        const [op, org, hash, , round, planned] = spec.input.args.map(a => a.toString());
        if (spec.chaincode_id.name !== 'fedchain' || op !== 'UpdateLocalModel') {
            throw Error('Unrelated transaction at height ' + height);
        }
        const response = protos.ProposalResponsePayload.decode(decoded.action.proposal_response_payload);
        const results = protos.ChaincodeAction.decode(response.extension).results;
        const ns = rwset.TxReadWriteSet.decode(results).ns_rwset.filter(s => s.namespace === 'fedchain');
        if (ns.length !== 1) throw Error('Missing or duplicate fedchain namespace');
        const state = kvrwset.KVRWSet.decode(ns[0].rwset);
        if (state.reads.length !== 1 || state.writes.length !== 1 ||
            state.reads[0].key !== org || state.writes[0].key !== org || state.writes[0].is_delete) {
            throw Error('Unexpected read/write set at ' + height + '/' + index);
        }
        const version = state.reads[0].version;
        return {height, index, code, txid: head.tx_id, org, hash, round: Number(round),
            planned: Number(planned), argBytes: spec.input.args.reduce((n, a) => n + a.length, 0),
            readBlock: version ? Number(version.block_num) : null,
            readIndex: version ? Number(version.tx_num) : null};
    });
}

async function main(start, end) {
    const lab = process.env.FEDCHAIN_NATIVE_CONFIG ? '.native-lab' : '.lab';
    const config = require(path.resolve(__dirname, '..', lab, 'network.json')).organizations[0];
    const id = config.identities.certificates[0];
    const wallet = await Wallets.newInMemoryWallet();
    await wallet.put('reader', {type: 'X.509', mspId: config.mspid, credentials: {
        certificate: fs.readFileSync(id.clientSignedCert.path, 'utf8'),
        privateKey: fs.readFileSync(id.clientPrivateKey.path, 'utf8')}});
    const gateway = new Gateway();
    try {
        await gateway.connect(require(path.resolve(config.connectionProfile.path)), {
            wallet, identity: 'reader', discovery: {enabled: true, asLocalhost: true}});
        const network = await gateway.getNetwork('mychannel');
        if (process.argv[2] === '--feed') {
            // The preceding committed block is the handshake for this trial.
            const dir = process.env.FC_DIR;
            const previous = Number(process.argv[3]) - 1;
            const file = path.join(dir, 'peer-feed.jsonl');
            const listener = async block => {
                const h = Number(block.blockNumber);
                const ids = block.getTransactionEvents()
                    .filter(tx => Number(tx.transactionData.type) === common.HeaderType.ENDORSER_TRANSACTION)
                    .map(tx => tx.transactionId);
                fs.appendFileSync(file, JSON.stringify([h, Date.now(), ids]) + '\n');
            };
            await network.addBlockListener(listener, {type: 'filtered', startBlock: previous});
            await new Promise(resolve => {
                process.stdin.once('end', resolve);
                process.stdin.resume();
            });
            network.removeBlockListener(listener);
            return;
        }
        if (process.argv[2] === '--ready') {
            for (const msp of ['Org1MSP', 'Org2MSP']) {
                if (!network.getChannel().getEndorsers(msp).length) throw Error('Missing endorser for ' + msp);
            }
            const record = await network.getContract('fedchain').evaluateTransaction('GetLocalModelMetaInfo', 'org99');
            if (!JSON.parse(record.toString()).curHashId) throw Error('Missing org99');
            return;
        }
        const qscc = network.getContract('qscc');
        for (let i = start; i < end; i += 6) {
            const reads = Array.from({length: Math.min(6, end - i)}, async (_, j) => {
                const raw = await qscc.evaluateTransaction('GetBlockByNumber', 'mychannel', String(i+j));
                const decoded = decode(raw, i+j);
                if (process.argv[4] === '--size') decoded[0].blockBytes = raw.length;
                return decoded;
            });
            for (const group of await Promise.all(reads)) {
                for (const row of group) process.stdout.write(JSON.stringify(row) + '\n');
            }
        }
    } finally {
        gateway.disconnect();
    }
}
main(Number(process.argv[2]), Number(process.argv[3])).catch(e => { console.error(e); process.exitCode = 1; });
