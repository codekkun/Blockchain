const {TransactionEventHandler:H}=require('./runtime/caliper/node_modules/fabric-network/lib/impl/event/transactioneventhandler')
const peer={name:'offline'}
const h=new H('offline',{getGateway:()=>({getOptions:()=>({})}),removeCommitListener(){}},{getPeers:()=>[peer],eventReceived(){}})
const wait=()=>h.waitForEvents().catch(e=>console.log('handled',e.transactionCode))
if(process.argv[2]==='before')wait()
h.listener(null,{peer,isValid:false,transactionId:'offline',status:'MVCC_READ_CONFLICT'})
if(process.argv[2]==='after')setImmediate(wait)
