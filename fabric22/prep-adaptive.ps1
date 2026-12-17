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
