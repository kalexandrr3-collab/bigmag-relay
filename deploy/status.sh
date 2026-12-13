#!/bin/bash
# Publish service status, recent journal and stats to the 'status' branch (no secrets: the journal never contains keys).
set -u
DIR=/opt/bigmag-relay-status
export GIT_SSH_COMMAND="ssh -i /root/.ssh/bigmag_relay -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes"
cd "$DIR" || exit 1
git fetch -q origin status 2>/dev/null && git reset -q --hard origin/status
{
  echo "updated: $(date -u +%FT%TZ)"
  echo "ebay-relay: $(systemctl is-active ebay-relay)"
  echo "moneymaking: $(systemctl is-active moneymaking) / $(systemctl is-enabled moneymaking 2>/dev/null)"
  echo "relay.py sha256: $(sha256sum /opt/ebay-relay/relay.py | cut -c1-16)"
  echo "prices.json sha256: $(sha256sum /opt/ebay-relay/prices.json | cut -c1-16)"
  echo "deployed commit: $(cat /var/lib/bigmag-deploy/deployed 2>/dev/null)"
  echo; echo "deploy log (last 20):"; tail -20 /var/lib/bigmag-deploy/deploy.log 2>/dev/null
} > status.txt
journalctl -u ebay-relay --since -48h --no-pager -o short-iso > journal-48h.txt
cp /var/lib/ebay-relay/stats.jsonl stats.jsonl 2>/dev/null || true
git add -A
git -c user.name=bigmag-server -c user.email=server@bigmag.invalid commit -q -m "status $(date -u +%FT%TZ)" || exit 0
git push -q origin HEAD:status
