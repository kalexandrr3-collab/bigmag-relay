#!/bin/bash
# Pull main and deploy relay.py / prices.json to /opt/ebay-relay if a new commit appeared.
# Runs as root from bigmag-deploy.timer every 5 minutes. Rolls back if the new version fails.
set -u
REPO=/opt/bigmag-relay-repo
STATE=/var/lib/bigmag-deploy
LIVE=/opt/ebay-relay
BK=/root/relay-backup
mkdir -p "$STATE" "$BK"
export GIT_SSH_COMMAND="ssh -i /root/.ssh/bigmag_relay -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes"
cd "$REPO" || exit 1
git fetch -q origin main 2>>"$STATE/deploy.log" || exit 0
NEW=$(git rev-parse origin/main)
CUR=$(cat "$STATE/deployed" 2>/dev/null || true)
[ "$NEW" = "$CUR" ] && exit 0
log() { echo "$(date -u +%FT%TZ) $*" >> "$STATE/deploy.log"; }
git reset -q --hard origin/main
log "new commit $NEW"
if ! python3 -m py_compile relay.py; then log "FAIL compile $NEW"; echo "$NEW" > "$STATE/deployed"; exit 0; fi
for t in test_relay.py test_iphone.py test_seller.py test_sc.py; do
  if ! (timeout 120 python3 "$t" 2>&1 | tail -1 | grep -q 'FAILS 0'); then log "FAIL $t $NEW"; echo "$NEW" > "$STATE/deployed"; exit 0; fi
done
TS=$(date -u +%Y%m%dT%H%M%S)
cp "$LIVE/relay.py" "$BK/relay.auto-$TS.py"; cp "$LIVE/prices.json" "$BK/prices.auto-$TS.json"
install -m 644 relay.py "$LIVE/relay.py"; install -m 644 prices.json "$LIVE/prices.json"
SINCE=$(date -u '+%Y-%m-%d %H:%M:%S')
systemctl restart ebay-relay; sleep 10
if systemctl is-active -q ebay-relay && journalctl -u ebay-relay --since "$SINCE UTC" --no-pager -o cat | grep -q 'started v2'; then
  log "OK deployed $NEW ($(sha256sum "$LIVE/relay.py" | cut -c1-16))"
else
  log "FAIL start $NEW - rolled back"
  install -m 644 "$BK/relay.auto-$TS.py" "$LIVE/relay.py"; install -m 644 "$BK/prices.auto-$TS.json" "$LIVE/prices.json"
  systemctl restart ebay-relay
fi
echo "$NEW" > "$STATE/deployed"
