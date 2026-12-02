# Prints logs\status.json (summary) and the last 10 lines of logs\alerts.log.
param([string]$Root)
$utf8 = [System.Text.Encoding]::UTF8
$sf = Join-Path $Root 'logs\status.json'
$af = Join-Path $Root 'logs\alerts.log'
Write-Host '--- logs\status.json ---'
if (Test-Path $sf) {
  Write-Host ("file modified: " + (Get-Item $sf).LastWriteTime)
  $raw = [System.IO.File]::ReadAllText($sf, $utf8)
  try {
    $j = $raw | ConvertFrom-Json
    foreach ($p in $j.PSObject.Properties) { Write-Host ("  {0} = {1}" -f $p.Name, ($p.Value | ConvertTo-Json -Compress -Depth 4)) }
  } catch { Write-Host $raw }
} else { Write-Host '  (no status.json yet)' }
Write-Host ''
Write-Host '--- logs\alerts.log (last 10 lines) ---'
if (Test-Path $af) {
  [System.IO.File]::ReadAllLines($af, $utf8) | Select-Object -Last 10 | ForEach-Object { Write-Host ("  " + $_) }
} else { Write-Host '  (no alerts.log yet)' }
exit 0
