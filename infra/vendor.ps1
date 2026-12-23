$ErrorActionPreference='Stop'
Set-Location "$PSScriptRoot/.."
$env:GOPATH="$PWD\runtime\gopath"
$env:GOCACHE="$PWD\runtime\gocache"
$env:GOTOOLCHAIN='local'
Set-Location runtime/fabric-samples/chaincode/fedchain/go
if(Test-Path similarity_calculation.go){
 Rename-Item -LiteralPath similarity_calculation.go -NewName similarity_calculation.go.disabled
}
if((Test-Path vendor/modules.txt) -and (Select-String -Quiet -Path vendor/modules.txt -Pattern '^## explicit; go 1.19') -and (Select-String -Quiet -Path go.mod -Pattern '^go 1.19$')){exit 0}
go mod edit '-go=1.19'
if($LASTEXITCODE){exit 1}
go mod edit '-require=github.com/hyperledger/fabric-contract-api-go@v1.2.1'
if($LASTEXITCODE){exit 1}
go mod tidy '-go=1.19'
if($LASTEXITCODE){exit 1}
go mod vendor
exit $LASTEXITCODE
