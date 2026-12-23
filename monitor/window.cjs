require('./trace.cjs');
const fs=require('fs'),path=require('path'),Module=require('module');
const load=Module._load;
Module._load=function(request,...args){
 const type=load.call(this,request,...args);
 if(request==='./caliper-worker' && type.prototype.runDuration){
   Module._load=load;
   const run=type.prototype.runDuration;
   type.prototype.runDuration=async function(...params){
     const start=this.internalTxObserver.getCurrentStatistics().getRoundStartTime();
     const task=run.apply(this,params);
     fs.writeFileSync(path.join(process.env.FCF_DIR,'start-'+process.pid+'.txt'),String(start));
     return task;
   };
 }
 return type;
};
