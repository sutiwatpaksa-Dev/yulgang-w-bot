# Creates config\bot.quest2.local.yaml from config\bot.example.yaml (mode: quest) if missing.
param([string]$Root)
$dst = Join-Path $Root 'config\bot.quest2.local.yaml'
if (Test-Path $dst) { Write-Host "config exists: $dst"; exit 0 }
$src = Join-Path $Root 'config\bot.example.yaml'
if (-not (Test-Path $src)) { Write-Host "ERROR: missing $src"; exit 1 }
$utf8 = New-Object System.Text.UTF8Encoding($false)
$text = [System.IO.File]::ReadAllText($src, $utf8)
$text = [regex]::Replace($text, '(?m)^ldplayer_path:[^\r\n#]*', "ldplayer_path: '/mnt/d/LDPlayer/LDPlayer9'   ")
$text = [regex]::Replace($text, '(?m)^mode:[^\r\n#]*', 'mode: quest   ')
[System.IO.File]::WriteAllText($dst, $text, $utf8)
Write-Host "created: $dst (mode: quest, ldplayer_path for WSL)"
exit 0
