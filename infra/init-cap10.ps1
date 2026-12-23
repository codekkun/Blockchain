$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$true
Set-Location "$PSScriptRoot/.."
if ((Test-Path runtime/batch_003-channel) -or (Test-Path runtime/batch_003-volumes.json) -or (docker volume ls -q --filter name=fcfresh_sat10)){throw 'batch resources exist'}
if((Get-FileHash runtime/active-volumes.json).Hash -ne (Get-FileHash configs/01_figure7/batch_003-volumes.json).Hash){throw 'unexpected prior mounts'}
if((Resolve-Path runtime/active-channel).Path -ne "$PWD\runtime\active-channel" -or (Get-Item runtime/active-channel).LinkType){throw 'unexpected path'}
$src='runtime/fabric-samples/blockchain-network/channel-artifacts'
if((Get-FileHash "$src/fedchain.tar.gz").Hash -ne (Get-Content artifacts/setup/step3.json -Raw|ConvertFrom-Json).package_sha256){throw 'chaincode hash'}
pwsh -NoProfile -File infra/network.ps1 stop
Rename-Item -LiteralPath runtime/active-channel -NewName batch_003-channel
Rename-Item -LiteralPath runtime/active-volumes.json -NewName batch_003-volumes.json
New-Item -ItemType Directory runtime/active-channel | Out-Null
Copy-Item "$src/fedchain.tar.gz","$src/mychannel.tx" runtime/active-channel
Copy-Item configs\02_saturation\cap10-volumes.json runtime/active-volumes.json
pwsh -NoProfile -File infra/network.ps1 nodes
foreach($n in 'orderer.example.com','peer0.org1.example.com','peer0.org2.example.com'){
 $v=((docker inspect "fcfresh-$n" --format '{{json .Mounts}}'|ConvertFrom-Json) | Where-Object Destination -like "/var/hyperledger/production*").Name
 if($v -ne "fcfresh_sat10_$n"){throw "mount $n $v"}
 Write-Output $v
}
Start-Sleep 9
pwsh -NoProfile -File infra/network.ps1 deploy

docker run --rm --network fcfresh_test -v "$($PWD.Path)/runtime/fabric-samples/blockchain-network:/net:ro" -v "$($PWD.Path)/infra:/infra:ro" -w /net hyperledger/fabric-tools:2.2.15 bash /infra/check-initial.sh | Tee-Object results/02_saturation/02_coarse/batch_001/logs/initial.txt
