'use strict';
// Observe early rejection without replacing the promise awaited by waitForEvents.
const path = require('path');
const sdk = path.resolve(__dirname, '../runtime/caliper/node_modules/fabric-network');
if (require(sdk + '/package.json').version !== '2.2.12') throw Error('Review SDK event handler version');
const {TransactionEventHandler} = require(sdk + '/lib/impl/event/transactioneventhandler');
const proto = TransactionEventHandler.prototype;
const listen = proto.startListening;
proto.startListening = function (...args) {
    this.notificationPromise.catch(() => {});
    return listen.apply(this, args);
};
