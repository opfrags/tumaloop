# Hybrid: run the server on your PC or your cloud server

Your assistant keeps one MCP link (on your cloud server). Behind it, the phone server runs either:

- **on your PC** — fastest when the PC and phone share a network (about 30 ms per phone command instead of several hundred), but the PC must be on;
- **on the cloud server** — always on.

If the PC goes offline in PC mode, the cloud server takes over within about a minute.

## How it works

- `deploy/hybrid/use-server.sh pc|aws|status|watch` runs on the cloud server. It points the Caddy route for your token path at either the local server (`127.0.0.1:8766`) or a reverse SSH tunnel to the PC (`127.0.0.1:18765`), validates and reloads Caddy, and stops the cloud server while the PC is active so two servers never fight over one phone session.
- Run `use-server.sh watch` as a systemd service for automatic fallback.
- `deploy/hybrid/phone-server.ps1 pc|aws|status` runs on the Windows PC. It starts the local server and `tunnel.ps1`, copies saved routines from the active side, then switches the route.
- `tunnel.ps1` frees a stale forward on the server before reconnecting (after a network drop the old one can hold the port). Set `ClientAliveInterval 15` in the server's sshd config so dead sessions close quickly.

## Setup notes

Set `TUMALOOP_SERVER` (for example `user@your-server`), `TUMALOOP_SSH_KEY` and `TUMALOOP_WDA_URL` (your phone's private address, port 8100) on the PC. Put a copy of the server files and your `token.txt` in a `pc-server` folder next to the scripts. The server user needs passwordless sudo for `caddy validate`, `systemctl reload caddy`, `systemctl stop/start` of the phone service and `fuser`. Adapt the service name and paths to your install.
