// Read committed blocks from Org1 after drain, not from the orderer.
const fs=require('fs'), path=require('path'), from=require('module').createRequire(path.resolve('package.json'));
const {Gateway,Wallets}=from('fabric-network');
const {common:c,protos:p}=from('fabric-protos');
const dir=path.resolve(process.argv[2]);
const read=f=>JSON.parse(fs.readFileSync(f));
const start=read(dir+'/pre/peer1.json').height,end=read(dir+'/post/peer1.json').height;
const profile=read('profile.json'), identity=read('../generated_configs/admins.json')['org1.example.com'];
const gw=new Gateway();
async function main(){
 const wallet=await Wallets.newInMemoryWallet();
 await wallet.put('audit',{credentials:{certificate:fs.readFileSync(identity.cert,'utf8'),privateKey:fs.readFileSync(identity.key,'utf8')},type:'X.509',mspId:'Org1MSP'});
 await gw.connect(profile,{wallet,identity:'audit',discovery:{enabled:false}});
 const network=await gw.getNetwork('mychannel'), qs=network.getContract('qscc');
 const peer=network.getChannel().getEndorsers('Org1MSP')[0];
 if(peer.name!=='peer0.org1.example.com')throw Error(peer.name);
 const codes=Object.fromEntries(Object.entries(p.TxValidationCode).map(([k,v])=>[v,k]));
 const rows=[];
 for(let n=start;n<end;n++){
  const tx=qs.createTransaction('GetBlockByNumber');tx.setEndorsingPeers([peer]);
  const b=c.Block.decode(await tx.evaluate('mychannel',String(n)));
  if(Number(b.header.number)!==n)throw Error('height');
  for(const [i,e] of b.data.data.entries()){
   const payload=c.Payload.decode(c.Envelope.decode(e).payload);
   const h=c.ChannelHeader.decode(payload.header.channel_header);
   if(h.type!==3)continue;
   const action=p.ChaincodeActionPayload.decode(p.Transaction.decode(payload.data).actions[0].payload);
   const spec=p.ChaincodeInvocationSpec.decode(p.ChaincodeProposalPayload.decode(action.chaincode_proposal_payload).input).chaincode_spec;
   const [fn,org,hash]=spec.input.args.slice(0,3).map(x=>x.toString());
   const response=p.ChaincodeAction.decode(p.ProposalResponsePayload.decode(action.action.proposal_response_payload).extension).response;
   rows.push([n,h.tx_id,codes[b.metadata.metadata[2][i]],spec.chaincode_id.name,fn,org,hash,response.status]);
  }
 }
 console.log(start,end,rows.length,rows[0]);
 fs.writeFileSync(dir+'/ledger.json',JSON.stringify(rows),{flag:'wx'});
}
main().catch(e=>{console.error(e);process.exitCode=1}).finally(()=>gw.disconnect());
