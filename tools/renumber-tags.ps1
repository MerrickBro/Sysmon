# --== PUSH THE NEW RELEASE TAGS ==--
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$map = Get-Content tools/renumber.json -Raw | ConvertFrom-Json
git fetch -q origin
foreach ($m in $map) { git tag -f $m.new $m.sha | Out-Null }
$refs = $map | ForEach-Object { "refs/tags/$($_.new)" }
git push origin $refs
if ($LASTEXITCODE -ne 0) { Write-Host "PUSH FAILED"; exit 1 }
Write-Host "$($map.Count) tags pushed. Now run the Renumber old releases workflow with yes."
