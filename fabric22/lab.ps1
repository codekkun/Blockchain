param([string]$step='check',[ValidateSet(10,20,30,40,50)][int]$size=10)
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
$root=$PWD.Path
Set-Location fabric-samples/blockchain-network
$env:COMPOSE_PROJECT_NAME='fcrepro22'
$env:IMAGE_TAG='2.2.15'
function Invoke-LabDocker {
 docker @args
 if ($LASTEXITCODE) {throw "Docker exit $LASTEXITCODE"}
}
function Invoke-LabShell([string]$command) {
 Invoke-LabDocker run --rm --network container:fcrepro22-bridge -v "${root}/fabric-samples:/lab" -w /lab/blockchain-network -e FABRIC_CFG_PATH=/lab/config hyperledger/fabric-tools:2.2.15 bash -ec $command
}
switch($step){
'size' {Invoke-LabShell "bash size.sh $size"}
'ca' {
 foreach($file in (Get-ChildItem -Recurse -File -Include *.sh,*.yaml)){
   $s=[IO.File]::ReadAllText($file.FullName).Replace("`r`n","`n")
   if($file.Name -like 'docker-compose*'){
   $s=$s -replace '(?m)^( +- "?)(\d+:\d+)("?)(?= *$)','$1127.0.0.1:$2$3'.Replace('$1127','${1}127')}
   [IO.File]::WriteAllText($file.FullName,$s)
 }
 $env:IMAGE_TAG='1.5.7'
 Invoke-LabDocker compose -f docker/docker-compose-ca.yaml up -d
 Invoke-LabDocker run -d --name fcrepro22-bridge --network fcrepro22_test -v "${root}/bridge.py:/bridge.py:ro" mirror.gcr.io/library/python:3.12-slim python /bridge.py
}
'genesis' {
 Invoke-LabDocker run --rm --network container:fcrepro22-bridge -v "${root}/fabric-samples:/lab" -w /lab/blockchain-network --entrypoint /bin/bash hyperledger/fabric-ca:1.5.7 -ec 'fabric-ca-client version; source scripts/utils.sh; source organizations/fabric-ca/registerEnroll.sh; createOrg1; createOrg2; createOrderer'
 Invoke-LabShell 'peer version; bash organizations/ccp-generate.sh; mkdir -p system-genesis-block; FABRIC_CFG_PATH=$PWD/configtx configtxgen -profile TwoOrgsOrdererGenesis -channelID system-channel -outputBlock ./system-genesis-block/genesis.block'
}
'up' {Invoke-LabDocker compose -f docker/docker-compose-test-net.yaml up -d}
'channel' {
 Invoke-LabShell 'sed "/^setAnchorPeer [12]/d" scripts/createChannel.sh | bash -s mychannel 2 5 false'
 foreach($org in 1,2){ Invoke-LabDocker exec cli bash ./scripts/setAnchorPeer.sh $org mychannel }
}
'check' {Invoke-LabShell 'source scripts/envVar.sh; for org in 1 2; do setGlobals $org; peer channel getinfo -c mychannel; done'}
'init' {Invoke-LabShell 'bash smoke.sh init'}
'update' {Invoke-LabShell 'bash smoke.sh update'}
'deploy' {
 Invoke-LabShell 'sed "s/GO111MODULE=on go mod vendor/test -d vendor/;s/^packageChaincode$/test -s fedchain.tar.gz/" scripts/deployCC.sh | bash -s mychannel fedchain ../chaincode/fedchain/go go'
}
'down' {
 Invoke-LabDocker rm -f fcrepro22-bridge
 Invoke-LabDocker compose -f docker/docker-compose-test-net.yaml -f docker/docker-compose-ca.yaml down -v
}
}


