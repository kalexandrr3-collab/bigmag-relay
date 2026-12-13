# BigMag eBay relay

uBuyFirst → (check: eBay Browse API + rules + AI) → Telegram channel «eBay Clean Alerts».

- `relay.py`, `prices.json` — deployed to `/opt/ebay-relay` on moneymaking-prod.
- Push to `main` → the server (`bigmag-deploy.timer`, every 5 min) pulls, compiles, runs `test_relay.py` and `test_iphone.py`, backs up the live version to `/root/relay-backup/*.auto-*`, installs, restarts `ebay-relay` and rolls back if it does not start.
- Branch `status` (every 15 min from the server): `status.txt`, `journal-48h.txt`, `stats.jsonl`.
- Secrets are only in `/etc/ebay-relay/relay.env` on the server, never in this repository.
- Deploy pipeline tested 2026-12-13.
