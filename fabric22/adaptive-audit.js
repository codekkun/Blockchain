const fs=require('fs'), {Gateway,Wallets}=require('../.deps/caliper/node_modules/fabric-network'),{common:c,protos:p}=require('../.deps/caliper/node_modules/fabric-protos');
const dir='./fabric-samples/blockchain-network/organizations/peerOrganizations/org1.example.com/',m=dir+'users/Admin@org1.example.com/msp/',g=new Gateway();
async function audit(){
const wallet=await Wallets.newInMemoryWallet();
await wallet.put('a',{type:'X.509',mspId:'Org1MSP',credentials:{certificate:fs.readFileSync(m+'signcerts/cert.pem','utf8'),privateKey:fs.readFileSync(m+'keystore/'+fs.readdirSync(m+'keystore')[0],'utf8')}});
await g.connect(require(dir+'connection-org1.json'),{wallet,identity:'a',discovery:{enabled:true,asLocalhost:true}});
const q=(await g.getNetwork('mychannel')).getContract('qscc');
const height=Number(c.BlockchainInfo.decode(await q.evaluateTransaction('GetChainInfo','mychannel')).height);
const rows=[],counts={};let same=0;
for(let n=Number(process.argv[2]||8);n<height;n++){
let block=c.Block.decode(await q.evaluateTransaction('GetBlockByNumber','mychannel',String(n))),seen=new Set();
block.data.data.forEach((data,i)=>{
const payload=c.Payload.decode(c.Envelope.decode(data).payload),h=c.ChannelHeader.decode(payload.header.channel_header);
if(h.type===1){const o=c.ConfigEnvelope.decode(payload.data).config.channel_group.groups.Orderer.values;console.log("CONFIG",n,c.BatchSize ? c.BatchSize.decode(o.BatchSize.value).max_message_count : require("../.deps/caliper/node_modules/fabric-protos").orderer.BatchSize.decode(o.BatchSize.value).max_message_count);return}if(h.type!==3)return;
const act=p.Transaction.decode(payload.data).actions[0],args=p.ChaincodeInvocationSpec.decode(p.ChaincodeProposalPayload.decode(p.ChaincodeActionPayload.decode(act.payload).chaincode_proposal_payload).input).chaincode_spec.input.args.map(a=>a.toString());
let code=block.metadata.metadata[2][i]; counts[code]=(counts[code]||0)+1;
if(seen.has(args[1])&&code===11)same++;
seen.add(args[1]);rows.push([n,i,code,h.tx_id,...args.slice(0,6)].join(','));
});
}
fs.writeFileSync((process.argv[3]||'run01')+'.csv',['block,position,validationCode,txid,operation,org,hash,url,round,timestamp',...rows].join('\n'));
console.log({height,counts,same,transactions:rows.length});
}
audit().catch(e=>{console.error(e);process.exitCode=1}).finally(()=>g.disconnect());

