$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$true
Set-Location "$PSScriptRoot/.."
$src='..\期末\fedchain repository\FedChain'
$id='eb62d9f6d51e09b8818fc4520b5d0f9d88b7a126'
if(!(Test-Path upstream/FedChain)){
 if(!(Test-Path $src)){
  git -c core.autocrlf=false clone --no-checkout https://github.com/nju-websoft/FedChain.git runtime/author-origin
  $src='runtime/author-origin'
 }else{
  if((git -C $src rev-parse HEAD) -ne $id){throw 'unexpected HEAD'}
  git --no-optional-locks -C $src diff --exit-code --stat HEAD -- on-chain
 }
 git -C $src archive --format=zip -o "$PWD\artifacts\setup\author.zip" $id README.md LICENSE on-chain
 python -B -m zipfile -e artifacts/setup/author.zip upstream/FedChain
}
if(!(Test-Path upstream/fabric-samples)){
 git -c core.autocrlf=false clone --depth 1 --branch release-2.2 https://github.com/hyperledger/fabric-samples.git upstream/fabric-samples
}
python -B infra/prepare.py
python -B infra/lf.py
