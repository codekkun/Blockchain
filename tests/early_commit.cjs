'use strict';
const assert = require('node:assert/strict');
require('../monitor/early_commit.cjs');
const {TransactionEventHandler:H} = require('../runtime/caliper/node_modules/fabric-network/lib/impl/event/transactioneventhandler');
async function test(status) {
    const peer = {name:'offline'};
    const network = {getGateway:()=>({getOptions:()=>({})}),removeCommitListener(){},async addCommitListener(){}};
    const h = new H('offline',network,{getPeers:()=>[peer],eventReceived(success){success()}});
    await h.startListening();
    h.listener(null,{peer,isValid:status==='VALID',transactionId:'offline',status});
    await new Promise(resolve=>setImmediate(resolve));
    if(status==='VALID') await h.waitForEvents();
    else await assert.rejects(h.waitForEvents(),{transactionCode:status,transactionId:'offline'});
    console.log('PASS',status);
}
(async()=>{for(const status of ['VALID','MVCC_READ_CONFLICT','ENDORSEMENT_POLICY_FAILURE'])await test(status)})();

