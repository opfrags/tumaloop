# Copyright (c) 2026 the Tumaloop authors. Licensed under the Business Source License 1.1: see LICENSE.
# Choose where the phone server runs. ChatGPT's link stays the same either way.
#   .\phone-server.ps1 pc      fast (~30 ms to the phone); needs this PC on. Falls back to AWS automatically if the PC goes away.
#   .\phone-server.ps1 aws     always on (~500 ms to the phone)
#   .\phone-server.ps1 status
param([ValidateSet("pc", "aws", "status")][string]$Mode = "status")
$dir = $PSScriptRoot
$srv = Join-Path $dir "pc-server"
$py = Join-Path $dir ".venv\Scripts\python.exe"
$key = $env:TUMALOOP_SSH_KEY   # path to the SSH key for your server
$aws = $env:TUMALOOP_SERVER   # e.g. user@your-server
$sshExe = "$env:WINDIR\System32\OpenSSH\ssh.exe"
$scpExe = "$env:WINDIR\System32\OpenSSH\scp.exe"
$opts = @("-i", $key, "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=2")
function Invoke-Aws($cmd) { & $sshExe @opts $aws $cmd }
function Copy-Aws($from, $to) { & $scpExe -q @opts $from $to 2>$null }
function Stop-ByPidFile($name) {
    $f = Join-Path $dir "$name.pid"
    if (Test-Path $f) {
        $p = Get-Content $f
        if ($p) {
            # children first (the tunnel loop's ssh.exe), then the process itself
            Get-CimInstance Win32_Process -Filter "ParentProcessId=$p" | ForEach-Object { try { Stop-Process -Id $_.ProcessId -Force -ErrorAction Stop } catch {} }
            try { Stop-Process -Id $p -Force -ErrorAction Stop } catch {}
        }
        Remove-Item $f -ErrorAction SilentlyContinue
    }
}
function Test-Local {
    $t = (Get-Content "$srv\token.txt" -Raw) -replace '[^A-Za-z0-9_-]', ''
    try { (Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 "http://127.0.0.1:8765/$t/stream-status").StatusCode -eq 200 } catch { $false }
}

if ($Mode -eq "status") { Invoke-Aws "~/phone-mcp/use-server.sh status"; exit }

if ($Mode -eq "pc") {
    # 1. start the local server first, so a slow network can never leave nothing running
    if (-not (Test-Local)) {
        Stop-ByPidFile "pc-server"
        $env:PHONE_MCP_PORT = "8765"
        $env:PHONE_WDA_URL = $env:TUMALOOP_WDA_URL   # e.g. http://<phone tailscale ip>:8100
        $env:PHONE_VOICE_CONTROL_URL = "http://127.0.0.1:8767"
        $p = Start-Process -FilePath $py -ArgumentList "server.py" -WorkingDirectory $srv -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput "$dir\logs\pc-server.out.log" -RedirectStandardError "$dir\logs\pc-server.err.log"
        $p.Id | Out-File -Encoding ascii "$dir\pc-server.pid"
    }
    # 2. tunnel AWS -> PC
    if (-not (Get-Content "$dir\tunnel.pid" -ErrorAction SilentlyContinue | ForEach-Object { Get-Process -Id $_ -ErrorAction SilentlyContinue })) {
        $t = Start-Process powershell -ArgumentList "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", "`"$dir\tunnel.ps1`"" -WindowStyle Hidden -PassThru
        $t.Id | Out-File -Encoding ascii "$dir\tunnel.pid"
    }
    for ($i = 0; $i -lt 30 -and -not (Test-Local); $i++) { Start-Sleep 1 }
    if (-not (Test-Local)) { "PC server did not start; see logs\pc-server.err.log. Still on AWS."; exit 1 }
    # 3. the active server holds the newest routines: copy them only when moving away from AWS
    $current = (Invoke-Aws "cat ~/phone-mcp/mode 2>/dev/null") -join ""
    if ($current -eq "aws") { Copy-Aws "${aws}:phone-mcp/routines.json" "$srv\routines.json" }
    # 4. switch the public link (waits for the tunnel)
    for ($i = 0; $i -lt 10; $i++) {
        $out = Invoke-Aws "~/phone-mcp/use-server.sh pc"
        if ($LASTEXITCODE -eq 0) { $out; exit 0 }
        Start-Sleep 3
    }
    "$out"; exit 1
}

if ($Mode -eq "aws") {
    $current = (Invoke-Aws "cat ~/phone-mcp/mode 2>/dev/null") -join ""
    Invoke-Aws "~/phone-mcp/use-server.sh aws"
    if ($current -eq "pc" -and (Test-Path "$srv\routines.json")) { Copy-Aws "$srv\routines.json" "${aws}:phone-mcp/routines.json" }
    Stop-ByPidFile "pc-server"
    Stop-ByPidFile "tunnel"
}
