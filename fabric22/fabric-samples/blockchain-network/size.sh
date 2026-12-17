#!/bin/bash
set -eo pipefail
source scripts/envVar.sh
source scripts/configUpdate.sh
setGlobals 1
mkdir -p /tmp/config
cd /tmp/config
ord=(-o localhost:7050 --ordererTLSHostnameOverride orderer.example.com -c mychannel --tls --cafile "$ORDERER_CA")
readcfg(){
 peer channel fetch config cfg.pb "${ord[@]}"
 configtxlator proto_decode --input cfg.pb --type common.Block | jq '.data.data[0].payload.data.config' >cfg.json
}
readcfg
key='.channel_group.groups.Orderer.values.BatchSize.value.max_message_count'
jq -e '.channel_group.groups.Orderer.values.BatchTimeout.value.timeout=="4s"' cfg.json
if [[ $(jq "$key" cfg.json) != "$1" ]];then
 jq "$key=$1" cfg.json >new.json
 createConfigUpdate mychannel cfg.json new.json update.pb 2>/tmp/update.log
 CORE_PEER_LOCALMSPID=OrdererMSP CORE_PEER_MSPCONFIGPATH=/lab/blockchain-network/organizations/ordererOrganizations/example.com/users/Admin@example.com/msp peer channel update -f update.pb "${ord[@]}"
 sleep 2
 readcfg
fi
jq -e "$key==$1" cfg.json
for i in 1 2;do
 cd /lab/blockchain-network
 setGlobals $i
 peer channel getinfo -c mychannel
done
