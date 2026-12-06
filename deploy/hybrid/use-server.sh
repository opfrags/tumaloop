#!/bin/bash
# Copyright (c) 2026 the Tumaloop authors. Licensed under the Business Source License 1.1: see LICENSE.
# Chooses which machine runs the phone server behind the same public ChatGPT link.
#   use-server.sh pc      -> route to the PC (via reverse SSH tunnel on 127.0.0.1:18765), stop the AWS server
#   use-server.sh aws     -> route to the AWS server (127.0.0.1:8766)
#   use-server.sh status  -> print current mode and health
#   use-server.sh watch   -> (systemd) every 20 s: if mode is pc and the PC is unreachable 3 times, fall back to aws
set -u
DIR=${PHONE_MCP_DIR:-$HOME/phone-mcp}
CADDY=/etc/caddy/Caddyfile
MODE_FILE=$DIR/mode
TOKEN=$(tr -dc 'A-Za-z0-9_-' < $DIR/token.txt)
PC=127.0.0.1:18765
AWS=127.0.0.1:8766

pc_ok() { curl -s -m 5 -o /dev/null -w "%{http_code}" "http://$PC/$TOKEN/stream-status" | grep -q 200; }
aws_ok() { curl -s -m 5 -o /dev/null -w "%{http_code}" "http://$AWS/$TOKEN/stream-status" | grep -q 200; }
mode() { cat $MODE_FILE 2>/dev/null || echo aws; }

route() {  # $1 = upstream; edits only the phone block's reverse_proxy line
  sudo cp $CADDY $CADDY.bak-switch
  sudo sed -i -E "/handle \/$TOKEN\/\*/,/}/ s#reverse_proxy 127\.0\.0\.1:(8766|18765)#reverse_proxy $1#" $CADDY
  if ! sudo caddy validate --config $CADDY --adapter caddyfile >/dev/null 2>&1; then
    sudo cp $CADDY.bak-switch $CADDY; echo "caddy config invalid, reverted"; exit 1
  fi
  sudo systemctl reload caddy
}

case "${1:-status}" in
  pc)
    pc_ok || { echo "PC server not reachable through the tunnel; staying on $(mode)"; exit 1; }
    route $PC
    echo pc > $MODE_FILE
    sudo systemctl stop phone-mcp   # one controller at a time: two servers would fight over the phone session
    echo "now using: PC";;
  aws)
    sudo systemctl start phone-mcp
    for i in $(seq 1 20); do aws_ok && break; sleep 1; done
    route $AWS
    echo aws > $MODE_FILE
    echo "now using: AWS";;
  status)
    echo "mode: $(mode)"
    pc_ok && echo "pc server: up" || echo "pc server: down"
    aws_ok && echo "aws server: up" || echo "aws server: down (stopped while PC mode is on)";;
  watch)
    fails=0
    while true; do
      if [ "$(mode)" = pc ]; then
        if pc_ok; then fails=0; else fails=$((fails + 1)); fi
        if [ $fails -ge 3 ]; then echo "$(date -Is) PC unreachable, falling back to AWS"; $0 aws; fails=0; fi
      fi
      sleep 20
    done;;
  *) echo "usage: $0 pc|aws|status"; exit 2;;
esac
