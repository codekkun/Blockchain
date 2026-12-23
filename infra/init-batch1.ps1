$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$true
Set-Location "$PSScriptRoot/.."
if ((Test-Path runtime/active-volumes.json) -or (Test-Path runtime/active-channel) -or (docker volume ls -q --filter name=fcfresh_f7b001)){throw 'batch resources exist'}
$src='runtime/fabric-samples/blockchain-network/channel-artifacts'
if((Get-FileHash "$src/fedchain.tar.gz").Hash -ne (Get-Content artifacts/setup/step3.json -Raw|ConvertFrom-Json).package_sha256){throw 'chaincode hash'}
pwsh -NoProfile -File infra/network.ps1 stop
New-Item -ItemType Directory runtime/active-channel | Out-Null
Copy-Item "$src/fedchain.tar.gz","$src/mychannel.tx" runtime/active-channel
Copy-Item configs/01_figure7/batch_001-volumes.json runtime/active-volumes.json
pwsh -NoProfile -File infra/network.ps1 nodes
foreach($n in 'orderer.example.com','peer0.org1.example.com','peer0.org2.example.com'){
 $v=((docker inspect "fcfresh-$n" --format '{{json .Mounts}}'|ConvertFrom-Json) | Where-Object Destination -like "/var/hyperledger/production*").Name
 if($v -ne "fcfresh_f7b001_$n"){throw "mount $n $v"}
 Write-Output $v
}
Start-Sleep 9
pwsh -NoProfile -File infra/network.ps1 deploy
