param([ValidateSet('ca','nodes','package','deploy','verify','stop','clean','status')][string]$Action='status')
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$true
Set-Location "$PSScriptRoot/.."
$env:COMPOSE_PROJECT_NAME='fcfresh'
$root=$PWD.Path
$sample="$root/runtime/fabric-samples"
$net="$sample/blockchain-network"
$org="$net/organizations"
$compose=@('compose','-p','fcfresh','-f',"$net/docker/docker-compose-ca.yaml",'-f',"$net/docker/docker-compose-test-net.yaml")
$extra=@()
if(Test-Path runtime/active-volumes.json){
 $compose+=@('-f',"$root/runtime/active-volumes.json")
 $extra=@('-v',"$($root)/runtime/active-channel:/samples/blockchain-network/channel-artifacts")
}
$cfg=docker @compose config --format json | ConvertFrom-Json
foreach($s in $cfg.services.PSObject.Properties.Value){
 if($s.container_name -notlike 'fcfresh-*' -or ($s.ports | Where-Object host_ip -ne '127.0.0.1')){throw 'isolation'}
 if($s.environment.CORE_VM_ENDPOINT -and $s.environment.CORE_VM_DOCKER_HOSTCONFIG_NETWORKMODE -ne 'fcfresh_test'){throw 'network'}
}
function Invoke-FreshTools([string]$step){
 docker run --rm --name fcfresh-tools --network fcfresh_test @extra -v "$($sample):/samples" -v "$($root)/infra:/infra:ro" -w /samples/blockchain-network hyperledger/fabric-tools:2.2.15 bash /infra/fabric.sh $step
}
if($Action -in 'stop','clean'){
 $cc=docker ps --format '{{.Names}}' --filter network=fcfresh_test | Where-Object {$_ -match '^dev-fcfresh-peer0\.org[12]\.example\.com-fcfresh_fedchain_1-'}
 foreach($name in $cc){docker stop $name}
}
switch($Action){
 'ca' {
  docker @compose up -d ca_org1 ca_org2 ca_orderer
  foreach($pair in 'org1:Org1','org2:Org2','orderer:Orderer'){
   $id,$func=$pair.Split(':')
   $dir=if($id -eq 'orderer'){'ordererOrg'}else{$id}
   $file="$org/fabric-ca/$dir/tls-cert.pem"
   for($i=0;$i -lt 45 -and !(Test-Path $file);$i++){Start-Sleep 1}
   if(!(Test-Path $file)){throw "$id not ready"}
   if(!(Test-Path "$net/.issued-$id")){
    docker run --rm --network "container:fcfresh-ca_$id" -v "$($net):/net" -w /net hyperledger/fabric-ca:1.5.7 bash -ec "infoln(){ :; }; source organizations/fabric-ca/registerEnroll.sh; create$func"
    New-Item -ItemType File "$net/.issued-$id" | Out-Null
   }
  }
  Invoke-FreshTools genesis
  python -B infra/refs.py
 }
 'nodes' {
  if(!(Test-Path "$net/system-genesis-block/genesis.block" -PathType Leaf)){throw 'genesis missing'}
  docker @compose up -d
 }
 'package' {Invoke-FreshTools package}
 'deploy' {Invoke-FreshTools deploy}
 'verify' {Invoke-FreshTools verify}
 'status' {docker @compose ps}
 'stop' {docker @compose stop}
 'clean' {docker @compose down}
}
