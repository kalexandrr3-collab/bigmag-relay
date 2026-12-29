#!/usr/bin/env python3
"""uBuyFirst -> Telegram relay, v2 (with listing check).

Reads messages that the uBuyFirst bot posts in a service group, removes the
header line ("🔔 uBuyFirst: N new item(s) found"), checks every eBay listing
in the message through the official eBay Browse API (full description, condition,
seller rating, price, returns) and posts the result to the target chat with a
verdict on top:

  ✅ КУПУВАТИ   - all rules passed
  ⚠️ ПЕРЕВІРИТИ - no hard defect, but something must be checked by a person
  ❌ НІ         - hard defect / margin / seller rule failed (short message)
  ⚪ НЕ ПЕРЕВІРЕНО - the API could not be reached; original message is relayed

Only the Python standard library is used.

Configuration (environment, usually /etc/ebay-relay/relay.env):
  BOT_TOKEN          token of the relay bot (secret, never logged)
  SOURCE_CHAT_ID     service group where uBuyFirst posts (-100...)
  TARGET_CHAT_ID     channel/group to post to
  SOURCE_BOT_ID      optional: only relay messages from this sender id
  EBAY_CLIENT_ID     eBay app "App ID (Client ID)", Production (secret)
  EBAY_CLIENT_SECRET eBay app "Cert ID (Client Secret)", Production (secret)
  USD_RATE           fallback UAH per USD if Minfin can't be read (default 45.43)
  REJECT_MODE        "short" (default) - post rejected lots as one line,
                     "hide" - do not post rejected lots, "full" - post full card
  PRICES_FILE        buyback price table (default prices.json next to this file)
"""
import base64
import copy
import html
import json
import logging
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

API = "https://api.telegram.org/bot{token}/{method}"
HEADER_RE = re.compile(r"^\W*ubuyfirst\s*:\s*\d+\s+new\s+items?\s+found\W*$", re.IGNORECASE)
TOKEN_RE = re.compile(r"^\d{5,}:[A-Za-z0-9_-]{30,}$")
UBF_RE = re.compile(r"https?://ubf\.link/[^\s<>()\]\[]+")
ITEM_RE = re.compile(r"ebay\.[a-z.]+/itm/(?:[^/?#]*/)?(\d{9,15})")

log = logging.getLogger("ebay-relay")


class ApiError(Exception):
    def __init__(self, description, retry_after=None):
        super().__init__(description)
        self.retry_after = retry_after


def u16len(s):
    """Length of a string in UTF-16 code units (Telegram entity offsets)."""
    return len(s.encode("utf-16-le")) // 2


def strip_header(text, entities):
    """Remove the uBuyFirst header line (and blank lines after it)."""
    if not text:
        return text, entities, False
    first, sep, rest = text.partition("\n")
    if not HEADER_RE.match(first.strip()):
        return text, entities, False
    removed = first + sep
    while rest.startswith("\n") or rest.startswith("\r\n"):
        nl = "\r\n" if rest.startswith("\r\n") else "\n"
        removed += nl
        rest = rest[len(nl):]
    cut = u16len(removed)
    new_entities = []
    for e in entities or []:
        start, end = e["offset"], e["offset"] + e["length"]
        if end <= cut:
            continue
        e = dict(e)
        new_start = max(start, cut) - cut
        e["offset"] = new_start
        e["length"] = end - cut - new_start
        if e["length"] > 0:
            new_entities.append(e)
    return rest, new_entities, True


# owner, 17.12: below the separator keep only the eBay title, the seller's description and the link;
# search name, price, BIN, seller, positive %, returns, "Found" time duplicate the card and are dropped
UBF_DROP_RE = re.compile(r"^\s*(🔍|💰|🕒|🛒|👤|✅|↩️|↩|⭐|📦|🚚)")


UBF_LINK_RE = re.compile(r"ubf\.link|ubuyfirst\.com", re.IGNORECASE)


def no_ubf(text, entities):
    """Owner, 26.12: the channel never shows the name uBuyFirst (at most «UBF») nor its links.
    Lines with a UBF address are dropped, links to non-eBay sites removed, the name replaced (same length kept)."""
    if not text:
        return text, entities
    lines = text.split("\n")
    keep_mask = [not UBF_LINK_RE.search(ln) for ln in lines]
    if not all(keep_mask):
        kept, spans, pos, new_pos = [], [], 0, 0
        for i, ln in enumerate(lines):
            full = ln + ("\n" if i < len(lines) - 1 else "")
            n = u16len(full)
            if keep_mask[i]:
                kept.append(full)
                spans.append((pos, pos + u16len(ln), new_pos))
                new_pos += n
            pos += n
        out = []
        for e in entities or []:
            for a, b, na in spans:
                if a <= e["offset"] < b:
                    out.append(dict(e, offset=na + e["offset"] - a, length=min(e["length"], b - e["offset"])))
                    break
        text, entities = "".join(kept).rstrip("\n"), out
    entities = [e for e in entities or [] if not (e.get("type") == "text_link" and UBF_LINK_RE.search(e.get("url", "")))]
    for m in reversed(list(re.finditer(r"ubuyfirst", text, re.IGNORECASE))):  # 9 chars -> «UBF», shift entities
        p, d = u16len(text[:m.start()]), 6
        text = text[:m.start()] + "UBF" + text[m.end():]
        fixed = []
        for e in entities:
            st, en = e["offset"], e["offset"] + e["length"]
            if st >= p + 9:
                st -= d
            elif st > p:
                st = p
            if en >= p + 9:
                en -= d
            elif en > p + 3:
                en = p + 3
            if en > st:
                fixed.append(dict(e, offset=st, length=en - st))
        entities = fixed
    return text, entities


def slim_ubf(text, entities, link_only=False):
    """Drop duplicate uBuyFirst lines, keeping Telegram entity offsets (UTF-16) valid."""
    if not text:
        return text, entities
    lines = text.split("\n")
    kept, spans, pos = [], [], 0          # spans: (old_start, old_end, new_start) of kept lines, UTF-16
    new_pos = 0
    for i, ln in enumerate(lines):
        full = ln + ("\n" if i < len(lines) - 1 else "")
        n = u16len(full)
        if (ln.lstrip().startswith("🔗") if link_only else not UBF_DROP_RE.match(ln)):
            kept.append(full)
            spans.append((pos, pos + u16len(ln), new_pos))
            new_pos += n
        pos += n
    out_ents = []
    for e in entities or []:
        st = e["offset"]
        for a, b, na in spans:
            if a <= st < b:
                e2 = dict(e)
                e2["offset"] = na + (st - a)
                e2["length"] = min(e["length"], b - st)
                if e2["length"] > 0:
                    out_ents.append(e2)
                break
    return "".join(kept).rstrip("\n"), out_ents


def shift_entities(entities, by):
    out = []
    for e in entities or []:
        e = dict(e)
        e["offset"] += by
        out.append(e)
    return out


def clip(text, entities, limit):
    """Cut text to `limit` UTF-16 units, dropping/trimming entities past it."""
    if u16len(text) <= limit:
        return text, entities
    units = text.encode("utf-16-le")[: (limit - 1) * 2]
    text = units.decode("utf-16-le", errors="ignore") + "…"
    lim = u16len(text) - 1
    out = []
    for e in entities or []:
        if e["offset"] >= lim:
            continue
        e = dict(e)
        e["length"] = min(e["length"], lim - e["offset"])
        if e["length"] > 0:
            out.append(e)
    return text, out


# ---------------------------------------------------------------------------
# Listing rules
# ---------------------------------------------------------------------------
NEG_RE = re.compile(r"\b(no|not|without|free of|free from|removed from|cleared from|zero|never|none|isn't|doesn't have|does not have|"
                    r"don't|no signs? of|0)\b|n't\b", re.IGNORECASE)

# (regex, reason). Any un-negated match -> hard reject.
HARD = [
    (r"for parts|parts only|not working|non[- ]?working|doesn'?t work|does not work", "не працює / на запчастини"),
    (r"\b(crack(ed|s)?|broken|shattered|smashed)\b", "тріщина / розбито"),
    (r"(screen|display|lcd|panel)[^.;\n]{0,25}\b(lines?|bands?|stripes?|spots?|stains?|blotch\w*|discolou?r\w*|"
     r"dead pixels?|bleed\w*|flicker\w*|defect\w*|damage\w*|issues?|problems?|delaminat\w*|"
     r"coating|staingate|burn[- ]?in|shadow\w*|marks?)\b", "дефект екрана", True),
    (r"\b(lines?|bands?|spots?|stains?|dead pixels?|pressure marks?|delaminat\w*|staingate|burn[- ]?in)\b"
     r"[^.;\n]{0,25}(screen|display|lcd|panel)", "дефект екрана"),
    (r"\b(damaged|defective|faulty|bad|broken|cracked|chipped|scratched|spotted|burnt)\b[^.;\n]{0,12}\b(screen|display|lcd|panel|glass)\b",
     "дефект екрана"),
    (r"\bscreen line\b|\bline on (the )?screen\b|coating (wear|peel\w*|issue)|anti[- ]?glare (wear|peel\w*)",
     "дефект екрана"),
    (r"\b(water|liquid|spill\w*)\b[^.;\n]{0,15}\b(damage\w*|exposure|contact|indicator)", "вода / рідина"),
    (r"\b(dent(s|ed)?|bent|bend|warped|ding(s)?)\b", "вм'ятина / погнутий корпус"),
    (r"\b(chips|chipped|chipping|a chip|small chip|tiny chip|minor chip)\b[^.;\n]{0,30}\b(frame|edges?|corners?|housing|body|casing|case|chassis|bezel|rails?|sides?|paint|finish|coating|anodi[sz]\w*|camera|lid|bottom)\b|"
     r"\b(frame|edges?|corners?|housing|body|casing|chassis|rails?|sides?|lid)\b[^.;\n]{0,20}\b(chips|chipped|chipping)\b|"
     r"\b(paint|finish|coating|anodi[sz]\w*|colou?r)\b[^.;\n]{0,20}\b(chip\w*|missing|worn (off|away|through)|peel\w*|flak\w*|rubbed off|coming off)|"
     r"\b(chipped|missing|worn|peeling|flaking) (paint|finish|anodi[sz]\w*)|bare (metal|aluminum|aluminium)",
     "сколи / відсутня фарба на корпусі — потрібна заміна корпусу"),
    (r"\bmdm\b|remote management|device enrollment|activation lock|icloud[- ]?lock\w*|"
     r"\bfmi on\b|find my (mac )?(is )?on|bypass\w*|firmware (lock|password)|efi (lock|password)|"
     r"bios (lock|password)|(is |are |still )locked\b|password locked|blacklist\w*|"
     # owner, 17.12: Apple Business Manager / DEP enrollment = Remote Management on setup
     r"apple business (account|manager)|business (account|manager) (is )?(activated|enrolled|registered|locked)|"
     r"\babm\b|\bdep\b[- ]?(enrolled|lock\w*|registered)|(enrolled|registered) (in|with|to) (dep|abm|apple business|mdm|an? (company|organization))|"
     r"(company|corporate|enterprise|school|business)[- ](owned|managed|enrolled) (device|mac|macbook|iphone|unit)|"
     r"\bmanaged (device|mac|macbook|iphone)|\bsupervised (device|mac|iphone|by)", "блокування / MDM / iCloud"),
    (r"service (battery|recommended)|replace (the )?battery|battery (needs|requires)|swollen|"
     r"(only )?works? (only )?(when |while )?plugged|won'?t hold (a )?charge|doesn'?t hold (a )?charge|"
     r"does not hold (a )?charge|no battery", "проблема батареї"),
    (r"won'?t (turn|power|boot|charge)|doesn'?t (turn|power|boot|charge)|does not (turn|power|boot|charge)|"
     r"no power|not (turning|powering|booting|charging)|boot ?loop|kernel panic|no display|black screen",
     "не вмикається / не завантажується"),
    (r"needs? (a )?repair|requires? repair|logic ?board (issue|problem|fail\w*|repair)|motherboard (issue|problem)|"
     r"(keyboard|keys?|trackpad|touch ?id|speakers?|camera|port|usb|wifi|wi-fi|bluetooth|microphone|mic)\b"
     r"[^.;\n]{0,20}\b(not working|doesn'?t work|does not work|broken|faulty|fail\w*|issue\w*|problem\w*|sticky|stuck)",
     "функціональна несправність"),
]
HARD = [(re.compile(h[0], re.IGNORECASE), h[1], len(h) > 2 and h[2]) for h in HARD]

WARN = [
    (r"\bas[- ]is\b", "продається AS-IS"),
    (r"read (the )?(full )?description|see description|please read", "продавець просить читати опис"),
    (r"\b(heavy|significant|noticeable|moderate) (wear|scratch\w*|scuff\w*)|fair (shape|condition)|"
     r"\bscuff\w*|\bscratch\w*|\bnicks?\b|\bchipped\b|\bchips? (on|around|along|in)\b|\bwear\b", "є сліди використання (стан 4)"),
    (r"\bno charger|charger not included|without (the |a )?charger|does not include (the |a )?charger|"
     r"\bnot include (the )?charger", "без зарядки"),
]
WARN = [(re.compile(p, re.IGNORECASE), r) for p, r in WARN]

GOOD5_RE = re.compile(r"\b(mint|like new|excellent|pristine|flawless|immaculate|open box|new condition|a\+? grade|grade a)\b",
                      re.IGNORECASE)
INFO_RE = re.compile(r"\b(tested|works?|working|functional|battery|cycle|condition|scratch\w*|screen|display)\b",
                     re.IGNORECASE)
BATT_RE = re.compile(r"(?:battery|health|max(?:imum)? capacity|bh)[^0-9\n]{0,25}(?:\n[ \t:\-–]{0,4})?(\d{2,3})\s*(?:%|percent\b|pct\b)"
                     r"|(\d{2,3})\s*(?:%|percent\b|pct\b)\s*(?:battery|health|max(?:imum)? capacity|bh)", re.IGNORECASE)
CYCLE_RE = re.compile(r"(\d{1,4})\s*(?:battery\s*)?(?:charge\s*|recharge\s*)?cycles?|cycles?(?:\s*count)?[^0-9\n]{0,12}(\d{1,4})",
                      re.IGNORECASE)


def html_to_text(s):
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s or "")
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</h\d>|</tr>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t\r\f\v ]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n", s)
    return s.strip()


LEGEND_RE = re.compile(r"(?im)^\s*(?:[-*•]\s*)?(excellent|very good|good|fair|poor|heavy wear|like new|mint|grade [a-d]|"
                       r"[a-d] grade|acceptable)\s*[:\-–]\s.*$")
EXAMPLE_RE = re.compile(r"(?i)\([^()]{0,80}\b(etc|e\.g)\b[^()]{0,10}\)|such as [^.\n]{0,80}")
POLICY_RE = re.compile(r"(?im)^.*\b(refund|return policy|returns? (are|is) accepted|restocking|money back|"
                       r"misuse|fraud\w*|unwarranted|false claims|damaged in (transit|shipping)|"
                       r"damaged items|items? (not matching|damaged))\b.*$")


GRADE_WORD_RE = re.compile(r"\b(excellent|very good|good|acceptable|fair|poor|like new|pristine|mint|grade [a-d]|"
                           r"[a-d][+-]? grade)\b", re.IGNORECASE)


def strip_grade_scale(text):
    """Remove inline grading scales like 'Excellent Lightly used… Good Normal wear… Acceptable… Poor Heavy wear…'."""
    while True:
        hits = list(GRADE_WORD_RE.finditer(text))
        cut = None
        for i in range(len(hits)):
            j = i
            words = {hits[i].group(1).lower()}
            while j + 1 < len(hits) and hits[j + 1].start() - hits[j].end() < 160:
                j += 1
                words.add(hits[j].group(1).lower())
            if len(words) >= 3:
                end = hits[j].end() + 80
                nl = text.find("\n", hits[j].end())
                if 0 <= nl < end:
                    end = nl
                cut = (hits[i].start(), min(len(text), end))
                break
        if not cut:
            return text
        text = text[:cut[0]] + " [шкала станів продавця] " + text[cut[1]:]


def clean_boilerplate(text):
    """Drop seller grading legends, examples and return-policy lines."""
    text = strip_grade_scale(text)
    text = LEGEND_RE.sub(" ", text)
    text = EXAMPLE_RE.sub(" ", text)
    text = POLICY_RE.sub(" ", text)
    return text


def negated(text, start):
    """True if the clause before `start` contains a negation word."""
    clause_start = max(text.rfind(c, 0, start) for c in ".;!?\n•*") + 1
    window = text[max(clause_start, start - 40):start]
    return bool(NEG_RE.search(window))


POST_NEG_RE = re.compile(r"^[\s:\-–]*(?:is |are |status:? |lock:? )?(free|removed|off|clean|cleared|none|no\b|"
                         r"not (present|enrolled|locked|enabled|on)|disabled|signed out|logged out|unlocked|n/?a\b)",
                         re.IGNORECASE)


def find_hard(text):
    found = []
    for rx, reason, inner in HARD:
        for m in rx.finditer(text):
            if negated(text, m.start()) or POST_NEG_RE.match(text[m.end():m.end() + 25]):
                continue
            if inner and NEG_RE.search(m.group(0)):
                continue
            snippet = text[max(0, m.start() - 30): m.end() + 30].replace("\n", " ").strip()
            found.append((reason, snippet))
            break
    return found


SCREEN_CTX_RE = re.compile(r"\b(screen|display|glass|lcd|front)\b", re.IGNORECASE)
BODY_CTX_RE = re.compile(r"\b(body|frame|housing|case|casing|back|corners?|edges?|sides?|rails?|lid|bottom|chassis|"
                         r"aluminum|aluminium|bezel|camera)\b", re.IGNORECASE)


def screen_only(text, m):
    """True if a wear word refers to the screen only (owner, 14.12: grade 4/5 depends on the housing only)."""
    a = max(text.rfind(c, 0, m.start()) for c in ".;!?\n") + 1
    ends = [i for i in (text.find(c, m.end()) for c in ".;!?\n") if i >= 0]
    clause = text[a:min(ends) if ends else len(text)]
    return bool(SCREEN_CTX_RE.search(clause)) and not BODY_CTX_RE.search(clause)


def find_warn(text):
    out = []
    for rx, reason in WARN:
        for m in rx.finditer(text):
            if negated(text, m.start()):
                continue
            if reason == "є сліди використання (стан 4)" and screen_only(text, m):
                continue
            out.append(reason)
            break
    return out


def battery_info(text):
    pct = None
    for m in BATT_RE.finditer(text):
        v = int(m.group(1) or m.group(2))
        if 40 <= v <= 100:
            pct = v
            break
    cyc = None
    for m in CYCLE_RE.finditer(text):
        v = int(m.group(1) or m.group(2))
        if 0 < v < 3000:
            cyc = v
            break
    return pct, cyc


def seller_ok(score, pct):
    """FeedbackScore rule: 200+ & >=95%; 20-199 & >=98%; <20 & 100%."""
    if score is None or pct is None:
        return None
    if score >= 200:
        return pct >= 95
    if score >= 20:
        return pct >= 98
    return pct >= 100


# owner, 17.12: the margin threshold is a percent of the SALE (retail) price at the grade we determined
MIN_MARGIN_PCT = 25   # owner, 18.12 (was 20; 16 Pro+ exception 15% removed)
MIN_MARGIN_USD = 150  # owner, 18.12: and never less than $150


def pct_need(s4, s5, pct=MIN_MARGIN_PCT):
    """Dollar thresholds (grade 4, grade 5) = pct % of the retail sale price; the pct itself is kept as [2]."""
    return (max(s4 * pct / 100, MIN_MARGIN_USD), max(s5 * pct / 100, MIN_MARGIN_USD), pct)


def iphone_min_pct(model):
    """Owner, 18.12: 25% (and $150) for all; iPhone 16 Pro Max and newer Pro / Pro Max models: 20% (and $150)."""
    g = iphone_gen(model) or 0
    if model and (model == "16 pro max" or (g >= 17 and "pro" in model)):
        return 20
    return MIN_MARGIN_PCT


def need_at(need, grade5):
    return need[1] if grade5 else need[0]


def margin_reject(use, need, sale, grade5, extra=""):
    s = sale[1] if grade5 else sale[0]
    return f"маржа {use / s * 100:.0f}% / ${int(use)} < {need[2]}% і ${MIN_MARGIN_USD}" + extra


def margin_threshold(cost):
    if cost < 300:
        return 50
    if cost < 500:
        return 70
    if cost < 800:
        return 100
    if cost <= 1200:
        return 120
    return round(cost * 0.35)  # above $1200: 35% of the purchase cost (owner, 11.12)


# --- spec extraction ---------------------------------------------------------
def _num(s):
    m = re.search(r"(\d+(?:\.\d+)?)", s or "")
    return float(m.group(1)) if m else None


def norm_size(v):
    if v is None:
        return None
    if 12.9 <= v < 14:
        return 13
    if 14 <= v < 15:
        return 14
    if 15 <= v < 16:
        return 15
    if 16 <= v < 17:
        return 16
    return None


def norm_storage(s):
    if not s:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*(TB|GB|T|G)\b", s, re.IGNORECASE)
    if not m:
        return None
    v = float(m.group(1))
    if m.group(2).upper().startswith("T"):
        v *= 1024
    v = int(round(v))
    return 1024 if v in (1000, 1024) else (2048 if v in (2000, 2048) else v)


def chip_of(s):
    m = re.search(r"\bM([1-5])\s*(Pro|Max|Ultra)?\b", s or "", re.IGNORECASE)
    if not m:
        return None
    return ("m" + m.group(1) + (" " + m.group(2).lower() if m.group(2) else "")).strip()


def intel_of(s):
    """'Intel Core i5 1.4GHz' / 'i5 1.4' -> 'i5 1.4'."""
    s = s or ""
    m = re.search(r"\b(i[3579])\b(?:[^0-9\n]{0,25}?(\d\.\d{1,2})\s*(?:ghz)?)?", s, re.IGNORECASE)
    if not m:
        return None
    cpu = m.group(1).lower()
    sp = m.group(2)
    if not sp:
        m2 = re.search(r"(\d\.\d{1,2})\s*ghz", s, re.IGNORECASE)
        sp = m2.group(1) if m2 else None
    return f"{cpu} {float(sp):.1f}" if sp else cpu


def year_of(s):
    m = re.search(r"\b(20(?:1[5-9]|2\d))\b", s or "")
    return int(m.group(1)) if m else None


def spec_from_alias(alias):
    """'MacBook Pro 16 M1 Pro 2021 16GB 512GB | C4 review' -> key parts."""
    if not alias:
        return None
    a = alias.split("|")[0]
    fam = "air" if re.search(r"macbook air", a, re.I) else ("pro" if re.search(r"macbook pro", a, re.I) else None)
    if not fam:
        return None
    m = re.search(r"macbook (?:air|pro)\s+(\d+(?:\.\d+)?)", a, re.I)
    size = norm_size(float(m.group(1))) if m else None
    gbs = re.findall(r"(\d+)\s*(GB|TB)", a, re.I)
    ram = int(gbs[0][0]) if len(gbs) >= 2 else None
    ssd = norm_storage("".join(gbs[1])) if len(gbs) >= 2 else None
    chip = chip_of(a) or intel_of(a)
    return {"fam": fam, "size": size, "chip": chip, "ram": ram, "ssd": ssd,
            "year": year_of(a) if chip and chip.startswith("i") else None}


RAM_VALUES = (8, 16, 18, 24, 32, 36, 48, 64, 96, 128)
RAM_RE = re.compile(r"\b(\d{1,3})\s*GB\s*(?:of\s*)?(?:unified\s*)?(?:RAM|memory|LPDDR\w*|DDR\w*)\b"
                    r"|\b(?:RAM|memory)\s*[:\-]?\s*(\d{1,3})\s*GB\b"
                    r"|\b(\d{1,3})\s*GB\s*/\s*\d+\s*(?:GB|TB)\b", re.IGNORECASE)


def ram_from_text(text):
    for m in RAM_RE.finditer(text or ""):
        v = int(next(g for g in m.groups() if g))
        if v in RAM_VALUES:
            return v
    return None


def lower_ram_price(prices, spec):
    """Same model with less RAM, highest available: a floor for the buyback price."""
    if not spec.get("ram"):
        return None, None
    for r in sorted((r for r in RAM_VALUES if r < spec["ram"]), reverse=True):
        k = spec_key(dict(spec, ram=r))
        if k and k in prices:
            return k, r
    return None, None


def spec_from_item(item):
    asp = {}
    for a in item.get("localizedAspects") or []:
        asp[a.get("name", "").lower()] = a.get("value", "")
    title = item.get("title", "")
    model = asp.get("model", "") + " " + title
    fam = "air" if re.search(r"macbook air", model, re.I) else ("pro" if re.search(r"macbook pro", model, re.I) else None)
    size = norm_size(_num(asp.get("screen size")))
    if size is None:
        m = re.search(r"(1[3-6](?:\.\d)?)\s*(?:\"|”|''|-?inch|in\b)", title, re.I)
        size = norm_size(float(m.group(1))) if m else None
    chip = chip_of(asp.get("processor", "")) or chip_of(title)
    year = None
    if not chip:
        chip = intel_of(asp.get("processor", "") + " " + asp.get("processor speed", "")) or intel_of(title)
        year = year_of(asp.get("release year", "")) or year_of(title)
    ram = None
    m = re.search(r"(\d+)\s*GB", asp.get("ram size", ""), re.I)
    if m and int(m.group(1)) in RAM_VALUES:  # owner, 22.12: sellers put the SSD size there (e.g. 256 GB) — ignore it
        ram = int(m.group(1))
    if ram is None:  # not in item specifics: try the listing title / seller notes
        ram = ram_from_text(f"{title}\n{item.get('conditionDescription') or ''}")
    ssd = norm_storage(asp.get("ssd capacity", "") or asp.get("hard drive capacity", "") or asp.get("storage capacity", ""))
    return {"fam": fam, "size": size, "chip": chip, "ram": ram, "ssd": ssd, "year": year}


def spec_key(s):
    if not s or None in (s.get("fam"), s.get("size"), s.get("chip"), s.get("ram"), s.get("ssd")):
        return None
    if s["chip"].startswith("i"):
        if not s.get("year") or " " not in s["chip"]:
            return None
        return f"{s['fam']}|{s['size']}|{s['chip']}|{s['year']}|{s['ram']}|{s['ssd']}"
    return f"{s['fam']}|{s['size']}|{s['chip']}|{s['ram']}|{s['ssd']}"


def spec_str(s):
    if not s:
        return "?"
    fam = {"air": "MBA", "pro": "MBP"}.get(s.get("fam"), "?")
    ssd = s.get("ssd")
    ssd = (f"{ssd // 1024}TB" if ssd and ssd >= 1024 else f"{ssd}") if ssd else "?"
    chip = s.get("chip") or "?"
    chip = chip.upper().replace("PRO", "Pro").replace("MAX", "Max") if not chip.startswith("i") else chip
    year = f" {s['year']}" if s.get("year") else ""
    return f"{fam} {s.get('size') or '?'} {chip}{year} {s.get('ram') or '?'}/{ssd}"


def spec_conflict(a, b):
    if not a or not b:
        return []
    out = []
    for k, name in (("fam", "модель"), ("size", "діагональ"), ("chip", "процесор"), ("year", "рік"),
                    ("ram", "RAM"), ("ssd", "SSD")):
        va, vb = a.get(k), b.get(k)
        if k == "chip" and va and vb and va.startswith("i") and (" " not in va or " " not in vb):
            va, vb = va.split()[0], vb.split()[0]  # speed unknown on one side: compare cpu family only
        if va and vb and va != vb:
            out.append(name)
    return out


# --- iPhone -----------------------------------------------------------------
IPHONE_RE = re.compile(r"iphone\s*(1[3-9]|air)\s*(e)?\b\s*(pro\s*max|pro|plus|mini)?", re.IGNORECASE)
CARRIER_RE = re.compile(r"\b(at&t|att|verizon|t-?mobile|sprint|cricket|boost|metro(?:pcs)?|us cellular|tracfone|"
                        r"straight talk|visible|xfinity|spectrum|total wireless|mint mobile|google fi)\b", re.IGNORECASE)
IP_LOCK_RE = re.compile(r"\b(carrier|network|sim)[- ]locked|\blocked to (?:the )?\w+|financed|balance (?:owed|due)|unpaid balance|"
                        r"black ?list\w*|bad (?:esn|imei)|blocked imei|imei (?:is )?blocked|reported (?:lost|stolen)|"
                        r"lost or stolen|payment plan", re.IGNORECASE)
IP_PARTS_RE = re.compile(r"unknown part|non[- ]?genuine|not genuine|after[- ]?market|third[- ]party (?:screen|display|battery|parts?|camera|lcd|oled)|generic "
                         r"(?:screen|display|battery|parts?)|copy screen|incell|important (?:display|battery|camera) message|"
                         r"(?:screen|display|battery|camera|back glass)[^.;\n]{0,25}\b(?:replaced|replacement)|"
                         r"\breplaced\b[^.;\n]{0,25}(?:screen|display|battery|camera|back glass)", re.IGNORECASE)
APPLE_REPAIR_RE = re.compile(r"by apple|apple store|apple authori[sz]ed|genuine apple|original apple|apple (?:certified|service)",
                             re.IGNORECASE)
FACEID_RE = re.compile(r"face ?id[^.;\n]{0,25}(not working|doesn'?t work|does not work|broken|disabled|unavailable|issue|"
                       r"problem|fail\w*|inoperable)|no face ?id|without face ?id|face ?id (?:is )?(?:off|not available)",
                       re.IGNORECASE)


# Battery replacement cost, UAH (табл. 1u6D-aQB…, вкладка iPhone, колонка «Акб», оновл. 21.09.2026).
# 17-та серія, 16e, Air, 18 — у таблиці немає ціни.
IPHONE_BATTERY_UAH = {
    "13 mini": 1100, "13": 1100, "13 pro": 1300, "13 pro max": 1300,
    "14": 1300, "14 plus": 1300, "14 pro": 1400, "14 pro max": 1400,
    "15": 1600, "15 plus": 1600, "15 pro": 1600, "15 pro max": 1600,
    "16": 3100, "16 plus": 3800, "16 pro": 3800, "16 pro max": 3900,
}

# Front glass replacement, UAH (same table, column «Скло перед», 21.09.2026). 16e, 18 — no price.
IPHONE_GLASS_UAH = {
    "13 mini": 1300, "13": 1300, "13 pro": 1500, "13 pro max": 1500,
    "14": 1800, "14 plus": 1800, "14 pro": 1600, "14 pro max": 1600,
    "15": 1700, "15 plus": 1700, "15 pro": 2000, "15 pro max": 2000,
    "16": 2000, "16 plus": 2000, "16 pro": 2500, "16 pro max": 2500,
    "17": 5000, "17 pro": 5000, "17 pro max": 5000, "air": 6000,
}


def iphone_battery_min(model):
    """Below this health the battery needs replacement: 87% for 14–17 Pro/Pro Max, else 85%."""
    return 87 if re.match(r"1[4-7] pro", model or "") else 85


def iphone_model(s):
    m = IPHONE_RE.search(s or "")
    if not m:
        return None
    base = m.group(1).lower() + (m.group(2) or "").lower()
    suf = re.sub(r"\s+", " ", (m.group(3) or "").lower()).strip()
    return (base + (" " + suf if suf else "")).strip()


def iphone_gen(model):
    if not model:
        return None
    if model.startswith("air"):
        return 17
    m = re.match(r"(\d+)", model)
    return int(m.group(1)) if m else None


IPHONE_VARIANT_RANK = {"e": 0, "mini": 1, "": 2, "plus": 3, "air": 3.5, "pro": 4, "pro max": 5}


def iphone_compare(a, b):
    """>0 if model a is better than b, <0 if worse, 0 if equal or unknown (e.g. '15' vs '15 pro' → -1)."""
    def key(m):
        if not m:
            return None
        if m.startswith("air"):
            return (17, IPHONE_VARIANT_RANK["air"])
        g = re.match(r"(\d+)(e)?\s*(.*)", m)
        if not g:
            return None
        var = "e" if g.group(2) else g.group(3).strip()
        return (int(g.group(1)), IPHONE_VARIANT_RANK.get(var, 2))
    ka, kb = key(a), key(b)
    if not ka or not kb or ka == kb:
        return 0
    return 1 if ka > kb else -1


def iphone_threshold(model):
    g = iphone_gen(model)
    if g is None:
        return None
    if g <= 14:
        return 100
    if g == 15:
        return 110
    return 130


def iphone_spec(item, alias):
    asp = {a.get("name", "").lower(): a.get("value", "") for a in item.get("localizedAspects") or []}
    title = item.get("title", "")
    m_alias = iphone_model(alias)
    m_item = iphone_model(asp.get("model", "")) or iphone_model(title)
    s_alias = None
    g = re.search(r"(\d+)\s*(GB|TB)", (alias or "").split("|")[0], re.I)
    if g:
        s_alias = norm_storage(g.group(0))
    s_item = norm_storage(asp.get("storage capacity", "")) or None
    return m_alias, m_item, s_alias, s_item, asp


# ---------------------------------------------------------------------------
# iPhone vs SC wholesale price list (owner, 28.12)
# ---------------------------------------------------------------------------
# owner, 28.12: how much cheaper than the SC price a lot must be, by the SC price
SC_TIERS = ((350, 15), (500, 10), (700, 8))  # SC < $350: ≥ 15%; < $500: ≥ 10%; < $700: ≥ 8%
SC_PCT_TOP = 5                                # SC ≥ $700: ≥ 5%
SC_MISSING_GRADE_PCT = 2  # no AB -> 4/5 lot vs A/A- with +2%; no A/A- -> 5/5 lot vs AB with −2%


def sc_model(name):
    """'iPhone 15 Pro Max' -> ('15 pro max', 'esim'); 'iPhone 14 (Psim)' -> ('14', 'sim'); 'iPhone 17 Air' -> ('air', ...)."""
    n = (name or "").lower()
    variant = "sim" if "psim" in n or "physical" in n else "esim"
    n = re.sub(r"\(.*?\)", " ", n)
    if re.search(r"\bair\b", n):
        return "air", variant
    m = re.search(r"iphone\s*(1[3-9])\s*(e)?\b\s*(pro\s*max|pro|plus|mini)?", n)
    if not m:
        return None, None
    suf = re.sub(r"\s+", " ", m.group(3) or "").strip()
    return (m.group(1) + (m.group(2) or "") + (" " + suf if suf else "")).strip(), variant


def parse_sc(data):
    """Apps Script JSON {date, items:[{model, gb, grade, price}]} -> {'date', 'p': {'model|gb|variant': {4: $, 5: $}}}."""
    out = {}
    for it in (data or {}).get("items") or []:
        model, variant = sc_model(it.get("model"))
        gb = norm_storage(str(it.get("gb") or ""))
        try:
            price = float(it.get("price"))
        except (TypeError, ValueError):
            continue
        if not model or not gb or price <= 0:
            continue
        g = str(it.get("grade") or "").upper().replace(" ", "")
        grade = 5 if g.startswith("A/") or g in ("A", "A-") else (4 if g.startswith("AB") else None)
        if grade:
            out.setdefault(f"{model}|{gb}|{variant}", {})[grade] = price
    return {"date": (data or {}).get("date"), "p": out}


def sc_need_pct(sc_price, shift=0):
    return next((p for lim, p in SC_TIERS if sc_price < lim), SC_PCT_TOP) + shift


def sc_compare(row, lot_price):
    """Owner, 28.12: bare prices — lot (BIN + US shipping) vs the SC price, no fees / shipping to Ukraine on either side.
    For grade 4 and 5: (sc_price, lot_price, saving $, saving %, needed %, sc grade used)."""
    res = {}
    for g in (4, 5):
        if g in row:
            price, shift, used = row[g], 0, g
        elif row:
            used = 5 if g == 4 else 4
            price = row[used]
            shift = SC_MISSING_GRADE_PCT if g == 4 else -SC_MISSING_GRADE_PCT
        else:
            continue
        save = price - lot_price
        res[g] = (price, lot_price, save, save / price * 100, sc_need_pct(price, shift), used)
    return res


def evaluate_iphone_sc(item, model, storage, full, sc, warn, rej, facts, bin_price, ship, prices=None, rate=None):
    prices = prices or {}
    gen = iphone_gen(model)
    variant = "esim" if (gen and gen >= 14 and not (model or "").startswith("air")
                         and not re.search(r"physical sim|dual sim|nano[- ]?sim|sim tray", full, re.I)) else "sim"
    facts["spec"] = f"iPhone {(model or '?').title()} {storage or '?'}GB" + (" eSIM" if variant == "esim" else "")
    facts["margin"] = None
    p = sc.get("p") or {}
    row = p.get(f"{model}|{storage}|{variant}") or p.get(f"{model}|{storage}|esim") or p.get(f"{model}|{storage}|sim")
    if bin_price is None:
        warn.append("ціна невідома")
        return
    if not row:
        warn.append("моделі немає в прайсі SC — вигоду не пораховано")
        return
    cmp = sc_compare(row, bin_price + (ship or 0))
    facts["sc"] = cmp
    g5 = facts.get("grade") == 5
    c = cmp[5 if g5 else 4]
    # margin = saving vs SC in $, so the stats / AI grade rescue keep working
    need = (cmp[4][0] * cmp[4][4] / 100, cmp[5][0] * cmp[5][4] / 100, None)
    facts["margin"] = (cmp[4][2], cmp[5][2], need)
    if c[3] < c[4] - 1e-9:
        grade_txt = "5/5" if g5 else "4/5"
        rej.append(f"маржа: дешевше за SC лише на {c[3]:.0f}% (${c[2]:.0f}) для {grade_txt}, потрібно ≥ {c[4]}%")
    # owner, 28.12: the card also shows our Ukrainian retail price (РРЦ) in $ for the same grade
    key = f"iphone|{model}|{storage}|{variant}"
    if key not in prices:
        key = f"iphone|{model}|{storage}|sim"
    if key in prices and rate:
        p4, p5 = prices[key]
        facts["rrc"] = (p4 / rate, p5 / rate)
    if ship is None:
        warn.append("доставка по США не врахована")


def evaluate_iphone(item, alias, full, prices, rate, rej, warn, facts, bin_price, ship, pct):
    m_alias, m_item, s_alias, s_item, asp = iphone_spec(item, alias)
    model = m_alias or m_item
    storage = s_item or s_alias
    if m_alias and m_item and m_alias != m_item:
        warn.append(f"розбіжність з пошуком: модель ({m_item})")
    if s_alias and s_item and s_alias != s_item:
        warn.append(f"розбіжність з пошуком: пам'ять ({s_item})")
    # carrier lock
    net = " ".join(asp.get(k, "") for k in ("network", "lock status", "carrier"))
    unlocked = bool(re.search(r"\bunlocked\b", net + " " + item.get("title", ""), re.I))
    m = IP_LOCK_RE.search(full)
    if m and not negated(full, m.start()):
        rej.append(f"блокування / оператор: «{full[max(0, m.start()-25):m.end()+25].strip()[:80]}»")
    elif CARRIER_RE.search(net) and not unlocked:
        rej.append(f"прив'язка до оператора ({net.strip()[:40]})")
    elif not unlocked:
        warn.append("Unlocked не підтверджено")
    # parts
    for m in IP_PARTS_RE.finditer(full):
        if negated(full, m.start()):
            continue
        ctx = full[max(0, m.start() - 40):m.end() + 40]
        if APPLE_REPAIR_RE.search(ctx):
            warn.append("заміна деталі (Apple?) — перевірити оригінальність")
        else:
            rej.append(f"неоригінальна / замінена деталь: «{ctx.strip()[:90]}»")
        break
    m = FACEID_RE.search(full)
    if m and not negated(full, m.start()):
        rej.append("Face ID не працює")
    sc = prices.get("_sc") if isinstance(prices, dict) else None
    if sc:  # owner, 28.12: compared with SC wholesale prices; repairs (battery, glass) are not counted
        evaluate_iphone_sc(item, model, storage, full, sc, warn, rej, facts, bin_price, ship, prices, rate)
        return
    # battery: below the threshold = replacement, its cost is deducted from the margin
    bmin = iphone_battery_min(model)
    repl_uah = IPHONE_BATTERY_UAH.get(model)
    batt_cost = 0.0
    if pct is not None and pct < bmin:
        if repl_uah and rate:
            batt_cost = repl_uah / rate
            facts["battery_note"] = f"батарея {pct}% < {bmin}% → заміна {repl_uah} грн (~${batt_cost:.0f}) врахована"
        else:
            rej.append(f"батарея {pct}% < {bmin}%, заміна для цієї моделі не робиться")
    elif pct is None:  # unknown: assume it needs replacement (owner, 11.12)
        if repl_uah and rate:
            batt_cost = repl_uah / rate
            facts["battery_note"] = f"батарея невідома → заміну {repl_uah} грн (~${batt_cost:.0f}) враховано"
            warn.append("батарея невідома — заміну враховано")
        else:
            rej.append("батарея невідома, а заміна для цієї моделі не робиться")
    # spec / margin on RETAIL price
    gen = iphone_gen(model)
    variant = "esim" if (gen and gen >= 14 and not (model or "").startswith("air")
                         and not re.search(r"physical sim|dual sim|nano[- ]?sim|sim tray", full, re.I)) else "sim"
    facts["spec"] = f"iPhone {(model or '?').title().replace('Pro Max', 'Pro Max')} {storage or '?'}GB" + (" eSIM" if variant == "esim" else "")
    key = f"iphone|{model}|{storage}|{variant}"
    if key not in prices:
        key = f"iphone|{model}|{storage}|sim"
    facts["margin"] = None
    if bin_price is None:
        warn.append("ціна невідома")
    elif key in prices and rate:
        p4, p5 = prices[key]
        cost = bin_price * 1.15 + (ship or 0) + batt_cost
        m4, m5 = p4 / rate - cost, p5 / rate - cost
        need = pct_need(p4 / rate, p5 / rate, iphone_min_pct(model))
        facts["margin"] = (m4, m5, need)
        facts["sale"] = (p4 / rate, p5 / rate)
        g5 = facts.get("grade") == 5
        use = m5 if g5 else m4
        if use < need_at(need, g5):
            rej.append(margin_reject(use, need, facts["sale"], g5,
                                     f" (із заміною батареї, бо батарея невідома; без заміни ${int(use + batt_cost)})"
                                     if batt_cost and pct is None else ""))
        if ship is None:
            warn.append("доставка по США не врахована")
    else:
        warn.append("моделі немає в прайсі — маржу не пораховано")



# ---------------------------------------------------------------------------
# MacBook battery replacement and charger (owner, 18.12; prices UAH from the owner's tables)
# ---------------------------------------------------------------------------
MAC_BATT_CYCLES_MAX = 500  # more cycles -> replacement


def mac_battery_min(spec):
    """Below this health the battery needs replacement: Intel 83%, Apple Silicon 85%."""
    return 83 if (spec.get("chip") or "").startswith("i") else 85


def mac_battery_uah(spec):
    """Battery replacement price, UAH, or None. Missing models take the nearest one (owner, 18.12):
    Pro 13 M2 = M1, 14/16 M3 Pro/Max = M2 Pro, Air M4 = M3."""
    fam, size, chip, year = spec.get("fam"), spec.get("size"), spec.get("chip") or "", spec.get("year")
    if fam == "air":
        if chip.startswith("i"):
            return 2800
        return 3000 if chip == "m1" else 3900
    if fam != "pro":
        return None
    if chip.startswith("i"):
        if not year:
            return None
        if size == 13:
            return 3000 if year <= 2017 else 3200 if year <= 2019 else 4000
        if size == 15:
            return 3400 if year <= 2015 else 3200
        if size == 16:
            return 4000
        return None
    if size == 13:
        return 4000
    if size in (14, 16):
        base = chip.split()[0]
        if base == "m1":
            return 4500
        if base == "m2":
            return 5000
        if base == "m3":
            return 4500 if chip == "m3" else 5000
    return None


def mac_charger_uah(spec):
    """Original charger (block + cable) price, UAH, and its name, or (None, None)."""
    fam, size, chip = spec.get("fam"), spec.get("size"), spec.get("chip") or ""
    intel = chip.startswith("i")
    if fam == "air":
        if intel or chip == "m1":
            return 1750, "30W + USB-C"
        return 2600, "30W + MagSafe 3"
    if fam != "pro":
        return None, None
    if intel:
        return {13: (1800, "61W + USB-C"), 15: (2050, "87W + USB-C"), 16: (2200, "96W + USB-C")}.get(size, (None, None))
    if size == 13:
        return (1800, "61W + USB-C") if chip == "m1" else (1900, "67W + USB-C")
    if size == 14:
        return (3050, "96W + MagSafe 3") if "max" in chip else (2750, "67W + MagSafe 3")
    if size == 16:
        return 3750, "140W + MagSafe 3"
    return None, None


NO_CHARGER_RE = re.compile(r"\bno (power )?(charger|power adapter|power supply|charging (cable|brick|block))|"
                           r"(charger|power adapter|power supply)s? (is |are )?not included|"
                           r"without (the |a |an |any )?(charger|power adapter|power supply)|"
                           r"does(n'?t| not) (come with|include) (the |a |an |any )?(charger|power adapter)|"
                           r"\bnot include (the |a )?(charger|power adapter)|"
                           r"\b(laptop|computer|macbook|unit|device|machine) only\b", re.IGNORECASE)
CHARGER_RE = re.compile(r"\b(?:with|includes?|including|comes? with|included:?|\+|and|plus)\s+"
                        r"(?:the |a |an |its |original |genuine |apple |oem |official )*"
                        r"(?:\d{2,3}\s*w(?:att)?\s+)?(?:usb[- ]?c |magsafe ?\d? )?"
                        r"(?:charger|power adapter|power supply|charging (?:cable|brick|block))|"
                        r"(?:charger|power adapter|power supply)\b[^.\n]{0,25}\bincluded\b|"
                        r"\b(?:with|includes?|including|comes? with)\s+(?:the |all |its |original |all original )*(?:box(?:,| and| &) )?"
                        r"(?:original )?accessories|\baccessories (?:are )?included", re.IGNORECASE)


def mac_charger_state(text):
    """'no' (explicitly without a charger), 'yes' (explicitly included) or None (not mentioned)."""
    for m in NO_CHARGER_RE.finditer(text or ""):
        return "no"
    for m in CHARGER_RE.finditer(text or ""):
        if not negated(text, m.start()) and not re.search(r"\bnot\b", m.group(0), re.I):
            return "yes"
    return None


def mac_extras(spec, pct, cyc, batt_problem, charger, rate, facts):
    """Owner, 18.12: battery replacement and a missing charger are added to the MacBook cost. Returns USD."""
    extra = 0.0
    bmin = mac_battery_min(spec)
    uah = mac_battery_uah(spec)
    why = None
    if batt_problem:
        why = "проблема батареї (Service / не тримає заряд)"
    elif pct is not None and pct < bmin:
        why = f"батарея {pct}% < {bmin}%"
    elif cyc is not None and cyc > MAC_BATT_CYCLES_MAX:
        why = f"{cyc} циклів > {MAC_BATT_CYCLES_MAX}"
    elif pct is None and cyc is None:
        why = "батарея невідома"
    if why:
        if uah and rate:
            extra += uah / rate
            facts["battery_note"] = f"{why} → заміна {uah} грн (~${uah / rate:.0f}) врахована"
        else:
            facts["battery_note"] = f"{why} → ціни заміни для моделі немає, не враховано"
    c_uah, c_name = mac_charger_uah(spec)
    if charger != "yes" and c_uah and rate:
        extra += c_uah / rate
        what = "без зарядки" if charger == "no" else "зарядка не згадана"
        facts["charger_note"] = f"{what} → {c_name}, {c_uah} грн (~${c_uah / rate:.0f}) враховано"
        facts["charger_unknown"] = charger is None
    return extra


def evaluate(item, alias, prices, rate):
    """Return a dict with verdict, reasons, warnings and facts for one listing."""
    rej, warn, facts = [], [], {}
    title = item.get("title", "")
    desc = html_to_text(item.get("description") or "")
    extra = " \n ".join(filter(None, [item.get("shortDescription"), item.get("conditionDescription"),
                                       " ".join(d.get("conditionDescription", "") for d in item.get("conditionDescriptors") or [] if isinstance(d, dict))]))
    full = clean_boilerplate(f"{title}\n{extra}\n{desc}")

    # availability / format
    status = ""
    for av in item.get("estimatedAvailabilities") or []:
        status = av.get("estimatedAvailabilityStatus") or status
    if status and status not in ("IN_STOCK", "LIMITED_STOCK"):
        rej.append("вже недоступний")
    if "FIXED_PRICE" not in (item.get("buyingOptions") or []):
        rej.append("не Buy It Now")

    cond_id = str(item.get("conditionId") or "")
    facts["condition"] = item.get("condition") or "?"
    if cond_id == "7000" or re.search(r"parts", facts["condition"], re.I):
        rej.append("стан: for parts / not working")

    for reason, snip in find_hard(full):
        rej.append(f"{reason}: «{snip[:90]}»")
    warn += find_warn(full)

    pct, cyc = battery_info(full)
    facts["battery"] = pct
    facts["cycles"] = cyc
    if pct is not None and pct < 80:
        warn.append(f"батарея {pct}%")
    if cyc is not None and cyc > 1000:
        warn.append(f"{cyc} циклів")
    if pct is None and cyc is None:
        warn.append("батарея не вказана")
    if len(desc) < 40 or not INFO_RE.search(extra + "\n" + desc):
        warn.append("опис шаблонний — стан не описано")

    # seller
    sel = item.get("seller") or {}
    score = sel.get("feedbackScore")
    try:
        fpct = float(sel.get("feedbackPercentage")) if sel.get("feedbackPercentage") is not None else None
    except ValueError:
        fpct = None
    facts["seller_name"], facts["seller_score"], facts["seller_pct"] = sel.get("username", "?"), score, fpct
    facts["seller"] = f"{sel.get('username', '?')} {score if score is not None else '?'} / {fpct if fpct is not None else '?'}%"
    ok = seller_ok(score, fpct)
    if ok is False:
        rej.append("продавець не проходить за рейтингом")
    elif ok is None:
        warn.append("рейтинг продавця не підтверджено")

    rt = item.get("returnTerms") or {}
    facts["returns"] = "так" if rt.get("returnsAccepted") else "ні"

    # price
    try:
        bin_price = float(item["price"]["value"])
    except (KeyError, TypeError, ValueError):
        bin_price = None
    ship = None
    for so in item.get("shippingOptions") or []:
        try:
            ship = float(so["shippingCost"]["value"])
            break
        except (KeyError, TypeError, ValueError):
            continue
    facts["bin"] = bin_price
    facts["ship"] = ship

    # spec + margin
    is_iphone = bool(iphone_model(alias) or (not re.search(r"macbook", (alias or "") + item.get("title", ""), re.I)
                                             and iphone_model(item.get("title", ""))))
    if is_iphone:
        grade5 = (bool(GOOD5_RE.search(full)) or cond_id in ("2010", "1500", "2000")) \
            and "є сліди використання (стан 4)" not in warn
        facts["grade"] = 5 if grade5 else 4
        warn[:] = [w for w in warn if w not in ("батарея не вказана", "без зарядки")
                   and not re.match(r"батарея \d+%$", w)]  # iPhone battery is handled by the replacement rule
        evaluate_iphone(item, alias, full, prices, rate, rej, warn, facts, bin_price, ship, pct)
        return _finish(rej, warn, facts, title, item)
    # owner, 18.12: MacBook battery and charger go into the cost (no generic battery / charger warnings)
    batt_problem = any(r.startswith("проблема батареї") for r in rej)
    rej[:] = [r for r in rej if not r.startswith("проблема батареї")]
    warn[:] = [w for w in warn if w not in ("батарея не вказана", "без зарядки")
               and not re.match(r"(батарея \d+%|\d+ циклів)$", w)]
    charger = mac_charger_state(full)
    s_alias = spec_from_alias(alias)
    s_item = spec_from_item(item)
    if s_alias and (s_alias.get("chip") or "").startswith("i"):
        # Intel: the search name is the primary source (eBay titles are vague about CPU speed/year)
        spec = dict(s_alias)
        for k in spec:
            if not spec[k] and s_item.get(k):
                spec[k] = s_item[k]
        if s_item.get("ram"):
            spec["ram"] = s_item["ram"]  # searches no longer filter RAM: trust the listing
    else:
        spec = dict(s_item)
        for k in spec:
            if not spec[k] and s_alias and s_alias.get(k):
                spec[k] = s_alias[k]
    conf = [c for c in spec_conflict(s_alias, s_item) if c != "RAM"]
    if not s_item.get("ram"):
        warn.append("RAM не вказано в характеристиках — взято з пошуку")
    if conf:
        warn.append("розбіжність з пошуком: " + ", ".join(conf))
    facts["spec"] = spec_str(spec)
    key = spec_key(spec)
    grade5 = (bool(GOOD5_RE.search(full)) or cond_id in ("2010", "1500", "2000")) \
        and "є сліди використання (стан 4)" not in warn
    facts["grade"] = 5 if grade5 else 4
    facts["margin"] = None
    if bin_price is None:
        warn.append("ціна невідома")
    elif key and rate and (key in prices or lower_ram_price(prices, spec)[0]):
        floor_ram = None
        if key not in prices:
            key, floor_ram = lower_ram_price(prices, spec)
            facts["price_note"] = f"конфігурації немає в прайсі — ціна за {floor_ram}GB RAM (мінімум)"
        p5, p4 = prices[key]
        extra = mac_extras(spec, pct, cyc, batt_problem, charger, rate, facts)
        cost = bin_price * 1.15 + (ship or 0) + extra
        # owner, 17.12: margin = RETAIL price − cost; the lot passes if it is ≥ MIN_MARGIN_PCT % of the retail price
        r5, r4 = prices.get("retail|" + key, (p5, p4))
        m5, m4 = r5 / rate - cost, r4 / rate - cost
        need = pct_need(r4 / rate, r5 / rate)
        facts["margin"] = (m4, m5, need)
        facts["sale"] = (r4 / rate, r5 / rate)
        facts["buyback"] = (p4 / rate, p5 / rate)  # only for the "suspiciously cheap" check
        use = m5 if grade5 else m4
        if use < need_at(need, grade5):
            if floor_ram:  # real price is higher than the floor: cannot reject on margin
                warn.append("моделі немає в прайсі — маржу не пораховано")
            else:
                rej.append(margin_reject(use, need, facts["sale"], grade5))
        if ship is None:
            warn.append("доставка по США не врахована")
    else:
        warn.append("моделі немає в прайсі — маржу не пораховано")

    return _finish(rej, warn, facts, title, item)


INFO_ONLY = ("без зарядки", "є сліди використання (стан 4)", "батарея не вказана", "доставка по США не врахована",
             "батарея невідома — заміну враховано")


def _finish(rej, warn, facts, title, item):
    rej = list(dict.fromkeys(rej))
    warn = list(dict.fromkeys(warn))
    soft = [w for w in warn if w not in INFO_ONLY]
    if rej:
        verdict = "no"
    elif soft:
        verdict = "check"
    else:
        verdict = "buy"
    return {"verdict": verdict, "reject": rej, "warn": warn, "facts": facts,
            "title": title, "url": item.get("itemWebUrl")}


VERDICT_LABEL = {"buy": "✅ КУПУВАТИ", "check": "⚠️ ПЕРЕВІРИТИ", "no": "❌ НІ", "na": "⚪ НЕ ПЕРЕВІРЕНО"}


def money(v):
    return "?" if v is None else (f"${v:,.0f}" if v == int(v) else f"${v:,.2f}")


B0, B1 = "\x01", "\x02"  # bold markers inside rendered cards; turned into Telegram entities by take_bold()


def take_bold(text):
    """Strip B0/B1 markers and return (clean_text, bold entities with UTF-16 offsets)."""
    out, ents, start, pos = [], [], None, 0
    for ch in text:
        if ch == B0:
            start = pos
        elif ch == B1:
            if start is not None and pos > start:
                ents.append({"type": "bold", "offset": start, "length": pos - start})
            start = None
        else:
            out.append(ch)
            pos += u16len(ch)
    return "".join(out), ents


def _pct(p):
    return "" if p is None else (f" ({p:.0f}%)" if round(p, 1) == int(p) else f" ({p:.1f}%)")


def seller_line(f):
    """Owner, 17.12: one line — feedback as seller and as buyer, each with its %; no separate total."""
    sfb, c = f.get("seller_fb"), f.get("seller_counts")
    score, total_pct = f.get("seller_score"), f.get("seller_pct")
    parts = ["Відгуки:"]  # owner, 17.12: no seller name
    if c and (c["exact"] or c["sn"] < 25):
        parts.append(f"як продавець {c['sn']}{_pct(c['spct'])}")
        if c.get("bn") is not None:
            parts.append(f"як покупець {c['bn']}{_pct(c['bpct'])}")
        elif score is not None:
            parts.append(f"як покупець ~{max(score - c['sn'], 0)}")
    elif c:
        parts.append(f"як продавець 25+{_pct(c['spct'])}")
        parts.append(f"всього {score if score is not None else '?'}{_pct(total_pct)}")
    else:
        parts.append(f"всього {score if score is not None else '?'}{_pct(total_pct)}")
        if sfb:
            parts.append("відгуки як продавця не перевірено")
    line = parts[0] + " " + " · ".join(parts[1:])
    if sfb and sfb[0] != "err" and not SELLER_MODE_ON[0]:
        would = {"ok": "✅", "warn": "було б ⚠️", "hide": "було б приховано"}[sfb[0]]
        reason = sfb[3] if len(sfb) > 3 else ""
        line += f" (тест: {would}{' — ' + reason if reason and sfb[0] != 'ok' else ''})"
    return line


def render(ev):
    f = ev["facts"]
    label = VERDICT_LABEL[ev["verdict"]]
    if ev["verdict"] == "check" and "моделі немає в прайсі — маржу не пораховано" in ev["warn"]:
        label = "⚠️ НЕМАЄ В ПРАЙСІ — оцініть ціну самі"
    # owner, 17.12: US shipping is always shown together with the price
    b, ship = f.get("bin"), f.get("ship")
    price = money(b + ship) if (b is not None and ship) else money(b)  # owner: one number, shipping included
    lines = [f"{label} · {f.get('spec', '?')} · {price}"]
    if f.get("sc"):  # owner, 28.12: iPhone vs SC wholesale price
        parts = []
        for g in (4, 5):
            c = f["sc"][g]
            t = f"{c[2]:.0f}$ ({c[3]:.0f}%) - {g}/5"
            if f.get("grade") == g:
                t = B0 + t + B1
            parts.append(t)
        n4, n5 = f["sc"][4][4], f["sc"][5][4]
        lines.append(f"Дешевше за SC: {parts[0]} / {parts[1]}, поріг {n4}%" + (f" / {n5}%" if n5 != n4 else ""))
        g = 5 if f.get("grade") == 5 else 4
        c = f["sc"][g]
        # owner, 29.12: two prices, each on its own line
        if f.get("rrc"):
            lines.append(f"{f['rrc'][1 if g == 5 else 0]:.0f}$ РРЦ BigMag")
        lines.append(f"{c[0]:.0f}$ прайс SC" + ("" if c[5] == g else (" (AB)" if c[5] == 4 else " (A/A-)")))
    elif f.get("margin"):
        m4, m5, need = f["margin"]
        sale = f.get("sale")
        if sale:  # owner, 15.12: show the landed cost, the sale price and the margin in % of the sale price
            s4, s5 = sale
            # owner, 17.12: the grade we determined is shown by bold, not by a separate line
            g4 = f"{m4:.0f}$ ({m4 / s4 * 100:.0f}%) - 4/5"
            g5 = f"{m5:.0f}$ ({m5 / s5 * 100:.0f}%) - 5/5"
            if f.get("grade") == 5:
                g5 = B0 + g5 + B1
            elif f.get("grade") == 4:
                g4 = B0 + g4 + B1
            lines.append(f"Маржа: {g4} / {g5}, поріг {need[2] if isinstance(need, tuple) else MIN_MARGIN_PCT}% і ${MIN_MARGIN_USD}")
        else:
            lines.append(f"Маржа: ${m4:.0f} (ст.4) / ${m5:.0f} (ст.5), поріг {need[2] if isinstance(need, tuple) else MIN_MARGIN_PCT}%")
    # owner, 17.12: the AI comment is not shown in the card (its findings still drive the verdict / notes)
    if f.get("price_note"):
        lines.append(f["price_note"])
    if f.get("ram_note"):
        lines.append(f["ram_note"])
    if f.get("battery_note") and ev["verdict"] == "no":  # otherwise it goes into the «Стан» line (owner, 17.12)
        lines.append(f["battery_note"])
    if f.get("glass_note"):
        lines.append(f["glass_note"])
    if f.get("model_note"):
        lines.append(f["model_note"])
    if ev["reject"]:
        lines.append("Причина: " + "; ".join(ev["reject"]))
    batt = []
    if f.get("battery_note"):
        batt.append(f["battery_note"])
    elif f.get("battery") is not None:
        batt.append(f"батарея {f['battery']}%")
    if f.get("cycles") is not None and not f.get("battery_note", "").startswith(f"{f['cycles']} циклів"):
        batt.append(f"{f['cycles']} цикл.")
    if ev["verdict"] != "no":
        if batt:  # grade is bold in the margin line; here only the battery
            b0 = ", ".join(batt)
            lines.append(b0[0].upper() + b0[1:])
        if f.get("charger_note"):  # owner, 18.12
            lines.append(f["charger_note"][0].upper() + f["charger_note"][1:])
        if "seller_name" in f:
            lines.append(seller_line(f))
        else:
            lines.append(f"Продавець: {f.get('seller')}")
        if ev["warn"]:
            if ev["verdict"] != "buy":  # owner, 17.12: no «Примітки» on ✅; ⚠️ keeps its reasons
                lines.append("Ризики: " + "; ".join(ev["warn"]))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# External services
# ---------------------------------------------------------------------------
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_noredir = urllib.request.build_opener(_NoRedirect)


def resolve_item_id(url):
    m = ITEM_RE.search(url)
    if m:
        return m.group(1)
    loc = url
    for _ in range(4):
        req = urllib.request.Request(loc, method="HEAD", headers={"User-Agent": "ebay-relay/2"})
        try:
            with _noredir.open(req, timeout=8) as r:
                loc = r.headers.get("Location") or r.geturl()
        except urllib.error.HTTPError as e:
            loc = e.headers.get("Location")
            if not loc:
                return None
        m = ITEM_RE.search(loc or "")
        if m:
            return m.group(1)
    return None


class Ebay:
    TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
    ITEM_URL = "https://api.ebay.com/buy/browse/v1/item/get_item_by_legacy_id?legacy_item_id={}"

    def __init__(self, client_id, client_secret):
        self.cid, self.secret = client_id, client_secret
        self._tok, self._exp = None, 0
        self.lock = threading.Lock()

    @property
    def configured(self):
        return bool(self.cid and self.secret)

    def token(self):
        with self.lock:
            if self._tok and time.time() < self._exp - 120:
                return self._tok
            basic = base64.b64encode(f"{self.cid}:{self.secret}".encode()).decode()
            data = urllib.parse.urlencode({"grant_type": "client_credentials",
                                           "scope": "https://api.ebay.com/oauth/api_scope"}).encode()
            req = urllib.request.Request(self.TOKEN_URL, data=data, headers={
                "Authorization": "Basic " + basic, "Content-Type": "application/x-www-form-urlencoded"})
            try:
                with urllib.request.urlopen(req, timeout=15) as r:
                    body = json.load(r)
            except urllib.error.HTTPError as e:
                raise ApiError(f"eBay OAuth: HTTP {e.code}") from None
            except urllib.error.URLError as e:
                raise ApiError(f"eBay OAuth: network error: {e.reason}") from None
            self._tok = body["access_token"]
            self._exp = time.time() + int(body.get("expires_in", 7200))
            return self._tok

    def item(self, legacy_id):
        req = urllib.request.Request(self.ITEM_URL.format(legacy_id), headers={
            "Authorization": "Bearer " + self.token(), "X-EBAY-C-MARKETPLACE-ID": "EBAY_US",
            "Accept-Language": "en-US"})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 401:
                self._tok = None
            if e.code == 400:
                grp = self.group(legacy_id)
                if grp:
                    return grp
            raise ApiError(f"eBay getItem {legacy_id}: HTTP {e.code}") from None
        except urllib.error.URLError as e:
            raise ApiError(f"eBay getItem {legacy_id}: network error: {e.reason}") from None

    GROUP_URL = "https://api.ebay.com/buy/browse/v1/item/get_items_by_item_group?item_group_id={}"

    def group(self, legacy_id):
        """Multi-variation listing: return its variations (the caller picks one)."""
        req = urllib.request.Request(self.GROUP_URL.format(legacy_id), headers={
            "Authorization": "Bearer " + self.token(), "X-EBAY-C-MARKETPLACE-ID": "EBAY_US",
            "Accept-Language": "en-US"})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                body = json.load(r)
        except (urllib.error.HTTPError, urllib.error.URLError):
            return None
        items = body.get("items") or []
        if not items:
            return None
        shared = (body.get("commonDescriptions") or [{}])[0].get("description", "")
        for it in items:
            if shared and not it.get("description"):
                it["description"] = shared
        return {"_variations": items}



# ---------------------------------------------------------------------------
# Seller feedback received AS SELLER (owner, 16.12). eBay Browse API gives only the total
# (buyer + seller) feedback; the split comes from the Trading API (GetFeedback / GetUser),
# which needs a user token of the owner's eBay account (EBAY_USER_TOKEN, Auth'n'Auth, ~18 months).
# SELLER_MODE: shadow (default: compute and show, never change the verdict) | on | off.
# ---------------------------------------------------------------------------
SELLER_CHECK_PREFIX = "продавець (відгуки як продавця)"
SELLER_MODE_ON = [False]  # set in main(): True when SELLER_MODE=on
SELLER_CACHE_DAYS = 7


def parse_feedback_xml(xml, now=None):
    """GetFeedback (FeedbackReceivedAsSeller) response -> dict or None on an API error."""
    import xml.etree.ElementTree as ET
    now = now or time.time()
    root = ET.fromstring(xml)
    ns = {"e": "urn:ebay:apis:eBLBaseComponents"}
    ack = root.findtext("e:Ack", default="", namespaces=ns)
    if ack not in ("Success", "Warning"):
        return None
    total = root.findtext("e:PaginationResult/e:TotalNumberOfEntries", default="", namespaces=ns)
    pos = neg_recent = neg_old = recent = 0
    for d in root.findall(".//e:FeedbackDetail", ns):
        ct = d.findtext("e:CommentType", default="", namespaces=ns)
        tm = d.findtext("e:CommentTime", default="", namespaces=ns)
        try:
            ts = datetime.fromisoformat(tm.replace("Z", "+00:00")).timestamp()
        except ValueError:
            ts = now
        if now - ts < 365 * 86400:
            recent += 1
        if ct == "Positive":
            pos += 1
        elif ct == "Negative":  # neutral is ignored, as in eBay's own %
            if now - ts < 365 * 86400:
                neg_recent += 1
            else:
                neg_old += 1
    seen = len(root.findall(".//e:FeedbackDetail", ns))
    n = int(total) if total.isdigit() else seen
    rated = pos + neg_recent + neg_old
    return {"n": max(n, seen), "seen": seen, "neg12": neg_recent, "neg_old": neg_old,
            "pct": (pos / rated * 100) if rated else None, "recent": recent}


def parse_user_xml(xml):
    """GetUser response -> registration timestamp or None."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(xml)
    ns = {"e": "urn:ebay:apis:eBLBaseComponents"}
    reg = root.findtext(".//e:User/e:RegistrationDate", default="", namespaces=ns)
    try:
        return datetime.fromisoformat(reg.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def seller_tier(info, price, total_score, sale=None, now=None):
    """Owner's model, 16.12. Returns (action, note): action ok | warn | hide.
    Owner, 17.12: a suspiciously low price is never hidden — it is ⚠️ (check it, may be a great deal)."""
    action, note = _seller_tier(info, price, total_score, now)
    if sale and price and price < 0.5 * sale:
        note += "; ціна підозріло низька (менше половини ціни, від якої рахується маржа) — перевірити"
        if action == "ok":
            action = "warn"
    return action, note


SELLER_MIN_FB = 5  # owner, 18.12


def _seller_tier(info, price, total_score, now=None):
    """Owner, 18.12: at least 5 feedbacks AS SELLER; then the % of positive among seller feedbacks
    (neutral ignored): 5-19 -> 100%, 20-199 -> >= 98%, 200+ -> >= 95%."""
    n, neg = info["n"], info["neg12"] + info["neg_old"]
    pct = info.get("pct")
    pct = 100.0 if pct is None else pct
    note = f"{n} відгук(ів) як продавець, {pct:.1f}% позитивних" + (f", негативних: {neg}" if neg else "")
    if n < SELLER_MIN_FB:
        return "hide", note + f"; менше {SELLER_MIN_FB} відгуків як продавець"
    need = 100 if n < 20 else 98 if n < 200 else 95
    if pct < need - 1e-9:
        return "hide", note + f"; потрібно ≥ {need}% позитивних як продавець"
    if info.get("recent") == 0:  # owner, 18.12: dormant seller (possible hijacked account) -> ⚠️, not hidden
        return "warn", note + "; давно не продавав (жодного відгуку як продавець за 12 міс.) — перевірити"
    return "ok", note


FB_ROW_RE = re.compile(r"<tr data-feedback-id=.*?</tr>", re.S)
FB_TYPE_RE = re.compile(r"data-test-type=\"?(positive|neutral|negative)")
FB_WHEN_RE = re.compile(r"(More than a year ago|Past year|Past 6 months|Past month)")
FB_VIEW_RE = re.compile(r"\(viewing \d+-(\d+)\)")
FB_SINCE_RE = re.compile(r"Member since:\s*([A-Z][a-z]{2}-\d{2}-\d{2})")


def parse_feedback_html(page):
    """Public feedback profile page (filter RECEIVED_AS_SELLER) -> dict or None if the page is not recognised."""
    if "Feedback profile" not in page or "Received as seller" not in page:
        return None
    pos = neg_recent = neg_old = seen = recent = 0
    for row in FB_ROW_RE.findall(page):
        t = FB_TYPE_RE.search(row)
        w = FB_WHEN_RE.search(row)
        if not t:
            continue
        seen += 1
        if w and w.group(1) != "More than a year ago":
            recent += 1
        if t.group(1) == "positive":
            pos += 1
        elif t.group(1) == "neutral":  # ignored, as in eBay's own %
            continue
        elif w and w.group(1) == "More than a year ago":
            neg_old += 1
        else:
            neg_recent += 1
    v = FB_VIEW_RE.search(page)
    n = max(int(v.group(1)), seen) if v else seen
    rated = pos + neg_recent + neg_old
    m = FB_SINCE_RE.search(page)
    reg = None
    if m:
        try:
            reg = datetime.strptime(m.group(1), "%b-%d-%y").timestamp()
        except ValueError:
            reg = None
    return {"n": n, "seen": seen, "neg12": neg_recent, "neg_old": neg_old,
            "pct": (pos / rated * 100) if rated else None, "reg": reg, "recent": recent}


class SellerCheck:
    """With EBAY_USER_TOKEN: Trading API. Without it: the public feedback page (no key needed)."""
    URL = "https://api.ebay.com/ws/api.dll"
    PAGE = "https://www.ebay.com/fdbk/feedback_profile/{}?filter=feedback_page%3ARECEIVED_AS_SELLER"

    def __init__(self, token, mode="shadow", cache_path=None):
        self.token = token
        self.mode = mode if mode in ("shadow", "on", "off") else "shadow"
        self.cache_path = cache_path
        self.cache = {}
        self.lock = threading.Lock()
        if cache_path:
            try:
                with open(cache_path, encoding="utf-8") as f:
                    self.cache = json.load(f)
            except (OSError, ValueError):
                self.cache = {}

    @property
    def active(self):
        return self.mode != "off"

    @property
    def source(self):
        return "Trading API" if self.token else "public page"

    def _page(self, username):
        req = urllib.request.Request(self.PAGE.format(urllib.parse.quote(username)), headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
                          "Chrome/131.0 Safari/537.36", "Accept-Language": "en-US,en;q=0.9"})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            raise ApiError(f"eBay feedback page: HTTP {e.code}") from None
        except urllib.error.URLError as e:
            raise ApiError(f"eBay feedback page: network error: {e.reason}") from None

    def _call(self, name, body):
        xml = (f'<?xml version="1.0" encoding="utf-8"?><{name}Request xmlns="urn:ebay:apis:eBLBaseComponents">'
               f"<RequesterCredentials><eBayAuthToken>{html.escape(self.token)}</eBayAuthToken></RequesterCredentials>"
               f"{body}</{name}Request>").encode()
        req = urllib.request.Request(self.URL, data=xml, headers={
            "X-EBAY-API-SITEID": "0", "X-EBAY-API-COMPATIBILITY-LEVEL": "1331",
            "X-EBAY-API-CALL-NAME": name, "Content-Type": "text/xml"})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            raise ApiError(f"eBay {name}: HTTP {e.code}") from None
        except urllib.error.URLError as e:
            raise ApiError(f"eBay {name}: network error: {e.reason}") from None

    def info(self, username):
        key = username.lower()
        with self.lock:
            c = self.cache.get(key)
            if c and time.time() - c.get("t", 0) < SELLER_CACHE_DAYS * 86400:
                return c
        if not self.token:
            # eBay may answer the server with a captcha: then pause the page check for 6 h (never try to solve it)
            if time.time() < getattr(self, "_blocked_until", 0):
                raise ApiError("eBay feedback page: paused (captcha)")
            fb = parse_feedback_html(self._page(username))
            if fb is None:
                self._blocked_until = time.time() + 6 * 3600
                raise ApiError("eBay feedback page: not recognised (captcha?) — paused for 6 h")
            return self._store(key, fb)
        u = html.escape(username)
        fb = parse_feedback_xml(self._call(
            "GetFeedback", f"<UserID>{u}</UserID><FeedbackType>FeedbackReceivedAsSeller</FeedbackType>"
                           "<DetailLevel>ReturnAll</DetailLevel>"
                           "<Pagination><EntriesPerPage>200</EntriesPerPage><PageNumber>1</PageNumber></Pagination>"))
        if fb is None:
            raise ApiError("eBay GetFeedback: not Success")
        try:
            fb["reg"] = parse_user_xml(self._call("GetUser", f"<UserID>{u}</UserID>"))
        except Exception:  # noqa: BLE001 - age is optional
            fb["reg"] = None
        try:  # owner, 17.12: buyer-side count and % for the card
            fbb = parse_feedback_xml(self._call(
                "GetFeedback", f"<UserID>{u}</UserID><FeedbackType>FeedbackReceivedAsBuyer</FeedbackType>"
                               "<DetailLevel>ReturnAll</DetailLevel>"
                               "<Pagination><EntriesPerPage>200</EntriesPerPage><PageNumber>1</PageNumber></Pagination>"))
            if fbb:
                fb["bn"], fb["bpct"] = fbb["n"], fbb["pct"]
        except Exception:  # noqa: BLE001 - buyer side is optional (card falls back to total − seller)
            pass
        return self._store(key, fb)

    def _store(self, key, fb):
        fb["t"] = time.time()
        with self.lock:
            self.cache[key] = fb
            if len(self.cache) > 5000:
                old = sorted(self.cache, key=lambda k: self.cache[k].get("t", 0))[:1000]
                for k in old:
                    self.cache.pop(k, None)
            if self.cache_path:
                try:
                    tmp = self.cache_path + ".tmp"
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump(self.cache, f)
                    os.replace(tmp, self.cache_path)
                except OSError as e:
                    log.warning("seller cache not written: %s", e)
        return fb

    def apply(self, ev, item):
        """Add the seller-feedback result to ev. shadow: note + stats only; on: hide / ⚠️."""
        if not self.active or ev.get("verdict") not in ("buy", "check"):
            return ev
        sel = item.get("seller") or {}
        name = sel.get("username")
        if not name:
            return ev
        f = ev["facts"]
        try:
            info = self.info(name)
        except Exception as e:  # noqa: BLE001
            log.warning("seller %s: feedback check failed: %s", name, str(e)[:120])
            f["seller_fb"] = ("err", "відгуки як продавця не перевірено")
            if self.mode == "on":
                ev["warn"] = ev["warn"] + ["відгуки продавця не перевірено"]
                if ev["verdict"] == "buy":
                    ev["verdict"] = "check"
            return ev
        # "suspiciously cheap" is measured against the price the margin uses (MacBook: buyback, iPhone: retail)
        mg, b = f.get("margin"), f.get("bin")
        ref = f["buyback"][0] if f.get("buyback") else ((mg[0] + b * 1.15) if (mg and b) else None)
        action, note = seller_tier(info, b, sel.get("feedbackScore"), sale=ref)
        f["seller_fb"] = (action, note, info["n"], note.split("; ", 1)[1] if "; " in note else "", bool(self.token))
        f["seller_counts"] = {"sn": info["n"], "spct": info.get("pct"), "bn": info.get("bn"), "bpct": info.get("bpct"),
                              "exact": bool(self.token)}
        if self.mode == "on":
            if action == "hide":
                ev["reject"] = ev["reject"] + [f"{SELLER_CHECK_PREFIX}: {note}"]
                ev["verdict"] = "no"
            elif action == "warn":
                ev["warn"] = ev["warn"] + [f"{SELLER_CHECK_PREFIX}: {note}"]
                if ev["verdict"] == "buy":
                    ev["verdict"] = "check"
        return ev


def content_key(item):
    """Seller + normalised title + price: the same listing posted again under another item ID (owner, 19.12)."""
    seller = ((item or {}).get("seller") or {}).get("username")
    title = re.sub(r"\W+", " ", (item or {}).get("title") or "").strip().lower()
    try:
        price = round(float(item["price"]["value"]), 2)
    except (KeyError, TypeError, ValueError):
        price = None
    if not seller or not title or price is None:
        return None
    return f"c|{seller.lower()}|{title}|{price}"


def pick_variation(items, alias):
    """Choose the variation matching the search (storage/RAM), else the cheapest."""
    want = None
    g = re.findall(r"(\d+)\s*(GB|TB)", (alias or "").split("|")[0], re.I)
    if g:
        want = norm_storage("".join(g[-1]))

    def storage(it):
        for a in it.get("localizedAspects") or []:
            if a.get("name", "").lower() in ("storage capacity", "ssd capacity", "hard drive capacity"):
                return norm_storage(a.get("value", ""))
        return None

    def price(it):
        try:
            return float(it["price"]["value"])
        except (KeyError, TypeError, ValueError):
            return 1e9
    cands = [it for it in items if want and storage(it) == want] or items
    return min(cands, key=price)


# ---------------------------------------------------------------------------
# AI check (Anthropic): photos + full description, only for lots that passed rules
# ---------------------------------------------------------------------------
AI_SYSTEM = """Ти перевіряєш оголошення eBay з вживаною технікою Apple (MacBook, iPhone) для перекупника.
Подивись УСІ фото і прочитай опис. Шукай лише реальні проблеми цього конкретного пристрою:
- тріщини/сколи екрана чи заднього скла, смуги, плями, биті пікселі, сліди на покритті екрана;
- вм'ятини, погнутий корпус;
- ЧІТКО ВИДИМІ сколи фарби/покриття на рамці, корпусі, кутах, біля камер — місця, де фарби явно немає або видно оголений метал — ЦЕ ДЕФЕКТ (потрібна заміна корпусу), verdict=defect;
- глибокі подряпини, задири, вибоїни чи потертості з вибитим металом на РАМЦІ (особливо на фото торців: низ із портом, верх, боки) — ЦЕ ДЕФЕКТ (заміна корпусу), verdict=defect; уважно розглянь КОЖНЕ фото торців;
- інша модель на фото — НЕ дефект: не пиши її в defects і не став verdict=defect, лише заповни photo_model / model_match;
- НЕ дефект: «ймовірні» сколи, світлі плями, відблиски, пил, розмиття, тіні — якщо скол не видно чітко, не вигадуй його; сумнів трактуй на користь лота;
- лише дрібні подряпини і легкі потертості без сколів фарби — НЕ дефект (стан 4);
- скріншоти з повідомленнями «Unknown Part», «Unable to verify … genuine Apple part», «Important Display/Camera Message», неоригінальні деталі;
- «Important Battery Message» з текстом «battery's health is significantly degraded» — це НЕ дефект і НЕ неоригінальна деталь, а просто зношена оригінальна батарея: лише вкажи battery_pct (заміну рахує програма); дефектом є тільки «Unable to verify … genuine» / «Unknown Part»;
- екрани блокування iCloud/Activation Lock, MDM / Remote Management; також згадки в описі «Apple Business Account / Apple Business Manager / ABM / DEP / enrolled / managed / supervised / corporate device» — це MDM (locked=true, verdict=defect);
- відсоток здоров'я батареї: зі скріншота (Settings → Battery → Maximum Capacity; на MacBook — System Settings → Battery → Battery Health / System Information → Power) АБО з тексту опису (Battery Health / Battery Life / Maximum Capacity: NN%) — заповни battery_pct; кількість циклів (Cycle Count) — battery_cycles;
- MacBook: чи є на фото зарядний блок / кабель живлення — charger_in_photos.
Ігноруй шкали станів продавця, політики повернення, загальні фрази. Мовчання продавця — не дефект.
Відповідай ЛИШЕ JSON без пояснень:
{"verdict":"ok|defect|unclear","defects":["лише знайдені дефекти, до 3 пунктів, кожен до 12 слів"],"battery_pct":число або null,
"battery_cycles":число або null,"charger_in_photos":true якщо на фото видно зарядний блок або кабель живлення, false якщо ні (для iPhone null),
"unknown_part":true/false,"locked":true/false,"grade":4 або 5 або null,
"screen_scratches":"none|light|heavy" — подряпини на склі ЕКРАНА: heavy = багато подряпин або хоча б одна глибока, помітна на фото; light = поодинокі дрібні; none = не видно (для Mint — null),
"screen_protector":true якщо на екрані наклеєне захисне скло / плівка (видно край, бульбашки, відклеєний кут, виріз), false якщо ні, null якщо не видно; подряпини на захисному склі теж записуй у screen_scratches,"note":"1 речення українською, до 20 слів",
"unlocked":true якщо з назви/опису/скріншота (напр. «Carrier Lock: No SIM restrictions») видно, що iPhone без прив'язки до оператора, false якщо видно прив'язку, null якщо не видно (для MacBook null),
"photo_model":"яку модель видно на ФОТО (напр. «iPhone 15» / «iPhone 15 Pro» / «MacBook Air M2»), за зовнішніми ознаками: кількість камер, форма блоку камер, Dynamic Island / виріз, кнопки, кольори, корпус; або зі скріншота About; null якщо не видно",
"model_match":false ЛИШЕ якщо на фото явно ІНША модель, ніж в очікуваній специфікації (напр. очікується 15 Pro з 3 камерами, а на фото 2 камери = iPhone 15); true якщо збігається; null якщо не можна визначити,
"ram_gb":обсяг оперативної пам'яті MacBook (Memory) зі скріншота About This Mac, числом, або null (для iPhone null),
"spec_ok":true якщо пристрій відповідає очікуваній специфікації (модель, пам'ять, RAM/процесор — з опису чи скріншотів About), false якщо видно іншу, null якщо не видно,
"parts_genuine":true якщо на скріншоті Parts and Service History усі деталі Genuine Apple Part, false якщо Unknown Part, null якщо такого скріншота немає}
grade — ТІЛЬКИ за станом КОРПУСУ (рамка, задня кришка, кути, кришка ноутбука), екран НЕ враховуй: 5 — корпус як новий, без помітних подряпин і потертостей; 4 — на корпусі є помітні сліди використання; null — якщо косметику не оцінював (Mint) або фото не дозволяють.
verdict обирай чітко: ok або defect; unclear — лише якщо фото та опис справді не дають оцінити стан."""


MINT_NOTE = ("УВАГА: продавець заявляє стан Mint / Like New. Власник довіряє цьому: КОСМЕТИКУ НА ФОТО НЕ ОЦІНЮЙ "
             "(сколи, потертості, плями, відблиски — ігноруй, якість фото може бути поганою). З фото бери лише скріншоти "
             "(відсоток батареї, Unknown Part / неоригінальні деталі, блокування) і явні тріщини скла екрана. "
             "Опис читай повністю, як завжди.")
MINT_RE = re.compile(r"\b(mint|like[- ]new)\b", re.IGNORECASE)
NOT_MINT_RE = re.compile(r"\b(fair|poor|acceptable|heavy|moderate|noticeable|significant)\b[^.;\n]{0,15}\b(condition|shape|wear|scratch\w*|scuff\w*)"
                         r"|\bgrade [bcd]\b|see photos? (for|of) (the )?(housing|body|frame|cosmetic)|housing condition|\bchips?\b|chipped",
                         re.IGNORECASE)


def seller_mint(item):
    """Seller states Mint/Like New in the title or the condition notes (not negated)."""
    t = f"{item.get('title', '')}\n{item.get('conditionDescription') or ''}"
    if NOT_MINT_RE.search(t):  # the seller also admits wear: not a Mint lot
        return False
    for m in MINT_RE.finditer(t):
        if not negated(t, m.start()) and not re.search(r"(?i)not\s+(in\s+)?$", t[max(0, m.start() - 12):m.start()]):
            return True
    return False


class AI:
    URL = "https://api.anthropic.com/v1/messages"
    MODELS_URL = "https://api.anthropic.com/v1/models"

    def __init__(self, key, model=""):
        self.key = key
        self.model = model or None

    @property
    def configured(self):
        return bool(self.key)

    def _req(self, url, data=None, timeout=45):
        req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None, headers={
            "x-api-key": self.key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            try:
                msg = (json.load(e).get("error") or {}).get("message", "")[:120]
            except Exception:  # noqa: BLE001
                msg = ""
            raise ApiError(f"AI: HTTP {e.code} {msg}") from None
        except urllib.error.URLError as e:
            raise ApiError(f"AI: network error: {e.reason}") from None

    def pick_model(self):
        if self.model:
            return self.model
        ids = [m.get("id", "") for m in (self._req(self.MODELS_URL, timeout=15).get("data") or [])]
        for pref in ("sonnet", "opus", "haiku"):
            for i in ids:
                if pref in i:
                    self.model = i
                    log.info("AI model: %s", i)
                    return i
        raise ApiError("AI: no model available")

    def check(self, item, mint=False, spec=None):
        urls = []
        img = (item.get("image") or {}).get("imageUrl")
        if img:
            urls.append(img)
        for a in item.get("additionalImages") or []:
            if a.get("imageUrl"):
                urls.append(a["imageUrl"])
        # owner, 14.12: every photo matters (damage was on photo 9 of 13). Up to 16 photos at 800 px cost
        # about the same as 10 photos at 1000 px.
        urls = [re.sub(r"s-l\d+", "s-l800", u) for u in urls]
        if len(urls) > 16:  # sellers usually put settings screenshots last: keep them
            urls = urls[:12] + urls[-4:]
        desc = html_to_text(item.get("description") or "")
        # key lines first: store templates often bury the specs after long boilerplate
        key = [ln.strip() for ln in desc.splitlines()
               if re.search(r"(?i)battery|health|capacity|cycle|unlock|carrier|lock|crack|scratch|chip|dent|part", ln)]
        text = (f"Назва: {item.get('title', '')}\nСтан eBay: {item.get('condition', '')}\n"
                f"Нотатки продавця: {item.get('conditionDescription') or ''}\n"
                + ("Ключові рядки опису:\n" + "\n".join(k[:200] for k in key[:30]) + "\n" if key else "")
                + f"Опис:\n{desc[:8000]}")
        if spec:
            text = f"Очікувана специфікація: {spec}\n" + text
        if mint:
            text = MINT_NOTE + "\n\n" + text
        content = [{"type": "image", "source": {"type": "url", "url": u}} for u in urls]
        content.append({"type": "text", "text": text})
        body = {"model": self.pick_model(), "max_tokens": 2000, "system": AI_SYSTEM,
                "messages": [{"role": "user", "content": content}]}
        try:
            resp = self._req(self.URL, body)
        except ApiError:
            if not urls:
                raise
            body["messages"][0]["content"] = [{"type": "text", "text": text}]  # images unreachable: text only
            resp = self._req(self.URL, body)
            resp["_no_images"] = True
        out = "".join(c.get("text", "") for c in resp.get("content") or [] if c.get("type") == "text")
        m = re.search(r"\{.*\}", out, re.S)
        res = json.loads(m.group(0)) if m else {"verdict": "unclear", "note": out[:120]}
        res["_images"] = 0 if resp.get("_no_images") else len(urls)
        return res


def apply_ai(ev, res, item, alias, prices, rate):
    """Merge the AI result into an evaluation; may re-evaluate with a battery value seen on a screenshot."""
    add = []
    try:
        if res.get("battery_pct") and ev["facts"].get("battery") is None and 40 <= int(res["battery_pct"]) <= 100:
            add.append(f"Battery health {int(res['battery_pct'])}% (AI: зі скріншоту)")
    except (TypeError, ValueError):
        pass
    try:  # owner, 18.12: MacBook cycle count from a screenshot
        if res.get("battery_cycles") and ev["facts"].get("cycles") is None and 0 < int(res["battery_cycles"]) < 3000:
            add.append(f"Cycle count {int(res['battery_cycles'])} cycles (AI: зі скріншоту)")
    except (TypeError, ValueError):
        pass
    if res.get("charger_in_photos") is True and ev["facts"].get("charger_unknown"):
        add.append("Charger included (AI: на фото)")
    # owner, 22.12: MacBook RAM from the About This Mac screenshot beats the item specifics
    ram_fix = None
    try:
        rg = int(res.get("ram_gb") or 0)
        m_ram = re.match(r"MB[AP] .*? (\d+)/", ev["facts"].get("spec") or "")
        if rg in RAM_VALUES and m_ram and int(m_ram.group(1)) != rg:
            ram_fix = rg
    except (TypeError, ValueError):
        pass
    if add or ram_fix:
        item = dict(item)
        if ram_fix:
            item["localizedAspects"] = [a for a in item.get("localizedAspects") or []
                                        if (a.get("name") or "").lower() != "ram size"] + \
                [{"name": "RAM Size", "value": f"{ram_fix} GB"}]
            item["title"] = re.sub(r"\b\d{1,3}\s*GB\s*(?:of\s*)?(?:unified\s*)?(?:RAM|memory)\b", "", item.get("title") or "",
                                   flags=re.I)
        item["description"] = (item.get("description") or "") + "".join("<br>" + a for a in add)
        ev2 = evaluate(item, alias, prices, rate)
        ev2["item_id"] = ev.get("item_id")
        if ram_fix:
            ev2["facts"]["ram_note"] = f"RAM {ram_fix}GB — зі скріншота About (у характеристиках eBay інше)"
            ev2["warn"] = [w for w in ev2["warn"] if not w.startswith(("RAM не вказано", "розбіжність з пошуком: RAM"))]
        ev = ev2
    defects = [d for d in (res.get("defects") or []) if d]
    if res.get("unknown_part"):
        defects.append("неоригінальна деталь / Unknown Part на фото")
    if res.get("locked"):
        defects.append("блокування iCloud/MDM на фото")
    line = "AI: "
    hard = res.get("verdict") == "defect" or res.get("unknown_part") or res.get("locked")
    if hard:
        ev["reject"] = ev["reject"] + ["AI: " + "; ".join(defects or [res.get("note") or "дефект"])[:200]]
        ev["verdict"] = "no"
        line += "дефект — " + "; ".join(defects or [res.get("note") or ""])[:200]
    elif res.get("verdict") == "unclear":
        if ev["verdict"] == "buy":
            ev["verdict"] = "check"
        ev["warn"] = ev["warn"] + ["AI: " + (res.get("note") or "фото нечіткі")[:120]]
        line += "неоднозначно — " + (res.get("note") or "")[:150]
    else:  # verdict ok: minor cosmetic remarks are informational only
        line += (res.get("note") or "видимих дефектів не знайдено")[:150]
        if defects:
            line += " (дрібниці: " + "; ".join(defects)[:120] + ")"
    if res.get("_images") == 0:
        line += " (фото недоступні, лише опис)"
    ev["facts"]["ai"] = line
    # owner, 14.12: many / deep scratches on an iPhone screen → front glass replacement is added to the cost
    # owner, 15.12: a scratched screen protector → count the front glass too (the screen under it is not visible)
    protector = bool(res.get("screen_protector")) and res.get("screen_scratches") in ("light", "heavy")
    if not hard and (res.get("screen_scratches") == "heavy" or protector) and not ev["facts"].get("sc") \
            and (ev["facts"].get("spec") or "").startswith("iPhone"):
        model = iphone_model(alias) or iphone_model((item or {}).get("title", ""))
        g_uah = IPHONE_GLASS_UAH.get(model)  # the grade (4/5) still depends on the housing only
        if not g_uah or not rate:
            ev["reject"] = ev["reject"] + ["AI: глибокі / численні подряпини екрана, заміна скла для моделі не робиться"]
            ev["verdict"] = "no"
        elif ev["facts"].get("margin"):
            g = g_uah / rate
            m4, m5, need = ev["facts"]["margin"]
            ev["facts"]["margin"] = (m4 - g, m5 - g, need)
            what = "подряпане захисне скло (екран під ним не видно)" if protector and res.get("screen_scratches") != "heavy" \
                else "подряпини екрана"
            ev["facts"]["glass_note"] = f"{what} → заміна скла {g_uah} грн (~${g:.0f}) врахована"
            ev["reject"] = [r for r in ev["reject"] if not r.startswith("маржа")]
            g5 = ev["facts"].get("grade") == 5
            use = (m5 if g5 else m4) - g
            if need and use < need_at(need, g5):
                ev["reject"] = ev["reject"] + [margin_reject(use, need, ev["facts"]["sale"], g5, " (з заміною скла екрана)")]
                ev["verdict"] = "no"
    # owner, 14.12: another model on the photos is not a reject. Better model → note only;
    # worse / unclear model → ⚠️ ПЕРЕВІРИТИ (only matters if the lot passes the margin, else it stays ❌/hidden)
    if not hard and res.get("model_match") is False:
        seen = res.get("photo_model") or "?"
        listed = iphone_model(alias) or iphone_model((item or {}).get("title", ""))
        cmp = iphone_compare(iphone_model(seen), listed)
        if cmp > 0:
            ev["facts"]["model_note"] = f"на фото краща модель: {seen}"
        else:
            ev["facts"]["model_note"] = f"на фото {'гірша' if cmp < 0 else 'інша'} модель: {seen}"
            ev["warn"] = ev["warn"] + [f"на фото {'гірша' if cmp < 0 else 'інша'} модель ({seen}) — перевірити"]
            if ev["verdict"] == "buy":
                ev["verdict"] = "check"
    # grade from the photos: margin passes only in grade 5 and the AI sees a clean grade-5 device
    if not hard and res.get("verdict") == "ok" and res.get("grade") == 5 and ev["facts"].get("grade") == 4 \
            and ev["facts"].get("margin"):
        m4, m5, need = ev["facts"]["margin"]
        if need is not None and m5 >= need_at(need, True):
            ev["facts"]["grade"] = 5
            ev["facts"]["grade_ai"] = True
            ev["reject"] = [r for r in ev["reject"] if not r.startswith("маржа")]
            ev["warn"] = [w for w in ev["warn"] if w != "є сліди використання (стан 4)"]
            if not ev["reject"]:
                ev["verdict"] = "buy"  # resolve_open settles the final verdict
    if ev["verdict"] != "no":
        resolve_open(ev, res)
    return ev


DESC_WARNS = ("продається AS-IS", "продавець просить читати опис", "опис шаблонний — стан не описано")


def resolve_open(ev, res):
    """Let the AI answer the open questions (⚠️) so the lot gets a clear ✅ or ❌."""
    keep, rej = [], list(ev["reject"])
    for w in ev["warn"]:
        if w == "Unlocked не підтверджено":
            if res.get("unlocked") is True:
                continue
            rej.append("Unlocked не підтверджено (AI теж не бачить)" if res.get("unlocked") is None
                       else "AI: на фото/в описі видно прив'язку до оператора")
            continue
        if w.startswith("розбіжність з пошуком") or w.startswith("RAM не вказано"):
            if res.get("spec_ok") is True:
                continue
            if res.get("spec_ok") is False:
                rej.append("AI: специфікація не збігається з пошуком")
                continue
        if w.startswith("заміна деталі (Apple?)"):
            if res.get("parts_genuine") is True:
                continue
            if res.get("parts_genuine") is False:
                rej.append("AI: Unknown Part у Parts and Service History")
                continue
        if w in DESC_WARNS and res.get("verdict") == "ok":
            continue  # AI read the description and photos: nothing wrong
        keep.append(w)
    ev["warn"], ev["reject"] = keep, rej
    soft = [w for w in keep if w not in INFO_ONLY]
    ev["verdict"] = "no" if rej else ("check" if soft else "buy")


class Rate:
    """UAH per USD: Minfin auction 'sell' average, cached 1 h; env fallback."""
    URL = "https://minfin.com.ua/ua/currency/auction/usd/buy/all/"

    def __init__(self, fallback):
        self.fallback = fallback
        self.value, self.ts, self.src = fallback, 0, "fallback"

    def get(self):
        if time.time() - self.ts < 3600:
            return self.value
        self.ts = time.time()
        try:
            req = urllib.request.Request(self.URL, headers={"User-Agent": "Mozilla/5.0 ebay-relay/2"})
            with urllib.request.urlopen(req, timeout=10) as r:
                page = r.read().decode("utf-8", "ignore")
            text = html_to_text(page)
            m = re.search(r"[Пп]родаж\D{0,40}?(\d{2}[.,]\d{2})", text)
            if m:
                v = float(m.group(1).replace(",", "."))
                if 30 < v < 80:
                    self.value, self.src = v, "minfin"
                    log.info("USD rate %.2f (minfin)", v)
                    return v
            log.warning("minfin rate not found, using fallback %.2f", self.fallback)
        except Exception as e:  # noqa: BLE001
            log.warning("minfin rate error (%s), using fallback %.2f", type(e).__name__, self.fallback)
        self.value, self.src = self.fallback, "fallback"
        return self.value



class SCPrices:
    """Owner, 28.12: SC wholesale iPhone prices from the owner's sheet (Apps Script JSON, SC_PRICES_URL with a token).
    Refreshed every 6 h; the last good copy is kept on disk and used if the sheet cannot be read."""

    def __init__(self, url, cache_path=None, every=6 * 3600):
        self.url, self.cache_path, self.every = url, cache_path, every
        self.data, self.ts = None, 0
        if cache_path:
            try:
                with open(cache_path, encoding="utf-8") as f:
                    self.data = parse_sc(json.load(f))
            except (OSError, ValueError):
                pass

    def get(self):
        if self.url and time.time() - self.ts >= self.every:
            self.ts = time.time()
            try:
                req = urllib.request.Request(self.url, headers={"User-Agent": "ebay-relay/2"})
                with urllib.request.urlopen(req, timeout=20) as r:
                    raw = json.load(r)
                parsed = parse_sc(raw)
                if len(parsed["p"]) >= 10:
                    self.data = parsed
                    log.info("SC prices: %d iPhone positions, list date %s", len(parsed["p"]), parsed.get("date"))
                    if self.cache_path:
                        tmp = self.cache_path + ".tmp"
                        with open(tmp, "w", encoding="utf-8") as f:
                            json.dump(raw, f)
                        os.replace(tmp, self.cache_path)
                else:
                    log.warning("SC prices: answer has only %d positions, keeping the previous list", len(parsed["p"]))
            except Exception as e:  # noqa: BLE001  (the URL holds a token: never log it)
                log.warning("SC prices not loaded (%s), keeping the previous list", type(e).__name__)
        return self.data


# ---------------------------------------------------------------------------
# Daily statistics (owner, 13.12): how many lots were found and how many pass
# ---------------------------------------------------------------------------
KYIV = ZoneInfo("Europe/Kyiv")


# rejects that are not posted to the channel at all (owner: margin 13.12, for parts 14.12)
HIDDEN_REJECTS = ("маржа", "стан: for parts", "не працює / на запчастини", "продавець (відгуки як продавця)")


def reject_kind(r):
    if r.startswith("маржа"):
        return "маржа"
    if r.startswith(("стан: for parts", "не працює / на запчастини")):
        return "на запчастини / не працює"
    if r.startswith("вже недоступний"):
        return "вже продано / недоступний"
    if r.startswith("AI"):
        return "дефект на фото / в описі (AI)"
    if r.startswith(("батарея", "проблема батареї")):
        return "батарея"
    if "блокування" in r or "Unlocked" in r or "оператор" in r or "MDM" in r:
        return "блокування / оператор"
    if r.startswith("продавець (відгуки"):
        return "продавець: відгуки як продавця"
    if "продавець" in r:
        return "продавець"
    return "дефект за описом"


class Stats:
    """Appends one JSON line per checked lot; sends a daily summary for the previous Kyiv day."""

    def __init__(self, path, hour=9):
        self.path, self.hour = path, hour
        self.sent_for = None
        self.week_sent_for = None
        for attr, ext in (("sent_for", ".sent"), ("week_sent_for", ".week.sent")):
            try:
                with open(path + ext, encoding="utf-8") as f:
                    setattr(self, attr, f.read().strip() or None)
            except OSError:
                pass

    def record(self, ev, hidden=False):
        if not self.path:
            return
        f = ev.get("facts") or {}
        spec = f.get("spec") or ""
        cat = "iphone" if spec.startswith("iPhone") else ("macbook" if spec.startswith(("MBA", "MBP")) else "other")
        m = f.get("margin")
        rec = {"ts": time.time(), "id": ev.get("item_id") or f"na-{time.time()}", "cat": cat, "v": ev.get("verdict"),
               "price": f.get("bin"), "ai": bool(f.get("ai")),
               "margin": (m[1] if f.get("grade") == 5 else m[0]) if m else None,
               "why": sorted({reject_kind(r) for r in ev.get("reject") or []}), "hidden": hidden,
               "sfb": (f.get("seller_fb") or [None])[0], "sc": bool(f.get("sc"))}
        try:
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError as e:
            log.warning("stats not written: %s", e)

    def due(self):
        now = datetime.now(KYIV)
        day = (now - timedelta(days=1)).date().isoformat()
        return day if now.hour >= self.hour and self.sent_for != day else None

    def mark_sent(self, day):
        self.sent_for = day
        try:
            with open(self.path + ".sent", "w", encoding="utf-8") as f:
                f.write(day)
        except OSError:
            pass

    def week_due(self):
        """Owner, 19.12: on Monday (from STATS_HOUR) a summary of the previous Monday–Sunday."""
        now = datetime.now(KYIV)
        if now.weekday() != 0 or now.hour < self.hour:
            return None
        monday = (now - timedelta(days=7)).date().isoformat()
        return monday if self.week_sent_for != monday else None

    def mark_week_sent(self, monday):
        self.week_sent_for = monday
        try:
            with open(self.path + ".week.sent", "w", encoding="utf-8") as f:
                f.write(monday)
        except OSError:
            pass

    def summary(self, day, days=1):
        start = datetime.fromisoformat(day).replace(tzinfo=KYIV).timestamp()
        end = start + 86400 * days
        recs, seen = [], set()
        try:
            with open(self.path, encoding="utf-8") as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if start <= r.get("ts", 0) < end and (r.get("id"), r.get("v")) not in seen:
                        seen.add((r.get("id"), r.get("v")))
                        recs.append(r)
        except OSError:
            pass
        d = datetime.fromisoformat(day)
        if days == 1:
            lines = [f"📊 Статистика за {d:%d.%m.%Y} (Київ)"]
        else:
            lines = [f"📅 Підсумок тижня {d:%d.%m}–{d + timedelta(days=days - 1):%d.%m.%Y} (Київ)"]
        if not recs:
            return "\n".join(lines + ["Лотів не було або статистика ще не збиралася."])
        names = {"iphone": "iPhone", "macbook": "MacBook", "other": "Інше"}

        def avg(xs):
            xs = [x for x in xs if x is not None]
            return f"${sum(xs) / len(xs):.0f}" if xs else "—"

        tot = {k: sum(1 for r in recs if r["v"] == k) for k in ("buy", "check", "no", "na")}
        lines.append(f"Знайдено UBF і перевірено: {len(recs)}")
        lines.append(f"✅ підходять: {tot['buy']} · ⚠️ перевірити: {tot['check']} · ❌ ні: {tot['no']}"
                     + (f" · ⚪ без перевірки: {tot['na']}" if tot["na"] else ""))
        if days > 1:  # weekly: suitable lots per day
            wd = ("пн", "вт", "ср", "чт", "пт", "сб", "нд")
            per = []
            for i in range(days):
                a, b = start + 86400 * i, start + 86400 * (i + 1)
                n = sum(1 for r in recs if r["v"] == "buy" and a <= r.get("ts", 0) < b)
                per.append(f"{wd[(d + timedelta(days=i)).weekday()]} {n}")
            lines.append("✅ по днях: " + " · ".join(per))
        for cat in ("iphone", "macbook", "other"):
            rs = [r for r in recs if r["cat"] == cat and r["v"] != "na"]
            if not rs:
                continue
            ok = [r for r in rs if r["v"] == "buy"]
            lines.append("")
            lines.append(f"{names[cat]}: {len(rs)} → ✅ {len(ok)}, ⚠️ {sum(1 for r in rs if r['v'] == 'check')}, "
                         f"❌ {sum(1 for r in rs if r['v'] == 'no')}")
            if ok:  # owner, 19.12: only the average margin of the suitable (✅) lots
                okm = [r for r in ok if not r.get("sc")]
                oks = [r for r in ok if r.get("sc")]
                if okm:
                    lines.append(f"  середня маржа ✅: {avg(r['margin'] for r in okm)}")
                if oks:  # owner, 28.12: iPhone vs SC
                    lines.append(f"  середня вигода проти SC ✅: {avg(r['margin'] for r in oks)}")
        why = {}
        for r in recs:
            if r["v"] == "no":
                for w in r.get("why") or ["інше"]:
                    why[w] = why.get(w, 0) + 1
        if why:
            lines.append("")
            lines.append("Причини ❌ (лот може мати кілька):")
            for w, n in sorted(why.items(), key=lambda x: -x[1]):
                lines.append(f"  {w}: {n}")
        sf = [r.get("sfb") for r in recs if r.get("sfb")]
        if sf:
            lines.append("")
            lines.append(f"Відгуки як продавець{'' if SELLER_MODE_ON[0] else ' (тест, нічого не приховано)'}: "
                         f"перевірено {len(sf)} · ✅ {sf.count('ok')} · ⚠️ {sf.count('warn')} · "
                         f"{'приховано' if SELLER_MODE_ON[0] else 'приховало б'} {sf.count('hide')}"
                         + (f" · не перевірено {sf.count('err')}" if sf.count("err") else ""))
        hidden = sum(1 for r in recs if r.get("hidden"))
        lines.append("")
        lines.append(f"Не показано в каналі (усі ❌): {hidden} · перевірок AI: {sum(1 for r in recs if r.get('ai'))}")
        return "\n".join(lines)

# ---------------------------------------------------------------------------
# Relay
# ---------------------------------------------------------------------------
class Relay:
    def __init__(self, token, source_chat, target_chat, source_bot_id=None,
                 ebay=None, prices=None, rate=None, reject_mode="short", ai=None):
        self.token = token
        self.source_chat = str(source_chat) if source_chat else None
        self.target_chat = target_chat or None
        self.source_bot_id = str(source_bot_id) if source_bot_id else None
        self.ebay = ebay
        self.prices = prices or {}
        self.rate = rate
        self.reject_mode = reject_mode
        self.ai = ai
        self.seen = {}
        self.stats = None
        self.seller = None  # SellerCheck (feedback received as seller)
        self.sc = None  # SCPrices (owner, 28.12)

    def call(self, method, params=None, timeout=70):
        url = API.format(token=self.token, method=method)
        data = json.dumps(params or {}).encode()
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = json.load(r)
        except urllib.error.HTTPError as e:
            try:
                body = json.load(e)
            except Exception:
                raise ApiError(f"{method}: HTTP {e.code}") from None
        except urllib.error.URLError as e:
            raise ApiError(f"{method}: network error: {e.reason}") from None
        if not body.get("ok"):
            params_ = body.get("parameters") or {}
            raise ApiError(f"{method}: {body.get('description')}", params_.get("retry_after"))
        return body["result"]

    def call_retry(self, method, params, attempts=5):
        for i in range(attempts):
            try:
                return self.call(method, params, timeout=30)
            except ApiError as e:
                if i == attempts - 1:
                    raise
                wait = e.retry_after or min(2 ** i, 30)
                log.warning("%s - retry in %ss", e, wait)
                time.sleep(wait)

    # --- checking -----------------------------------------------------------
    @staticmethod
    def markup_urls(msg):
        out = []
        for row in ((msg.get("reply_markup") or {}).get("inline_keyboard") or []):
            for btn in row or []:
                if isinstance(btn, dict) and btn.get("url"):
                    out.append(btn["url"])
        return out

    @staticmethod
    def links(text, entities, extra=None):
        urls = list(extra or [])
        for e in entities or []:
            if e.get("type") == "text_link" and e.get("url"):
                urls.append(e["url"])
        urls += UBF_RE.findall(text or "") + [m.group(0) for m in re.finditer(r"https?://\S*ebay\.com/itm/\S+", text or "")]
        out = []
        for u in urls:
            if (UBF_RE.match(u) or ITEM_RE.search(u)) and u not in out:
                out.append(u)
        return out

    @staticmethod
    def alias_of(text):
        for line in (text or "").splitlines():
            if "C4 review" in line or re.search(r"macbook|ipad|iphone|watch|airpods", line, re.I):
                return re.sub(r"^\W+", "", line).strip()
        return ""

    def check(self, text, entities, extra_urls=None):
        """Return list of evaluation dicts (one per listing found in the message)."""
        results = []
        urls = self.links(text, entities, extra_urls)
        alias = self.alias_of(text)
        if not urls:
            hosts = sorted({urllib.parse.urlparse(u).netloc + urllib.parse.urlparse(u).path[:4] for u in
                            [e.get("url", "") for e in entities or []] + list(extra_urls or []) if u})
            log.warning("no listing link found; entity types=%s; links=%s",
                        sorted({e.get("type") for e in entities or []}), hosts)
            return results
        if not (self.ebay and self.ebay.configured):
            return [{"verdict": "na", "error": "ключі eBay API не налаштовані"}]
        rate = self.rate.get() if self.rate else None
        if self.sc:  # owner, 28.12: iPhone is compared with the SC price list
            scd = self.sc.get()
            if scd:
                self.prices["_sc"] = scd
        now = time.time()
        self.seen = {k: v for k, v in self.seen.items() if now - v < 86400}
        for u in urls[:5]:
            t0 = time.time()
            try:
                iid = resolve_item_id(u)
                if not iid:
                    results.append({"verdict": "na", "error": "не вдалося отримати eBay ID"})
                    continue
                if iid in self.seen:
                    log.info("item %s: duplicate within 24h, skipped", iid)
                    results.append({"verdict": "dup", "item_id": iid})
                    continue
                self.seen[iid] = now
                item = self.ebay.item(iid)
                if "_variations" in item:
                    item = pick_variation(item["_variations"], alias)
                # owner, 19.12: the same lot listed again under a new item ID (same seller, title and price) -> skip
                ck = content_key(item)
                if ck and ck in self.seen:
                    log.info("item %s: same seller / title / price as a lot within 24h, skipped", iid)
                    results.append({"verdict": "dup", "item_id": iid})
                    continue
                if ck:
                    self.seen[ck] = now
                ev = evaluate(item, alias, self.prices, rate)
                ev["item_id"] = iid
                if self.seller:
                    ev = self.seller.apply(ev, item)
                # iPhone with unknown battery rejected only because of the assumed replacement / margin:
                # the AI may find the battery % on a screenshot and rescue it
                # owner, 18.12: also a MacBook whose unknown battery / unmentioned charger was counted
                rescuable = (ev["verdict"] == "no" and ev["facts"].get("battery") is None
                             and "battery_note" in ev["facts"] or any(r.startswith("батарея невідома") for r in ev["reject"])
                             or bool(ev["facts"].get("charger_unknown"))) \
                    and ev["verdict"] == "no" and all(r.startswith(("маржа", "батарея невідома")) for r in ev["reject"])
                mg = ev["facts"].get("margin")
                grade_rescue = (ev["verdict"] == "no" and ev["facts"].get("grade") == 4 and mg and (mg[2] is not None or ev["facts"].get("sc"))
                                and mg[1] >= need_at(mg[2], True) and all(r.startswith("маржа") for r in ev["reject"]))
                rescuable = rescuable or grade_rescue
                if self.ai and self.ai.configured and (ev["verdict"] in ("buy", "check") or rescuable):
                    t1 = time.time()
                    try:
                        mint = seller_mint(item)
                        res = self.ai.check(item, mint=mint, spec=ev["facts"].get("spec"))
                        if mint:
                            res["note"] = ("Mint зі слів продавця — косметику на фото не оцінено. " + (res.get("note") or "")).strip()
                        ev0 = copy.deepcopy(ev)
                        ev = apply_ai(ev, res, item, alias, self.prices, rate)
                        if ev0["verdict"] == "no" and ev["verdict"] == "no":
                            # AI was asked only to rescue a margin reject and could not: keep the margin reason only
                            ev = ev0
                            ev["facts"]["ai"] = ("AI: відсотка батареї не знайдено ні в описі, ні на фото"
                                                 if ev["facts"].get("battery") is None and "battery_note" in ev["facts"]
                                                 else "AI: за фото не стан 5 — маржа для стану 4 не проходить")
                        self.ai_alert(None)
                        log.info("item %s: AI %s in %.1fs (%s img): %s", iid, res.get("verdict"), time.time() - t1,
                                 res.get("_images"), (res.get("note") or "")[:100])
                    except Exception as e:  # noqa: BLE001
                        log.warning("item %s: AI failed: %s", iid, str(e)[:150])
                        self.ai_alert(str(e))
                        ev["facts"]["ai"] = "AI: перевірка недоступна"
                        if ev["verdict"] == "buy":
                            ev["verdict"] = "check"
                        ev["warn"] = ev["warn"] + ["AI недоступний — фото не перевірено"]
                if self.seller and ev["verdict"] in ("buy", "check") and "seller_fb" not in ev["facts"]:
                    ev = self.seller.apply(ev, item)  # lot rescued by the AI after the first seller pass
                log.info("item %s: %s in %.1fs; reject=%s; warn=%s", iid, ev["verdict"], time.time() - t0,
                         ev["reject"], ev["warn"])
                results.append(ev)
            except ApiError as e:
                log.warning("check failed: %s", e)
                results.append({"verdict": "na", "error": str(e).split(":")[0]})
            except Exception as e:  # noqa: BLE001
                log.warning("check failed: %s", type(e).__name__)
                results.append({"verdict": "na", "error": "помилка перевірки"})
        return results

    AI_ALERTS = (("credit balance", "⚠️ AI: закінчився баланс Anthropic — поповніть (console.anthropic.com → Billing). "
                                    "Поки що лоти йдуть без перевірки фото (⚠️ «AI недоступний»)."),
                 ("HTTP 401", "⚠️ AI: ключ Anthropic недійсний (HTTP 401) — перевірте ANTHROPIC_API_KEY на сервері. "
                              "Поки що лоти йдуть без перевірки фото."))

    def ai_alert(self, err):
        """Owner, 17.12: tell the channel once when the AI stops because of the balance / key; once again when it is back."""
        if err is None:
            if getattr(self, "_ai_down", None):
                self._ai_down = None
                self._notify("✅ AI знову працює — фото перевіряються.")
            return
        for needle, text in self.AI_ALERTS:
            if needle in err and getattr(self, "_ai_down", None) != needle:
                self._ai_down = needle
                self._notify(text)

    def _notify(self, text):
        if not self.target_chat:
            return
        try:
            self.call_retry("sendMessage", {"chat_id": self.target_chat, "text": text})
        except Exception as e:  # noqa: BLE001
            log.warning("alert not sent: %s", str(e)[:100])

    def summary(self, results):
        parts = []
        for ev in results:
            if ev["verdict"] == "na":
                parts.append(f"{VERDICT_LABEL['na']} ({ev.get('error')})")
            else:
                parts.append(render(ev))
        return "\n\n".join(parts)

    # --- building messages --------------------------------------------------
    def build(self, msg):
        """Return list of (method, params) to send for a source message (may be empty)."""
        is_photo = "photo" in msg
        if "text" in msg:
            text, ents, _ = strip_header(msg["text"], msg.get("entities"))
        elif is_photo:
            text, ents, _ = strip_header(msg.get("caption", ""), msg.get("caption_entities"))
        else:
            return [("copyMessage", {"chat_id": self.target_chat, "from_chat_id": msg["chat"]["id"],
                                     "message_id": msg["message_id"]})]

        results = self.check(text, ents, self.markup_urls(msg))
        self._last_results = list(results)
        if is_photo and not results:
            # owner, 17.12: uBuyFirst may send the photo as a separate message (no caption, no link) right after
            # the lot text. Relay it only if that lot was shown; never post a bare photo for a hidden lot.
            prev_t, prev_shown = getattr(self, "_last_lot", (0, False))
            if not (prev_shown and time.time() - prev_t < 120):
                log.info("message %s: photo without a listing link skipped (lot hidden or unknown)", msg.get("message_id"))
                return []
        elif results:
            self._last_lot = (time.time(), False)
        if results and all(r["verdict"] == "dup" for r in results):
            return []
        results = [r for r in results if r["verdict"] != "dup"]
        verdicts = {r["verdict"] for r in results}
        if results and verdicts == {"no"}:
            if self.reject_mode == "hide":
                return []
            # owner, 13.12: lots that fail the margin or are for parts are not shown at all
            shown = []  # owner, 17.12: lots we would not buy (❌) are not shown at all
            for ev in results:
                ev["_hidden"] = ev not in shown
            results = shown
            if not results:
                log.info("message %s: margin / for-parts reject(s) hidden", msg.get("message_id"))
                return []
            if self.reject_mode == "short":
                lines = []
                for ev in results:
                    lines.append(f"❌ {ev['facts'].get('spec', '?')} · {money(ev['facts'].get('bin'))} — "
                                 + "; ".join(ev["reject"])[:300])
                link = results[0].get("url") or ""
                return [("sendMessage", {"chat_id": self.target_chat, "text": "\n".join(lines) + ("\n" + link if link else ""),
                                         "link_preview_options": {"is_disabled": True}})]

        if results:
            self._last_lot = (time.time(), True)
        if results:
            # owner, 17.12: below the separator only the eBay link
            url = next((r.get("url") for r in results if r.get("url")), None)
            if url:
                text = "🔗 View on eBay"
                ents = [{"type": "text_link", "offset": 3, "length": 12, "url": url}]
            else:
                text, ents = slim_ubf(text, ents, link_only=True)
        text, ents = no_ubf(text, ents)  # owner, 26.12: nothing named uBuyFirst / no its links in the channel
        prefix = (self.summary(results) + "\n━━━━━━━━━━\n") if results else ""
        prefix, bold = take_bold(prefix)
        body = prefix + (text or "")
        ents = shift_entities(ents, u16len(prefix))
        if prefix:
            ents = [{"type": "bold", "offset": 0, "length": u16len(prefix.split("\n")[0])}] + bold + ents
        kb = [[{"text": b["text"], "url": b["url"]} for b in row if isinstance(b, dict) and b.get("url")]
              for row in ((msg.get("reply_markup") or {}).get("inline_keyboard") or [])]
        kb = [[b for b in r if re.search(r"(^|\.)ebay\.[a-z.]+/", b["url"].split("://")[-1], re.I)] for r in kb]
        kb = [r for r in kb if r]  # owner, 26.12: only eBay buttons, no UBF links
        if is_photo:
            body, ents = clip(body, ents, 1024)
            p = {"chat_id": self.target_chat, "photo": msg["photo"][-1]["file_id"]}
            if kb:
                p["reply_markup"] = {"inline_keyboard": kb}
            if body:
                p["caption"] = body
            if ents:
                p["caption_entities"] = ents
            return [("sendPhoto", p)]
        body, ents = clip(body, ents, 4096)
        p = {"chat_id": self.target_chat, "text": body}
        if kb:
            p["reply_markup"] = {"inline_keyboard": kb}
        if ents:
            p["entities"] = ents
        if msg.get("link_preview_options"):
            p["link_preview_options"] = msg["link_preview_options"]
        return [("sendMessage", p)]

    def build_and_record(self, msg):
        self._last_results = []
        out = self.build(msg)
        for ev in getattr(self, "_last_results", []):
            if self.stats and ev.get("verdict") not in ("dup",):
                if ev.get("verdict") == "na":
                    self.stats.record({"verdict": "na", "facts": {}, "reject": []})
                else:
                    self.stats.record(ev, hidden=ev.get("_hidden", False))
        self._last_results = []
        return out

    def handle(self, upd):
        if "my_chat_member" in upd:
            c = upd["my_chat_member"]["chat"]
            log.info("bot status in chat id=%s type=%s title=%r: %s", c["id"], c.get("type"), c.get("title"),
                     upd["my_chat_member"]["new_chat_member"]["status"])
            return
        msg = upd.get("message") or upd.get("channel_post")
        if not msg:
            return
        chat = msg["chat"]
        sender = (msg.get("from") or {}).get("id")
        if not (self.source_chat and self.target_chat):
            log.info("discovery: chat id=%s type=%s title=%r from=%s", chat["id"], chat.get("type"),
                     chat.get("title"), sender)
            return
        if str(chat["id"]) != self.source_chat:
            return
        if self.source_bot_id and str(sender) != self.source_bot_id:
            return
        for method, params in self.build_and_record(msg):
            try:
                self.call_retry(method, params)
                log.info("relayed message %s via %s", msg["message_id"], method)
            except ApiError as e:
                log.error("failed to relay message %s: %s", msg["message_id"], e)
                # never lose an alert: fall back to plain copy
                try:
                    self.call_retry("copyMessage", {"chat_id": self.target_chat, "from_chat_id": chat["id"],
                                                    "message_id": msg["message_id"]})
                except ApiError as e2:
                    log.error("fallback copy failed for %s: %s", msg["message_id"], e2)

    def run(self):
        me = self.call("getMe", timeout=30)
        log.info("started v2 as @%s; source=%s target=%s; ebay api=%s; ai=%s; prices=%d; reject_mode=%s%s",
                 me.get("username"), self.source_chat, self.target_chat,
                 "on" if (self.ebay and self.ebay.configured) else "OFF",
                 "on" if (self.ai and self.ai.configured) else "OFF", len(self.prices), self.reject_mode,
                 "" if (self.source_chat and self.target_chat) else " (DISCOVERY MODE)")
        offset = None
        while True:
            try:
                params = {"timeout": 50, "allowed_updates": ["message", "channel_post", "my_chat_member"]}
                if offset is not None:
                    params["offset"] = offset
                updates = self.call("getUpdates", params)
            except ApiError as e:
                log.warning("%s - retry in 5s", e)
                time.sleep(5)
                continue
            if self.stats and self.target_chat:
                day = self.stats.due()
                if day:
                    try:
                        self.call_retry("sendMessage", {"chat_id": self.target_chat, "text": self.stats.summary(day)})
                        log.info("daily stats for %s sent", day)
                    except ApiError as e:
                        log.error("daily stats not sent: %s", e)
                    self.stats.mark_sent(day)
                week = self.stats.week_due()
                if week:
                    try:
                        self.call_retry("sendMessage", {"chat_id": self.target_chat,
                                                        "text": self.stats.summary(week, days=7)})
                        log.info("weekly stats for %s sent", week)
                    except ApiError as e:
                        log.error("weekly stats not sent: %s", e)
                    self.stats.mark_week_sent(week)
            for upd in updates:
                offset = upd["update_id"] + 1
                try:
                    self.handle(upd)
                except Exception as e:  # noqa: BLE001
                    log.error("error handling update %s: %s", upd.get("update_id"), type(e).__name__)


def load_prices(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return {k: v for k, v in data.items() if not k.startswith("_")}
    except Exception as e:  # noqa: BLE001
        log.warning("price table not loaded (%s)", type(e).__name__)
        return {}


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    token = os.environ.get("BOT_TOKEN", "").strip()
    if not TOKEN_RE.match(token):
        log.error("BOT_TOKEN is missing or malformed")
        sys.exit(1)
    try:
        fallback = float(os.environ.get("USD_RATE", "45.43"))
    except ValueError:
        fallback = 45.43
    here = os.path.dirname(os.path.abspath(__file__))
    prices = load_prices(os.environ.get("PRICES_FILE", os.path.join(here, "prices.json")))
    ebay = Ebay(os.environ.get("EBAY_CLIENT_ID", "").strip(), os.environ.get("EBAY_CLIENT_SECRET", "").strip())
    mode = os.environ.get("REJECT_MODE", "short").strip().lower()
    if mode not in ("short", "hide", "full"):
        mode = "short"
    relay = Relay(token,
          os.environ.get("SOURCE_CHAT_ID", "").strip(),
          os.environ.get("TARGET_CHAT_ID", "").strip(),
          os.environ.get("SOURCE_BOT_ID", "").strip(),
          ebay=ebay, prices=prices, rate=Rate(fallback), reject_mode=mode,
          ai=AI(os.environ.get("ANTHROPIC_API_KEY", "").strip(), os.environ.get("AI_MODEL", "").strip()))
    sdir = os.environ.get("STATE_DIRECTORY", "").split(":")[0]
    smode = os.environ.get("SELLER_MODE", "on").strip().lower()  # owner, 18.12: enforced
    SELLER_MODE_ON[0] = smode == "on"
    relay.seller = SellerCheck(os.environ.get("EBAY_USER_TOKEN", "").strip(), smode,
                               os.path.join(sdir, "sellers.json") if sdir else None)
    log.info("seller feedback check: %s", (f"mode={relay.seller.mode}, source={relay.seller.source}")
             if relay.seller.active else "OFF")
    sc_url = os.environ.get("SC_PRICES_URL", "").strip()
    if sc_url:
        relay.sc = SCPrices(sc_url, os.path.join(sdir, "sc_prices.json") if sdir else None)
        log.info("iPhone: compared with the SC price list")
    else:
        log.info("iPhone: SC_PRICES_URL not set — retail-price margin as before")
    if sdir:
        relay.stats = Stats(os.path.join(sdir, "stats.jsonl"), int(os.environ.get("STATS_HOUR", "9")))
    else:
        log.warning("STATE_DIRECTORY not set: daily stats disabled")
    relay.run()


if __name__ == "__main__":
    main()
