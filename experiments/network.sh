#!/usr/bin/env bash
# The same channel, chaincode and batch updates run in Compose or local Linux.
set -euo pipefail
lab=${FC_LAB:-/lab}
src=${FC_SRC:-/src}
experiment=${FC_EXPERIMENT:-/experiment}
cd "$lab"
export FABRIC_LOGGING_SPEC=warning
export CORE_PEER_TLS_ENABLED=true
order="$lab/organizations/ordererOrganizations/example.com"
ord_host=orderer.example.com
endpoint() {
    if [[ ${FC_NATIVE:-0} == 1 ]]; then echo localhost; else echo "peer0.org$1.example.com"; fi
}
if [[ ${FC_NATIVE:-0} == 1 ]]; then ord_host=localhost; fi
ord=(-o "$ord_host:7050" --tls --cafile "$order/orderers/orderer.example.com/tls/ca.crt")
org() {
    local host=org$1.example.com port=7051
    if [[ $1 == 2 ]]; then port=9051; fi
    export CORE_PEER_LOCALMSPID=Org${1}MSP
    export CORE_PEER_ADDRESS="$(endpoint "$1"):$port"
    export CORE_PEER_MSPCONFIGPATH="$lab/organizations/peerOrganizations/$host/users/Admin@$host/msp"
    export CORE_PEER_TLS_ROOTCERT_FILE="$lab/organizations/peerOrganizations/$host/peers/peer0.$host/tls/ca.crt"
}
prepare() {
    # Published last, only after all the required build artifacts exist. Retain
    # the original package ID when a deployment is resumed after a failed step.
    if [[ -s fedchain.tgz && -s builder/fedchain && -s builder/bin/run && -s channel.tx ]]; then
        return 0
    fi
    mkdir -p builder/bin configtx
    for name in build detect; do
        tr -d '\r' < "$src/blockchain-network/builder/bin/$name" > "builder/bin/$name"
    done
    export CGO_ENABLED=0
    (cd "$src/chaincode/fedchain/go"
     go build -mod=readonly -trimpath -tags experiment -o "$lab/builder/fedchain" .
     go build -trimpath -o "$lab/builder/bin/run" "$src/blockchain-network/builder/runner.go")
    chmod +x builder/bin/* builder/fedchain
    if [[ ! -d organizations ]]; then
        cryptogen generate --config="$experiment/crypto.yaml" --output=organizations
    fi
    if [[ ! -s genesis.block ]]; then
        tr -d '\r' < "$src/blockchain-network/configtx/configtx.yaml" |
            sed -e '/MSPDir: .*org1.example.com\/msp/a\        AnchorPeers: [{Host: peer0.org1.example.com, Port: 7051}]' \
                -e '/MSPDir: .*org2.example.com\/msp/a\        AnchorPeers: [{Host: peer0.org2.example.com, Port: 9051}]' > configtx/configtx.yaml
        if [[ ${FC_NATIVE:-0} == 1 ]]; then
            # Keep MSP paths and DNS identities. Only the dial addresses change.
            sed -i -e 's/Host: peer0.org[12].example.com/Host: localhost/g' \
                -e 's/orderer.example.com:7050/localhost:7050/g' \
                -e 's/Host: orderer.example.com/Host: localhost/g' configtx/configtx.yaml
        fi
        configtxgen -configPath "$lab/configtx" -profile TwoOrgsOrdererGenesis -channelID system-channel -outputBlock genesis.block
    fi
    configtxgen -configPath "$lab/configtx" -profile TwoOrgsChannel -channelID mychannel -outputCreateChannelTx channel.tx
    # Package the same sources used by the local external builder.
    mkdir -p package
    tar -czf package/code.tar.gz -C "$src/chaincode/fedchain/go" .
    echo '{"path":"fedchain","type":"golang","label":"fedchain_1.0"}' > package/metadata.json
    tar -czf fedchain.tgz.tmp -C package metadata.json code.tar.gz
    mv fedchain.tgz.tmp fedchain.tgz
}
status() {
    for i in 1 2; do
        org "$i"
        peer channel getinfo -c mychannel
    done
}
deploy() {
    org 1
    if ! peer channel fetch 0 mychannel.block -c mychannel "${ord[@]}" 2>/dev/null; then
        peer channel create -c mychannel -f channel.tx "${ord[@]}" --outputBlock mychannel.block
    fi
    local peers=() package_id
    package_id="fedchain_1.0:$(sha256sum fedchain.tgz | cut -d' ' -f1)"
    local def=(-C mychannel -n fedchain --version 1.0 --sequence 1)
    for i in 1 2; do
        org "$i"
        peers+=(--peerAddresses "$CORE_PEER_ADDRESS" --tlsRootCertFiles "$CORE_PEER_TLS_ROOTCERT_FILE")
        if ! peer channel list | grep -qx mychannel; then
            peer channel join -b mychannel.block
        fi
        if ! peer lifecycle chaincode queryinstalled | grep -Fq "$package_id"; then
            peer lifecycle chaincode install fedchain.tgz
        fi
        if ! peer lifecycle chaincode queryapproved -C mychannel -n fedchain --sequence 1 2>/dev/null | grep -Fq "$package_id"; then
            peer lifecycle chaincode approveformyorg "${ord[@]}" "${def[@]}" --package-id "$package_id"
        fi
    done
    if ! peer lifecycle chaincode querycommitted -C mychannel -n fedchain >/dev/null 2>&1; then
        peer lifecycle chaincode commit "${ord[@]}" "${def[@]}" "${peers[@]}"
    fi
    org 1
    if [[ ! -f initialized ]]; then
        local result
        # A genesis record with a URL identifies an already initialized ledger.
        result=$(peer chaincode query -C mychannel -n fedchain -c '{"Args":["GetModelBlock","0"]}')
        jq -e '(.modelUrl | type) == "string"' <<<"$result" >/dev/null
        if [[ -z $(jq -er '.modelUrl' <<<"$result") ]]; then
            peer chaincode invoke -C mychannel -n fedchain -c '{"Args":["InitLedger"]}' "${ord[@]}" "${peers[@]}" --waitForEvent
        fi
    fi
    for i in 1 2; do
        org "$i"
        peer chaincode query -C mychannel -n fedchain -c '{"Args":["GetLocalModelMetaInfo","org99"]}' | jq -e '.curHashId | length > 0'
    done
    touch initialized
    status
}

fetch() {
    peer channel fetch config config.block -c mychannel "${ord[@]}" >/dev/null
    configtxlator proto_decode --input config.block --type common.Block |
        jq '.data.data[0].payload.data.config' >current.json
}
batch() {
    local count=$1 timeout=$2
    [[ $count =~ ^(10|20|30|40|50)$ && $timeout =~ ^(4s|20ms|50ms|100ms|200ms|500ms)$ ]] || return 2
    org 1
    local tmp
    tmp=$(mktemp -d)
    cd "$tmp"
    fetch
    local path='.channel_group.groups.Orderer.values'
    local matches="$path.BatchSize.value.max_message_count==$count and $path.BatchTimeout.value.timeout==\"$timeout\""
    if ! jq -e "$matches" current.json >/dev/null; then
        jq "$path.BatchSize.value.max_message_count=$count | $path.BatchTimeout.value.timeout=\"$timeout\"" current.json >next.json
        for f in current next; do
            configtxlator proto_encode --input "$f.json" --type common.Config --output "$f.pb"
        done
        configtxlator compute_update --channel_id mychannel --original current.pb --updated next.pb --output update.pb
        configtxlator proto_decode --input update.pb --type common.ConfigUpdate |
            jq '{payload:{header:{channel_header:{channel_id:"mychannel",type:2}},data:{config_update:.}}}' |
            configtxlator proto_encode --type common.Envelope --output envelope.pb
        CORE_PEER_LOCALMSPID=OrdererMSP CORE_PEER_MSPCONFIGPATH="$order/users/Admin@example.com/msp" \
            peer channel update -c mychannel -f envelope.pb "${ord[@]}"
        for attempt in {1..50}; do
            fetch
            if jq -e "$matches" current.json >/dev/null; then break; fi
            sleep 0.2
        done
    fi
    jq -e "$matches" current.json >/dev/null
    configtxlator proto_decode --input config.block --type common.Block | jq -c '{block:.header.number}'
    rm -f config.block current.json next.json current.pb next.pb update.pb envelope.pb
    cd "$lab"
    rmdir "$tmp"
}

anchors() {
    for i in 1 2; do
        org "$i"
        local path=".channel_group.groups.Application.groups.Org${i}MSP.values.AnchorPeers.value.anchor_peers[0].host"
        fetch
        if [[ $(jq -r "$path" current.json) == "$(endpoint "$i")" ]]; then continue; fi
        configtxgen -configPath "$lab/configtx" -profile TwoOrgsChannel -asOrg "Org${i}MSP" \
            -channelID mychannel -outputAnchorPeersUpdate "org$i.tx"
        peer channel update -c mychannel -f "org$i.tx" "${ord[@]}"
        for attempt in {1..40}; do
            fetch
            if [[ $(jq -r "$path" current.json) == "$(endpoint "$i")" ]]; then break; fi
            sleep .25
        done
        [[ $(jq -r "$path" current.json) == "$(endpoint "$i")" ]]
    done
}

case "$1" in
    anchors) anchors ;;
    ready)
        for endpoint in "$ord_host:7050" "$(endpoint 1):7051" "$(endpoint 2):9051"; do
            (echo >/dev/tcp/${endpoint%:*}/${endpoint#*:}) 2>/dev/null
        done ;;
    batch) batch "$2" "$3" ;;
    deploy) deploy ;;
    model)
        [[ $2 == 1 || $2 == 2 ]] && [[ $3 =~ ^org(0|[1-9][0-9]?)$ ]] || exit 2
        org "$2"
        peer chaincode query -C mychannel -n fedchain -c "$(jq -cn --arg key "$3" '{Args:["GetLocalModelMetaInfo",$key]}')"
        ;;
    prepare) prepare ;;
    status) status ;;
    *) echo "Unknown action $1" >&2; exit 2 ;;
esac
