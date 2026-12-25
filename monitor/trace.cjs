// Observe SDK submit and completion without changing the workload.
const fs=require('fs'), path=require('path');
const {Transaction}=require(path.resolve('node_modules/fabric-network/lib/transaction'));
const submit=Transaction.prototype.submit;
let out,overhead=0;
process.on('exit',()=>{if(out)fs.writeFileSync(path.join(process.env.FCF_DIR,'cost-'+process.pid+'.txt'),String(overhead))});
Transaction.prototype.submit=async function(...args){
 if(this.name!=='UpdateLocalModel') return submit.apply(this,args);
 if(process.env.FCF_MEMORY && fs.existsSync(process.env.FCF_MEMORY)) return new Promise(()=>{});
 const start=performance.now();
 out??=fs.createWriteStream(path.join(process.env.FCF_DIR,'tx-'+process.pid+'.jsonl'),{flags:'ax'});
 const id=this.getTransactionId();
 const send=Date.now();
 out.write(JSON.stringify([id,send,args[0],args[1]])+'\n');
 const cost=performance.now()-start;
 let status='VALID',msg='';
 try{return await submit.apply(this,args)}
 catch(e){msg=String(e.message).slice(0,350);status=e.transactionCode||(/timeout|timed out|deadline exceeded/i.test(msg)?'TIMEOUT':'ERROR');throw e}
 finally{const t=performance.now();out.write(JSON.stringify([id,Date.now(),status,msg,cost,0])+'\n');overhead+=cost+performance.now()-t}
};
