#!/bin/bash
set -eo pipefail
source scripts/envVar.sh
export FABRIC_CFG_PATH=/etc/hyperledger/fabric
for i in 1 2; do
 setGlobalsCLI "$i"
 for n in {0..9}; do
  peer chaincode query -C mychannel -n fedchain -c "$(jq -nc --arg o "org$n" '{Args:["GetLocalModelMetaInfo",$o]}')" | jq -ec --arg o "org$n" 'select(.curHashId=="0" and .round==0 and .sparseVector==[]) | [$o,.curHashId,.round]'
 done
done
