$ErrorActionPreference='Stop'
$base=$PSScriptRoot
foreach($file in @('schedule.csv','verify.py')){
 if(!(Test-Path -LiteralPath (Join-Path $base $file) -PathType Leaf)){
   throw "Legacy run requires $file. Use python experiments/run.py p0 <label> from the repository root."
 }
}
function Read-LabHeight([int]$size,[string]$label){
 Set-Location $base
 ./lab.ps1 size $size *> "$base/$label.config"
 $lines=Get-Content "$base/$label.config"
 $blocks=@($lines | Where-Object {$_ -match 'Blockchain info:'}| ForEach-Object {($_ -split 'Blockchain info: ')[1]|ConvertFrom-Json})
 if($blocks.Count -ne 2 -or $blocks[0].currentBlockHash -ne $blocks[1].currentBlockHash){throw "Inconsistent peer states $label"}
 return $blocks[0].height
}
try {
 foreach($trial in (Import-Csv "$base/schedule.csv")){
   $rate=[int]$trial.rate
   $size=[int]$trial.size
   $label=$trial.label
   Set-Location $base
   if(Test-Path "$label.csv"){continue}
   if(Test-Path "$label.log"){throw "Check interrupted trial $label"}
   $remaining=Get-PSDrive -Name (Get-Item -LiteralPath $base).PSDrive.Name
   if($remaining.Free -lt 10GB){throw 'Low disk space'}
   $height=Read-LabHeight $size $label
   Set-Location $base
   "$label $height $(Get-Date -Format o)" |Add-Content repeat.log
   ./bench.ps1 $label $rate | Out-Null
   Set-Location $base
   if(!(Test-Path "$label.html")){throw "Caliper error $label"}
   node audit.js $height $label >> repeat.log
   if($LASTEXITCODE){throw "Audit error $label"}
   python verify.py $label *> "$label.verify"
   if($LASTEXITCODE){"Review $label"|Add-Content repeat.log}
 }
} finally {
 Read-LabHeight 10 repeat-restored
 Set-Location $base
}
