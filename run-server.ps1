# Copyright (c) 2026 the Tumaloop authors. Licensed under the Business Source License 1.1: see LICENSE.
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (-not (Test-Path -LiteralPath "$PSScriptRoot\env")) { throw 'Run init_config.py first.' }
Get-Content -LiteralPath "$PSScriptRoot\env" | ForEach-Object {
    if ($_ -match '^(PHONE_[A-Z_]+)=(.*)$') { Set-Item -LiteralPath "Env:$($matches[1])" -Value $matches[2] }
}
& "$PSScriptRoot\.venv\Scripts\python.exe" "$PSScriptRoot\server.py"
