# CONTEXT — BigMag eBay relay

Owner: Alex (BigMag.ua, Ukraine). BigMag buys used Apple devices on eBay US for refurbishment and resale.
The goal: decide quickly whether to buy. Only pre-checked lots should reach Telegram.
Language with the owner: Ukrainian.

## How it works
1. **uBuyFirst** (app.ubuyfirst.com) runs ~178 saved searches (MacBook Apple Silicon + Intel, iPhone 13+).
   Its Telegram bot posts new Buy It Now lots to a service group.
2. **relay.py** (systemd `ebay-relay` on Linode `moneymaking-prod`) reads that group, checks each lot and
   posts the result to the channel «eBay Clean Alerts»:
   - ubf.link → eBay item ID → eBay Browse API `getItemByLegacyId` (full description, condition, seller,
     price, shipping, returns); multi-variation listings via `getItemsByItemGroup`.
   - rule checks + margin from `prices.json` → verdict ✅ КУПУВАТИ / ⚠️ ПЕРЕВІРИТИ / ❌ НІ / ⚪ НЕ ПЕРЕВІРЕНО.
   - AI check (Anthropic Messages API, model picked automatically, sonnet first): up to 16 photos at 800 px
     (first 12 + last 4 if more) + description.
3. Daily stats: every lot is appended to `/var/lib/ebay-relay/stats.jsonl`. At 09:00 Kyiv a summary for the
   previous day goes to the channel.
   Owner, 19.12: daily summary shows only the average margin of ✅ lots. Every Monday at 09:00 Kyiv a weekly
   summary (previous Monday–Sunday, same sections + «✅ по днях») goes to the channel too.
4. Deploy: push to `main` → `bigmag-deploy.timer` (5 min) on the server pulls, compiles, runs
   `test_relay.py` + `test_iphone.py`, backs up, installs to `/opt/ebay-relay`, restarts, and rolls back if
   the service does not start. The log is in `status` → `status.txt`.
   Branch `status` (every 15 min): `status.txt`, `journal-48h.txt`, `stats.jsonl`.

Secrets live ONLY in `/etc/ebay-relay/relay.env` on the server: BOT_TOKEN, EBAY_CLIENT_ID/SECRET,
ANTHROPIC_API_KEY. Never put secrets in the repo, logs or chat. The owner enters secrets himself.

## Business rules (owner decisions)
### Margin
- Cost = BIN × 1.15 (15% shipping/fees) + US shipping (+ battery / glass replacement for iPhone). USD rate = Minfin "продаж", cached 1 h.
- **Owner, 18.12: margin = RETAIL sale price ÷ rate − cost, for MacBook and iPhone. A lot passes only if the margin at the
  grade we determined is ≥ 25% of that retail price AND ≥ $150** (`MIN_MARGIN_PCT`, `MIN_MARGIN_USD`).
  iPhone 16 Pro Max and newer Pro / Pro Max (17 Pro, 18 Pro…): ≥ 20% AND ≥ $150 (`iphone_min_pct`).
  (17.12 history: 20%, 16 Pro+ 15%; before that dollar thresholds / MacBook buyback.)
  uBuyFirst priceMax per search = (retail5 ÷ rate − max(pct × retail5 ÷ rate, $150)) ÷ 1.15.
  MacBook retail = sheet columns «Ціна на продаж» (keys `retail|<key>` in `prices.json`); iPhone retail = tab
  «роздрібна ціна iPhone» (grade 4 / grade 5, eSIM column for 14+).
- Card: «Маржа: $ (%) - 4/5 / $ (%) - 5/5, поріг 25% і $150», the determined grade in bold.
- **MacBook battery and charger (owner, 18.12) are added to the cost:**
  - Battery OK only if cycles ≤ 500 AND health ≥ 83% (Intel) / ≥ 85% (Apple Silicon). Otherwise — more cycles,
    lower health, Service Recommended / swollen / won't hold charge, or both values unknown — the replacement is
    counted (`mac_battery_uah`). If only one value is known and it is OK → no replacement.
    Prices UAH: Air Intel 2018–20 2800, Air M1 3000, Air 13/15 M2/M3 3900; Pro 13 2016–17 3000, 2018–19 3200,
    2020 Intel 4000, Pro 13 M1 4000; Pro 15 2015 3400, 2016–19 3200; Pro 16 2019 4000; 14/16 M1 Pro/Max 4500,
    14/16 M2 Pro/Max 5000, 14 M3 4500. Missing → nearest: Pro 13 M2 = 4000, 14/16 M3 Pro/Max = 5000, Air M4 = 3900.
  - Charger: counted unless the listing says it is included («with charger», «charger included», «with box and
    accessories»…) or the AI sees it on the photos. Prices UAH (`mac_charger_uah`): Air Intel/M1 30W USB-C 1750;
    Air M2+ 30W MagSafe 3 2600; Pro 13 Intel/M1 61W 1800; Pro 13 M2 67W 1900; Pro 14 base 67W MagSafe 2750;
    Pro 14 Max 96W MagSafe 3050; Pro 15 Intel 87W 2050; Pro 16 Intel 96W 2200; Pro 16 Apple Silicon 140W 3750.
  - The AI also reads battery %, cycle count and charger-in-photos and can rescue a lot rejected only on margin.
- Grade 5 only on explicit words (excellent, mint, like new…) or condition IDs 2010/1500/2000, or if the AI
  sees a clean grade-5 device on the photos and the margin passes only in grade 5.
- RAM (22.12): eBay «RAM Size» is used only if it is a real RAM size (8/16/18/24/32/36/48/64/96/128) — sellers often put
  the SSD size there; otherwise RAM comes from the text / the search. The AI reads «Memory» on the About This Mac
  screenshot (`ram_gb`); if it differs, the lot is re-evaluated with that RAM and the card says so.
- If the configuration is not in `prices.json` but the same model with less RAM is, that price is used as a
  floor ("ціна за 8GB RAM — мінімум"). If the floor fails → ⚠️ "НЕМАЄ В ПРАЙСІ".
- Owner, 17.12: **no ❌ lot is posted at all** (margin, defects, locks, seller…); all are still counted in the daily stats.
- Seller return policy does NOT affect the decision.

### Hard rejects (❌)
for parts / not working; cracks, display defects (lines, spots, delamination, coating); dents / bent;
water damage; iCloud / MDM / activation / firmware lock; battery service / won't charge; won't boot;
functional faults (keyboard, trackpad, ports…).
- **Paint chips / missing paint / bare metal** on frame, corners, housing or camera area → ❌ (needs a housing
  replacement). Deep scratches / gouges / dents in the metal of the frame → ❌ as well.
  Light scratches and scuffs = grade 4, not a reject. "Probable" chips / glare / spots ≠ defect.
- Seller rating: 200+ feedback and ≥ 95%; 20–199 and ≥ 98%; < 20 and 100%.

### iPhone specifics
- **Owner, 28.12: iPhone is selected against the SC wholesale price list** (owner's Google Sheet «SC Price List», tab «SC»,
  read by the server via an Apps Script web app, env `SC_PRICES_URL` with a token; refreshed every 6 h, last copy in
  `sc_prices.json`). Without `SC_PRICES_URL` the old retail-price margin is used.
  - Bare prices (owner, 28.12): the lot price = BIN + US shipping, compared directly with the SC price; no fees,
    shipping to Ukraine or consolidation on either side.
  - Lot 5/5 vs SC «A / A-», lot 4/5 vs SC «AB». Saving % = (SC price − lot price) ÷ SC price.
  - Needed (owner, 28.12), by the SC price: < $350 → ≥ 15%; $350–499 → ≥ 10%; $500–699 → ≥ 8%; ≥ $700 → ≥ 5%.
    No AB → 4/5 lot vs A/A- with +2%; no A/A- → 5/5 lot vs AB with −2%. Model not in the list → ⚠️.
  - Battery / glass replacement are not counted in this mode. Unlocked, defects, locks, seller rules stay.
  - Card: «Дешевше за SC: $ (%) - 4/5 / $ (%) - 5/5, поріг N%», then two lines for the lot's grade (owner, 29.12):
    «400$ РРЦ BigMag» (our retail price from prices.json ÷ rate) and «370$ прайс SC» («(AB)» / «(A/A-)» if the
    other SC grade was used).
    Test prices in test_sc.py are synthetic (the repo is public).
- Unlocked only. If Unlocked is not confirmed anywhere (title, description, screenshot «No SIM restrictions») → ❌.
- Any non-genuine / unknown / replaced part → ❌ (replacement by Apple → AI checks Parts & Service History).
- Battery: replacement needed below 87% for 14–17 Pro / Pro Max, below 85% for the rest.
  Below the threshold → the replacement cost (UAH, `IPHONE_BATTERY_UAH`) is deducted from the margin.
  Unknown battery → assume a replacement is needed. Models without a replacement price
  (16e, 17, Air, 18) → ❌ if below the threshold or unknown.
- "Important Battery Message — significantly degraded" = worn genuine battery, not a defect.
- Grade 4 / 5 depends ONLY on the housing (frame, back, corners, lid), never on the screen.
- A scratched screen protector (AI `screen_protector: true` with any scratches) counts the same way.
- Many or deep scratches on the screen glass (AI `screen_scratches: heavy`) → the front-glass
  replacement cost («Скло перед», `IPHONE_GLASS_UAH`) is deducted from the margin; no price for the model
  (16e, 18) → ❌. MacBook has no glass price in the table — not applied.
- eSIM vs physical SIM: no difference.

### AI rules
- Runs on ✅/⚠️ lots, and also on ❌ lots that fail only on margin / unknown battery (it may find the
  battery % or see a grade-5 device).
- verdict `defect`, Unknown Part or locked → ❌. `unclear` → ✅ becomes ⚠️. AI unavailable → ✅ becomes ⚠️.
- Seller says "mint" / "like new" (not negated, and no fair / poor / chips / "see photos for housing") →
  the AI does not judge cosmetics on the photos (only screenshots and screen cracks).
- AI out of credit (HTTP 400 «credit balance») or invalid key (401) → one message to the channel; one more when the AI
  works again (17.12).
- AI resolves open questions: unlocked / spec_ok / parts_genuine / AS-IS / "read description".
- AI checks that the photos show the listed model (camera count, camera block, notch / Dynamic Island,
  buttons, colours, About screenshot). Another model is NOT a reject: better model → note only; worse or
  unclear model → ⚠️ ПЕРЕВІРИТИ with a note (only shown if the margin passes).

### Not in scope now
- iPad: not used (owner decision).
- MoneyMaking service (other project on the same server): **stopped and disabled** on 12.12. It used the
  whole eBay Browse quota (5000 calls/day) and posted nothing.
  An eBay Application Growth Check (ticket 261212-000009) is open.
- Forwarder-shipping restrictions are ignored.

### Seller feedback received AS SELLER (owner, 16.12)
- The general rating rule above stays. On top: feedback received **as seller** (Trading API GetFeedback,
  FeedbackReceivedAsSeller; account age from GetUser) when `EBAY_USER_TOKEN` is set; otherwise (default) the
  public feedback page ebay.com/fdbk/feedback_profile/<user>?filter=feedback_page:RECEIVED_AS_SELLER
  (first page = 25 rows is enough (owner 17.12), neutral ignored like eBay %, + «Member since»). Cached 7 days per seller.
- **Owner, 18.12 (enforced, `SELLER_MODE=on` by default): show a lot only if the seller has ≥ 5 feedbacks AS SELLER
  and the % positive among seller feedbacks (latest up to 200, neutral ignored) meets the tier:
  5–19 → 100%, 20–199 → ≥ 98%, 200+ → ≥ 95%; otherwise the lot is hidden.** Account age / tier rules of 16.12 removed.
- Owner, 18.12: seller passed but has NO feedback as seller in the last 12 months (dormant account, possible takeover)
  → ⚠️ «давно не продавав — перевірити», never hidden for that alone.
- Card (17.12): price = one number with US shipping included; no returns, no AI comment line;
  grade = **bold** part of the margin line (4/5 or 5/5), no separate grade / «Used»; battery line only (with the
  replacement note); one line «Відгуки: як продавець N (P%) · як покупець M (Q%)»
  without the seller name (buyer side via GetFeedback FeedbackReceivedAsBuyer). No «Примітки» on ✅ cards;
  ⚠️ cards keep «Ризики». Seller check also runs on lots the AI rescued to ✅/⚠️.
- MDM text rule also catches Apple Business Account/Manager, ABM, DEP enrolled, corporate/managed/supervised device (17.12).
- Price < 50% of the price the margin is based on (MacBook buyback, iPhone retail)
  → ⚠️ «перевірити», never hidden (owner 17.12: may be a great deal).
- API error → ⚠️ «відгуки продавця не перевірено», never a reject. 17.12: eBay answers the server's page request with a
  captcha (307 → /splashui/captcha); the page check then pauses 6 h. Reliable source = Trading API with EBAY_USER_TOKEN.
- Below the separator only «🔗 View on eBay» (direct eBay link) is kept (17.12).
- Owner, 26.12: nothing named «uBuyFirst» goes to the channel (at most «UBF»), no ubf.link / ubuyfirst.com links
  or buttons (`no_ubf`; only eBay buttons are kept).
- uBuyFirst may send the photo as a separate message without a link: relayed only right after a shown lot (17.12).
- Duplicates (19.12): an item ID seen within 24 h is skipped; so is a NEW item ID with the same seller + title + price
  (seller relisted / posted the same lot twice).
- `SELLER_MODE`: on (default since 18.12) | shadow (only marks «тест: …» in the card) | off.

## Safety rules
- Never buy, bid or pay on eBay. Purchases are made by the owner.
- Do not call uBuyFirst `/api/v1/notify/platforms/{id}/test`: it forces a Telegram re-confirmation.
- Ask the owner before changing uBuyFirst searches, filters or Telegram settings.
- Do not read or print credentials; do not search the server for other services' keys.

## Files
- `relay.py` — the service. `prices.json` — buyback (MacBook) / retail (iPhone) prices.
- `test_relay.py`, `test_iphone.py`, `test_seller.py` — must print `FAILS 0`. `test_intel.py` prints sample Intel cards
  (no FAILS line): compare its output before / after a change.
- `maxprice.py` — computes uBuyFirst priceMax per search from `prices.json`.
- `deploy/` — deploy / status scripts and systemd units for the server.
