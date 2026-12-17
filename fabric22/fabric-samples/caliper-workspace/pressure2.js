// Caliper fixed-rate pacing extended to piecewise constant rates.
const fs=require('fs'),path=require('path');
exports.createRateController=(test,stats,i)=>{
 const {rates,seconds}=test.getRateControlSpec().opts,workers=test.getWorkersNumber();
 const file=path.join(process.env.FC_DIR,'worker'+i+'.csv');
 let last=0;
 function sample(n){
  const now=Date.now();
  if(now-last>=250){fs.appendFileSync(file,[now,stats.getRoundStartTime(),n,stats.getTotalFinishedTx()].join(',')+'\n');last=now}
 }
 return {
  async applyRateControl(){
   let n=stats.getTotalSubmittedTx();sample(n);
   let target=0;
   for(const rate of rates){
    const quota=seconds*rate/workers;
    target+=Math.min(n,quota)*workers*1000/rate;
    n-=quota;
    if(n<=0)break;
   }
   await new Promise(r=>setTimeout(r,Math.max(0,target+stats.getRoundStartTime()-Date.now())));
  },
  async end(){last=0;sample(stats.getTotalSubmittedTx())}
 }
}

