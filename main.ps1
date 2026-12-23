$entry=$args[0]
if ($args.Count -eq 1 -and $entry -in 'source','vendor','build','ca','nodes','package','deploy','verify','status','stop','clean'){
    Set-Location $PSScriptRoot
    switch($entry){
        'source' {pwsh -NoProfile -File infra/source.ps1}
        'vendor' {pwsh -NoProfile -File infra/vendor.ps1}
        'build' {python -B infra/build.py}
        default {pwsh -NoProfile -File infra/network.ps1 $entry}
    }
    exit $LASTEXITCODE
}
if ($args.Count -ne 1 -or $args[0] -ne 'check') { Write-Host '用法: pwsh -File main.ps1 check|source|vendor|ca|nodes|package|build|deploy|verify|status|stop|clean'; exit 2 }
$ErrorActionPreference = 'Stop'
$PSVersionTable.PSVersion
Get-PSDrive C,E
Get-CimInstance Win32_Processor | Format-Table Name,NumberOfCores,NumberOfLogicalProcessors
Get-CimInstance Win32_OperatingSystem | Format-Table Caption,FreePhysicalMemory,TotalVisibleMemorySize
Get-NetTCPConnection -State Listen | Sort-Object LocalPort | Format-Table LocalAddress,LocalPort,OwningProcess
git --version
node -v
npm --version --logs-max=0
python -V
go version
docker -v
docker compose version
docker info --format '{{.ServerVersion}} {{.NCPU}} {{.MemTotal}}'
if ($LASTEXITCODE) { exit 1 }
docker ps -a
exit $LASTEXITCODE
