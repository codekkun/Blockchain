#!/bin/bash
set -eo pipefail
if [[ $1 == genesis ]]; then
 mkdir -p system-genesis-block channel-artifacts
 bash organizations/ccp-generate.sh
 export FABRIC_CFG_PATH=$PWD/configtx
 test -s system-genesis-block/genesis.block || configtxgen -profile TwoOrgsOrdererGenesis -channelID system-channel -outputBlock system-genesis-block/genesis.block
 test -s channel-artifacts/mychannel.tx || configtxgen -profile TwoOrgsChannel -channelID mychannel -outputCreateChannelTx channel-artifacts/mychannel.tx
 exit
fi

source scripts/envVar.sh
export FABRIC_CFG_PATH=/etc/hyperledger/fabric
ord=(-o orderer.example.com:7050 --tls --cafile "$ORDERER_CA")
both=(--peerAddresses peer0.org1.example.com:7051 --tlsRootCertFiles "$PEER0_ORG1_CA" --peerAddresses peer0.org2.example.com:9051 --tlsRootCertFiles "$PEER0_ORG2_CA")
cc=(-C mychannel -n fedchain --version 1.0 --sequence 1)
a=channel-artifacts
setGlobalsCLI 1
fetch(){
 peer channel fetch config "$a/config.pb" -c mychannel "${ord[@]}"
 configtxlator proto_decode --input "$a/config.pb" --type common.Block | jq '.data.data[0].payload.data.config.channel_group.groups' > "$a/config.json"
}
if [[ $1 == deploy ]]; then
 if ! test -s "$a/mychannel.block"; then
  peer channel create -c mychannel -f "$a/mychannel.tx" "${ord[@]}" --outputBlock "$a/mychannel.block"
 fi
 for i in 1 2; do
  setGlobalsCLI "$i"
  peer channel list | grep -qx mychannel || peer channel join -b "$a/mychannel.block"
 done
 for i in 1 2; do
  setGlobalsCLI "$i"
  fetch
  if ! jq -e ".Application.groups.Org${i}MSP.values.AnchorPeers.value.anchor_peers[0].host" "$a/config.json"; then
   bash -e scripts/setAnchorPeer.sh "$i" mychannel
   sleep 3
  fi
 done
fi
if [[ $1 == deploy || $1 == package ]]; then
 pkg=$a/fedchain.tar.gz
 test -s "$pkg" || peer lifecycle chaincode package "$pkg" --path ../chaincode/fedchain/go --lang golang --label fcfresh_fedchain_1
 if [[ $1 == package ]]; then exit 0; fi
 id=fcfresh_fedchain_1:$(sha256sum "$pkg" | cut -d' ' -f1)
 for i in 1 2; do
  setGlobalsCLI "$i"
  peer lifecycle chaincode queryinstalled | grep -F "$id" || peer lifecycle chaincode install "$pkg"
 done
 if ! peer lifecycle chaincode querycommitted -C mychannel | grep 'Name: fedchain,'; then
  for i in 1 2; do
   setGlobalsCLI "$i"
   if ! peer lifecycle chaincode queryapproved -C mychannel -n fedchain --sequence 1 | grep -F "$id"; then
    peer lifecycle chaincode approveformyorg "${ord[@]}" "${cc[@]}" --package-id "$id"
   fi
  done
  peer lifecycle chaincode checkcommitreadiness "${cc[@]}" --output json | jq -e '.approvals.Org1MSP and .approvals.Org2MSP'
  peer lifecycle chaincode commit "${ord[@]}" "${cc[@]}" "${both[@]}"
 fi
 if ! test -e "$a/init.started"; then
  touch "$a/init.started"
  peer chaincode invoke -C mychannel -n fedchain "${ord[@]}" "${both[@]}" --waitForEvent -c '{"Args":["InitLedger"]}'
 fi
fi
fetch
jq -e '.Orderer.values | {batch:.BatchSize.value,timeout:.BatchTimeout.value,consensus:.ConsensusType.value.type} | ., (.batch.max_message_count==10 and .timeout.timeout=="4s" and .consensus=="etcdraft" and .batch.absolute_max_bytes==104857600 and .batch.preferred_max_bytes==104857600)' "$a/config.json"
for i in 1 2; do
 setGlobalsCLI "$i"
 peer lifecycle chaincode querycommitted -C mychannel -n fedchain
 peer chaincode query -C mychannel -n fedchain -c '{"Args":["GetGlobalModelMetaInfo"]}' | tee "$a/global$i.json" | jq -e '.curHashId != "" and (.clusters|length)>0'
 peer channel getinfo -c mychannel | sed 's/^.*Blockchain info: //' | tee "$a/height$i.json"
 jq -e '.height>0' "$a/height$i.json"
done
cmp "$a/global1.json" "$a/global2.json"
cmp "$a/height1.json" "$a/height2.json"

if [[ $1 == verify ]]; then
 # Deployment blocks only. Never scan later experiment blocks.
 for b in 0 1 2 3 4 5 6; do
  peer channel fetch "$b" /tmp/block.pb -c mychannel "${ord[@]}" >/dev/null
  configtxlator proto_decode --input /tmp/block.pb --type common.Block | jq -c '{block:.header.number,transactions:(.data.data|length),types:[.data.data[].payload.header.channel_header.type]}'
 done
fi
