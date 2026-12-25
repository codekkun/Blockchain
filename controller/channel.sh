#!/bin/bash
set -eo pipefail
source scripts/envVar.sh
export FABRIC_CFG_PATH=/etc/hyperledger/fabric
setGlobalsCLI 1
admin="$PWD/organizations/ordererOrganizations/example.com/users/Admin@example.com/msp"
cd /audit
ord=(-o orderer.example.com:7050 --tls --cafile "$ORDERER_CA")
readconfig(){
 peer channel fetch config "$1.pb" -c mychannel "${ord[@]}"
 configtxlator proto_decode --input "$1.pb" --type common.Block | jq '.data.data[0].payload.data.config' >"$1.json"
 jq -e '.channel_group.groups.Orderer.values.BatchSize.value.max_message_count' "$1.json"
}
# envVar.sh resolves MSP paths relative to the network folder.
syncpeers(){
 for pass in {1..30}; do
  for i in 1 2; do
   cd /samples/blockchain-network
   setGlobalsCLI "$i"
   cd /audit
   peer channel getinfo -c mychannel | sed 's/^.*Blockchain info: //' > "peer$i.json"
   jq -e '.height > 0' "peer$i.json" >/dev/null
  done
  peer channel fetch newest latest.pb -c mychannel "${ord[@]}"
  h=$(configtxlator proto_decode --input latest.pb --type common.Block | jq '.header.number|tonumber+1')
  if cmp -s peer1.json peer2.json && [[ $(jq .height peer1.json) == "$h" ]]; then cat peer1.json; return; fi
  sleep 1
 done
 exit 1
}
if [[ ${2:-} != live ]]; then syncpeers; fi
readconfig before
if [[ $1 == status ]]; then
 for i in 1 2; do
  cd /samples/blockchain-network
  setGlobalsCLI "$i"
  cd /audit
  peer lifecycle chaincode querycommitted -C mychannel -n fedchain
  peer chaincode query -C mychannel -n fedchain -c '{"Args":["GetLocalModelMetaInfo","org1"]}' > "org1-peer$i.json"
 done
 cmp org1-peer1.json org1-peer2.json
 exit
fi
case "$1" in 10|20|30|40|50) ;; *) exit 2;; esac
field=.channel_group.groups.Orderer.values.BatchSize.value.max_message_count
if [[ $(jq "$field" before.json) == "$1" ]]; then exit 0; fi
jq "$field=$1" before.json > desired.json
for n in before desired; do configtxlator proto_encode --input "$n.json" --type common.Config --output "$n.config"; done
configtxlator compute_update --channel_id mychannel --original before.config --updated desired.config --output delta.pb
configtxlator proto_decode --input delta.pb --type common.ConfigUpdate > delta.json
jq '{payload:{header:{channel_header:{channel_id:"mychannel",type:2}},data:{config_update:.}}}' delta.json | configtxlator proto_encode --type common.Envelope > update.tx
(
 export CORE_PEER_LOCALMSPID=OrdererMSP CORE_PEER_MSPCONFIGPATH="$admin"
 peer channel signconfigtx -f update.tx
)
peer channel update -c mychannel -f update.tx "${ord[@]}"
for pass in {1..20}; do
 sleep 1
 readconfig after
 if [[ $(jq "$field" after.json) == "$1" ]]; then
  jq -S '.channel_group.groups.Orderer.values | map_values(.value)' desired.json > expected
  jq -S '.channel_group.groups.Orderer.values | map_values(.value)' after.json > actual
  cmp expected actual
  configtxlator proto_decode --input after.pb --type common.Block | jq -r '.header.number' > config_block
  if [[ ${2:-} != live ]]; then syncpeers; fi
  exit 0
 fi
done
exit 1
