param([Parameter(Mandatory)][ValidatePattern('^search_[0-9]{3,}_cpu_(050|025|015)(_batch_[0-9]{3,})?$')][string]$Tag)
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$true
Set-Location "$PSScriptRoot/.."
$archive="$Tag-prior"
$log="runtime/$Tag-initial.txt"
if ((Test-Path "runtime/$archive-channel") -or (Test-Path "runtime/$archive-volumes.json") -or (Test-Path $log) -or (docker volume ls -q --filter name=fcfresh_$Tag)){throw 'batch resources exist'}
$mounts=Get-Content runtime/active-volumes.json -Raw|ConvertFrom-Json
foreach($entry in $mounts.volumes.PSObject.Properties){
 $n=$entry.Name
 $v=((docker inspect "fcfresh-$n" --format '{{json .Mounts}}'|ConvertFrom-Json) | Where-Object Destination -like "/var/hyperledger/production*").Name
 if($v -ne $entry.Value.name -or $v -notlike "fcfresh_*_$n"){throw "prior mount $n"}
 $entry.Value.name="fcfresh_${Tag}_$n"
}
if((Resolve-Path runtime/active-channel).Path -ne "$PWD\runtime\active-channel" -or (Get-Item runtime/active-channel).LinkType){throw 'unexpected path'}
$src='runtime/fabric-samples/blockchain-network/channel-artifacts'
if((Get-FileHash "$src/fedchain.tar.gz").Hash -ne (Get-Content artifacts/setup/step3.json -Raw|ConvertFrom-Json).package_sha256){throw 'chaincode hash'}
pwsh -NoProfile -File infra/network.ps1 stop
Rename-Item -LiteralPath runtime/active-channel -NewName "$archive-channel"
Rename-Item -LiteralPath runtime/active-volumes.json -NewName "$archive-volumes.json"
New-Item -ItemType Directory runtime/active-channel | Out-Null
Copy-Item "$src/fedchain.tar.gz","$src/mychannel.tx" runtime/active-channel
$mounts|ConvertTo-Json -Depth 6|Set-Content runtime/active-volumes.json -Encoding utf8NoBOM
pwsh -NoProfile -File infra/network.ps1 nodes
foreach($n in 'orderer.example.com','peer0.org1.example.com','peer0.org2.example.com'){
 $v=((docker inspect "fcfresh-$n" --format '{{json .Mounts}}'|ConvertFrom-Json) | Where-Object Destination -like "/var/hyperledger/production*").Name
 if($v -ne "fcfresh_${Tag}_$n"){throw "mount $n $v"}
 Write-Output $v
}
Start-Sleep 9
pwsh -NoProfile -File infra/network.ps1 deploy

docker run --rm --network fcfresh_test -v "$($PWD.Path)/runtime/fabric-samples/blockchain-network:/net:ro" -v "$($PWD.Path)/infra:/infra:ro" -w /net hyperledger/fabric-tools:2.2.15 bash /infra/check-initial.sh | Tee-Object $log
