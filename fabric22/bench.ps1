param([string]$label='baseline',[int]$rate=0)
Set-Location "$PSScriptRoot/fabric-samples/caliper-workspace"
$env:NODE_PATH=(Resolve-Path ../../../.deps/caliper/node_modules).Path
$env:NODE_OPTIONS='--dns-result-order=ipv4first'
$org='../blockchain-network/organizations/peerOrganizations/org1.example.com'
$msp="$org/users/Admin@org1.example.com/msp"
$key=(Get-ChildItem "$msp/keystore" -File | Select-Object -First 1).Name
@"
name: local-fabric22
version: '2.0.0'
caliper:
  blockchain: fabric
channels:
  - channelName: mychannel
    contracts:
      - id: fedchain
organizations:
  - mspid: Org1MSP
    identities:
      certificates:
        - name: Admin@org1.example.com
          clientPrivateKey:
            path: $msp/keystore/$key
          clientSignedCert:
            path: $msp/signcerts/cert.pem
    connectionProfile:
      path: $org/connection-org1.json
      discover: true
"@ | Set-Content local.yaml
$bench=((Get-Content benchmarks/myAssetBenchmark.yaml -Raw) -split 'monitors:')[0].Replace('contractId: federated','contractId: fedchain')
if($rate -gt 0){$bench=$bench.Replace('fixed-load','fixed-rate').Replace('transactionLoad: 20',"tps: $rate")}
$bench | Set-Content local-bench.yaml
$bench | Set-Content "../../$label.yaml"
node "$env:NODE_PATH/@hyperledger/caliper-cli/caliper.js" launch manager --caliper-workspace . --caliper-networkconfig local.yaml --caliper-benchconfig local-bench.yaml --caliper-flow-only-test --caliper-fabric-gateway-enabled --caliper-report-path "../../$label.html" *> "../../$label.log"
Get-Content "../../$label.log" -Tail 6
