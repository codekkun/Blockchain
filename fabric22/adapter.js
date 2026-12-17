const fs=require('fs'), {Gateway,Wallets}=require('../.deps/caliper/node_modules/fabric-network'),{common:c,protos:p}=require('../.deps/caliper/node_modules/fabric-protos');
const dir='./fabric-samples/blockchain-network/organizations/peerOrganizations/org1.example.com/',m=dir+'users/Admin@org1.example.com/msp/',g=new Gateway();
async function audit(){
const wallet=await Wallets.newInMemoryWallet();
await wallet.put('a',{type:'X.509',mspId:'Org1MSP',credentials:{certificate:fs.readFileSync(m+'signcerts/cert.pem','utf8'),privateKey:fs.readFileSync(m+'keystore/'+fs.readdirSync(m+'keystore')[0],'utf8')}});
await g.connect(require(dir+'connection-org1.json'),{wallet,identity:'a',discovery:{enabled:true,asLocalhost:true}});
const q=(await g.getNetwork('mychannel')).getContract('qscc');
const height=Number(c.BlockchainInfo.decode(await q.evaluateTransaction('GetChainInfo','mychannel')).height);
const cc=(await g.getNetwork('mychannel')).getContract('fedchain');
const send=x=>console.log(JSON.stringify(x));
send({height});
require('readline').createInterface({input:process.stdin}).on('line',async line=>{
 const {id,op,args}=JSON.parse(line),begin=Date.now();
 try{
 const t=cc.createTransaction('Update'+op+'Model');
 await t.submit(...args);
 let state=JSON.parse((await cc.evaluateTransaction('Get'+op+'ModelMetaInfo',...(op==='Global'?[]:[args[0]]))).toString());
 if(op==='Local' && state.curHashId!==args[1] || op==='Cluster' && (state.modelUrl!==args[1]||state.round!==+args[2]) ||op==='Global' && state.curHashId!==args[0]) throw Error('state mismatch');
 send({id,op,txid:t.getTransactionId(),begin,end:Date.now(),chainRound:state.round});
 }catch(e){send({id,error:String(e)})}
}).on('close',()=>g.disconnect());
}
audit().catch(e=>{console.error(e);process.exit(1)})
