# Copyright (c) 2026 the Tumaloop authors. Licensed under the Business Source License 1.1: see LICENSE.
# Keeps a reverse SSH tunnel open: server 127.0.0.1:18765 -> this PC 127.0.0.1:8765. Reconnects forever.
# After a network drop the server can keep the old (dead) forward holding port 18765, so each attempt first frees it.
$key = $env:TUMALOOP_SSH_KEY   # path to the SSH key for your server
$ssh = "$env:WINDIR\System32\OpenSSH\ssh.exe"
$log = "$PSScriptRoot\logs\tunnel.log"
while ($true) {
    & $ssh -i $key -o BatchMode=yes -o ConnectTimeout=10 $env:TUMALOOP_SERVER "sudo fuser -k -n tcp 18765 >/dev/null 2>&1; true" 2>$null
    & $ssh -N -i $key -o BatchMode=yes -o ExitOnForwardFailure=yes -o ConnectTimeout=10 `
        -o ServerAliveInterval=10 -o ServerAliveCountMax=3 `
        -R 127.0.0.1:18765:127.0.0.1:8765 $env:TUMALOOP_SERVER
    "$(Get-Date -Format s) tunnel dropped, reconnecting" | Out-File -Append -Encoding utf8 $log
    Start-Sleep 3
}
