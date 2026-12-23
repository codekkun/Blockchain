// Offline I/O check. No SDK, network, or transaction submission.
const fs=require('fs'),path=require('path'),{once}=require('events');
async function run(){
 const dir=path.resolve(process.argv[2]),rows=[];
 for(const file of fs.readdirSync(dir).filter(f=>/^tx-.*jsonl$/.test(f)))
  rows.push(...fs.readFileSync(path.join(dir,file),'utf8').trim().split(/\r?\n/).map(x=>JSON.parse(x)));
 rows.sort((a,b)=>a[1]-b[1]);
 const temp=path.join(dir,'replay-'+process.pid+'.tmp');
 const start=performance.now(),writer=fs.createWriteStream(temp,{flags:'wx'});
 for(const row of rows)if(!writer.write(JSON.stringify(row)+'\n'))await once(writer,'drain');
 writer.end();await once(writer,'close');
 const ms=performance.now()-start,bytes=fs.statSync(temp).size;
 fs.unlinkSync(temp);
 console.log(JSON.stringify({events:rows.length,ms,bytes,eventsPerSecond:rows.length*1000/ms}));
}
run().catch(e=>{console.error(e);process.exitCode=1});
