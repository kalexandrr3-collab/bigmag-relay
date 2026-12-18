"""Tests for the seller-feedback (received as seller) model, owner 16.12. Prints FAILS 0 when all pass."""
import time
from datetime import timezone
import relay as R

FAILS = 0


def check(name, got, want):
    global FAILS
    ok = got == want
    FAILS += not ok
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": got {got!r}, want {want!r}"))


NOW = time.time()
Y = 365 * 86400


def fb_xml(details, total=None, ack="Success"):
    rows = "".join(f"<FeedbackDetail><CommentType>{t}</CommentType><CommentTime>"
                   f"{R.datetime.fromtimestamp(NOW - age, timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')}</CommentTime></FeedbackDetail>"
                   for t, age in details)
    tot = len(details) if total is None else total
    return (f'<?xml version="1.0"?><GetFeedbackResponse xmlns="urn:ebay:apis:eBLBaseComponents"><Ack>{ack}</Ack>'
            f"<FeedbackDetailArray>{rows}</FeedbackDetailArray><PaginationResult><TotalNumberOfEntries>{tot}"
            "</TotalNumberOfEntries></PaginationResult></GetFeedbackResponse>").encode()


def user_xml(years):
    d = R.datetime.fromtimestamp(NOW - years * Y, timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')
    return (f'<?xml version="1.0"?><GetUserResponse xmlns="urn:ebay:apis:eBLBaseComponents"><Ack>Success</Ack>'
            f"<User><RegistrationDate>{d}</RegistrationDate></User></GetUserResponse>").encode()


# parsing
p = R.parse_feedback_xml(fb_xml([("Positive", 100)] * 11), now=NOW)
check("parse 11 positive", (p["n"], p["neg12"], p["neg_old"], round(p["pct"])), (11, 0, 0, 100))
p = R.parse_feedback_xml(fb_xml([("Positive", 100)] * 5 + [("Negative", 30 * 86400)]), now=NOW)
check("parse recent negative", (p["n"], p["neg12"]), (6, 1))
p = R.parse_feedback_xml(fb_xml([("Positive", 100)] * 5 + [("Neutral", 100), ("Negative", 2 * Y)]), now=NOW)
check("parse: neutral ignored, old negative", (p["n"], p["neg12"], p["neg_old"]), (7, 0, 1))
check("parse empty", R.parse_feedback_xml(fb_xml([]), now=NOW)["n"], 0)
p = R.parse_feedback_xml(fb_xml([("Positive", 3 * Y)] * 16 + [("Positive", 100)]), now=NOW)
check("parse: recent (12 months) count", p["recent"], 1)
p = R.parse_feedback_xml(fb_xml([("Positive", 3 * Y)] * 17), now=NOW)
check("parse: no recent", p["recent"], 0)
check("parse failure", R.parse_feedback_xml(fb_xml([], ack="Failure"), now=NOW), None)
check("parse user age", round((NOW - R.parse_user_xml(user_xml(12))) / Y), 12)


def info(n, neg12=0, neg_old=0, age=10, pct=100):
    return {"n": n, "neg12": neg12, "neg_old": neg_old, "pct": pct, "reg": NOW - age * Y}


T = lambda *a, **k: R.seller_tier(*a, now=NOW, **k)[0]
check("racant: 11 as seller", T(info(11), 600, 138), "ok")
check("kaynetty: 0 as seller, $600", T(info(0, age=23), 600, 199), "hide")
check("0 as seller, old account: hidden (18.12)", T(info(0, age=23), 350, 199), "hide")
check("0 as seller, $350, 30 total", T(info(0, age=23), 350, 30), "hide")
check("0 as seller, $350, 3 y account", T(info(0, age=3), 350, 199), "hide")
check("2 as seller: hidden (18.12)", T(info(2, age=3), 450, 40), "hide")
check("2 as seller, $650", T(info(2, age=3), 650, 40), "hide")
check("2 as seller, unknown age", T({"n": 2, "neg12": 0, "neg_old": 0, "pct": 100, "reg": None}, 450, 40), "hide")
check("3 as seller: hidden (18.12)", T(info(3), 1500, 3), "hide")
check("5 as seller, all positive: shown", T(info(5), 1500, 5), "ok")
check("4 as seller: hidden", T(info(4), 500, 50), "hide")
check("50 as seller, 98% (1 neg): shown (20-199 >= 98%)", T(info(50, neg12=1, pct=98), 500, 300), "ok")
check("50 as seller, 97.9%: hidden", T(info(50, neg12=1, pct=97.9), 500, 300), "hide")
check("10 as seller, 1 negative (90%): hidden (5-19 need 100%)", T(info(10, neg12=1, pct=90), 500, 300), "hide")
check("134 as seller, 99.2%: shown", T(info(134, neg_old=1, pct=99.2), 500, 300), "ok")
check("250 as seller, 95%: shown (200+ >= 95%)", T(info(250, neg12=5, pct=95), 500, 300), "ok")
check("250 as seller, 94.9%: hidden", T(info(250, neg12=5, pct=94.9), 500, 300), "hide")
check("30 as seller, old negative, 98.5%: shown", T(info(30, neg_old=1, pct=98.5), 500, 300), "ok")
check("old negative, 5 fb", T(info(5, neg_old=1, pct=80), 500, 300), "hide")
check("5 positive, young account: shown (18.12)", T(info(5, age=0.3), 300, 5), "ok")
check("price < 50%: ⚠️, not hidden", T(info(50), 300, 500, sale=700), "warn")
check("price < 50% + no seller fb: still hidden", T(info(0, age=1), 300, 500, sale=700), "hide")
check("price normal vs retail", T(info(50), 500, 500, sale=700), "ok")


# SellerCheck with a fake Trading API
class Fake(R.SellerCheck):
    def __init__(self, mode, fb, years):
        super().__init__("tok", mode)
        self.fb, self.years, self.calls = fb, years, 0

    def _call(self, name, body):
        self.calls += 1
        return self.fb if name == "GetFeedback" else user_xml(self.years)


def ev(verdict="buy"):
    return {"verdict": verdict, "reject": [], "warn": [], "facts": {"bin": 600, "spec": "iPhone 15 Pro"}, "title": "t"}


item = {"seller": {"username": "kaynetty", "feedbackScore": 199}}
sc = Fake("shadow", fb_xml([]), 23)
e = sc.apply(ev(), item)
check("shadow keeps verdict", (e["verdict"], e["facts"]["seller_fb"][0]), ("buy", "hide"))
sc.apply(ev(), item)
check("cache: 3 calls (seller fb, user, buyer fb) for 2 lots of one seller", sc.calls, 3)
R.SELLER_MODE_ON[0] = False
txt = R.render(dict(e, facts=dict(e["facts"], condition="Used", grade=4, seller="kaynetty 199 / 100%", returns="так")))
txt = R.render(dict(e, facts=dict(e["facts"], condition="Used", grade=4, returns="так", seller_name="kaynetty",
                                  seller_score=199, seller_pct=100.0)))
check("card: one seller line with both roles",
      "Відгуки: як продавець 0 · як покупець 0" in txt
      and txt.count("Відгуки:") == 1 and "Повернення" not in txt and "kaynetty" not in txt, True)
sc = Fake("on", fb_xml([]), 23)
e = sc.apply(ev(), item)
check("on: hidden reject", (e["verdict"], any(r.startswith(R.HIDDEN_REJECTS) for r in e["reject"])), ("no", True))
check("on: reject kind", R.reject_kind(e["reject"][0]), "продавець: відгуки як продавця")
sc = Fake("on", fb_xml([], ack="Failure"), 23)
e = sc.apply(ev(), item)
check("api error -> check", (e["verdict"], e["warn"]), ("check", ["відгуки продавця не перевірено"]))
check("no token -> public page", (R.SellerCheck("", "on").active, R.SellerCheck("", "on").source), (True, "public page"))
check("off -> inactive", R.SellerCheck("tok", "off").active, False)


def row(t, when):
    return (f'<tr data-feedback-id=1><td><svg class="icon" data-test-type={t} aria-label="x"></svg></td>'
            f'<td>y***h</td><td><span aria-label="{when}">{when}</span></td></tr>')


def page(rows, since="Jan-05-13"):
    return ("<h1>Feedback profile</h1><div>Member since: " + since + " in United States</div>"
            '<svg data-test-type=positive></svg><svg data-test-type=negative></svg>'  # summary table icons
            "<button>Received as seller</button><table><tbody>" + "".join(rows) + "</tbody></table>")


h = R.parse_feedback_html(page([row("positive", "More than a year ago")] * 9 + [row("positive", "Past year")] * 2))
check("html: racant-like 11 positive", (h["n"], h["neg12"], h["neg_old"], round(h["pct"])), (11, 0, 0, 100))
check("html: member since", R.datetime.fromtimestamp(h["reg"]).year, 2013)
check("html: recent", h["recent"], 2)
h = R.parse_feedback_html(page([]))
check("html: kaynetty-like 0", h["n"], 0)
h = R.parse_feedback_html(page([row("positive", "Past month")] * 4 + [row("negative", "Past 6 months"),
                                                                       row("neutral", "More than a year ago")]))
check("html: negatives, neutral ignored", (h["n"], h["neg12"], h["neg_old"]), (6, 1, 0))
h = R.parse_feedback_html(page([row("positive", "Past month")] * 3 + [row("neutral", "Past month")]).replace(
    "<table>", "<div>109 Feedback received (viewing 1-111)</div><table>"))
check("html: count from 'viewing 1-111', neutral not negative", (h["n"], h["neg12"], round(h["pct"])), (111, 0, 100))
check("html: unknown page", R.parse_feedback_html("<html>Pardon Our Interruption</html>"), None)


class FakeWeb(R.SellerCheck):
    def _page(self, username):
        return page([])


e = FakeWeb("", "shadow").apply(ev(), item)
check("web: shadow note for 0 as seller", (e["verdict"], e["facts"]["seller_fb"][0]), ("buy", "hide"))
check("rejected lot not checked", Fake("on", fb_xml([]), 23).apply(ev("no"), item)["verdict"], "no")

f0 = {"bin": 499.98, "spec": "MBP", "condition": "Used", "grade": 4}
hdr = lambda **k: R.render({"verdict": "buy", "reject": [], "warn": [], "facts": dict(f0, **k)}).split("\n")[0]
check("header: paid shipping", hdr(ship=25.5), "✅ КУПУВАТИ · MBP · $525.48")
check("header: free shipping", hdr(ship=0), "✅ КУПУВАТИ · MBP · $499.98")
check("header: unknown shipping", hdr(), "✅ КУПУВАТИ · MBP · $499.98")
check("no AI line in card", "AI:" in R.render({"verdict": "buy", "reject": [], "warn": [], "facts": dict(f0, ai="AI: ok")}), False)
class FakeRelay(R.Relay):
    def __init__(self):
        self.target_chat, self.sent = "-1", []

    def call_retry(self, method, params, attempts=5):
        self.sent.append(params["text"])


fr = FakeRelay()
for _ in range(3):
    fr.ai_alert("AI: HTTP 400 Your credit balance is too low to access the Anthropic API")
fr.ai_alert("AI: network error: timeout")
check("AI alert: credit balance sent once", (len(fr.sent), "баланс" in fr.sent[0]), (1, True))
fr.ai_alert(None); fr.ai_alert(None)
check("AI alert: back to normal sent once", (len(fr.sent), fr.sent[-1].startswith("✅ AI знову")), (2, True))
fr2 = FakeRelay(); fr2.ai_alert(None)
check("AI alert: nothing when AI never failed", fr2.sent, [])
class FakeBuild(R.Relay):
    def __init__(self, res):
        self.target_chat, self.reject_mode, self.res = "-1", "short", res

    def check(self, text, entities, extra_urls=None):
        return list(self.res.pop(0)) if self.res else []

    def markup_urls(self, msg):
        return []


ok_ev = {"verdict": "buy", "reject": [], "warn": [], "facts": {"bin": 500, "spec": "MBP"}, "title": "t", "url": "u"}
hid_ev = {"verdict": "no", "reject": ["маржа $10 < $100"], "warn": [], "facts": {"bin": 500, "spec": "MBP"}, "title": "t"}
photo = {"message_id": 2, "chat": {"id": 1}, "photo": [{"file_id": "x"}]}
txt = {"message_id": 1, "chat": {"id": 1}, "text": "lot https://ubf.link/x"}
fb = FakeBuild([[hid_ev]])
check("bare photo after hidden lot: skipped", (fb.build(txt), fb.build(photo)), ([], []))
fb = FakeBuild([[ok_ev]])
out1 = fb.build(txt); out2 = fb.build(photo)
check("bare photo after shown lot: relayed", (len(out1), len(out2), out2[0][0] if out2 else None), (1, 1, "sendPhoto"))
fb = FakeBuild([])
check("bare photo with no lot before: skipped", fb.build(photo), [])
ubf = ("🔍 iPhone 15 Pro max 256GB | C4 review\nApple iPhone 15 Pro Max 256GB Natural Unlocked (78% Battery)\n💰 $479.99\n"
       "🔗 View on eBay\n🕒 Found: 2026-12-17 14:34\n🛒 Buy It Now: $479.99\n👤 webtradeinllc (99.9%)\n✅ 99.9% positive\n"
       "📝 Excellent condition, 78% battery health.\n↩️ 30 days returns")
i = ubf.index("View on eBay")
ents = [{"type": "text_link", "offset": R.u16len(ubf[:i]), "length": 12, "url": "https://ubf.link/x"},
        {"type": "bold", "offset": R.u16len(ubf[:ubf.index("💰")]), "length": 5}]
st, se = R.slim_ubf(ubf, ents)
check("slim: lines kept", st, "Apple iPhone 15 Pro Max 256GB Natural Unlocked (78% Battery)\n🔗 View on eBay\n"
      "📝 Excellent condition, 78% battery health.")
check("slim: link entity still on 'View on eBay'",
      [(e["type"], st.encode("utf-16-le")[e["offset"] * 2:(e["offset"] + e["length"]) * 2].decode("utf-16-le")) for e in se],
      [("text_link", "View on eBay")])
st, se = R.slim_ubf(ubf, ents, link_only=True)
check("slim link_only", (st, [e["type"] for e in se]), ("🔗 View on eBay", ["text_link"]))
fb = FakeBuild([[ok_ev]])
out = fb.build({"message_id": 1, "chat": {"id": 1}, "text": ubf, "entities": ents})
body = out[0][1]["text"]; le = [e for e in out[0][1].get("entities", []) if e["type"] == "text_link"]
check("card: only the eBay link below the separator", body.split("━━━━━━━━━━\n")[1], "🔗 View on eBay")
lk = le[0] if le else {}
check("card: link entity points to eBay url and covers 'View on eBay'",
      (lk.get("url"), body.encode("utf-16-le")[lk.get("offset", 0) * 2:(lk.get("offset", 0) + lk.get("length", 0)) * 2].decode("utf-16-le")),
      ("u", "View on eBay"))
fx = dict(f0, seller_name="w", seller_score=7323, seller_pct=99.9,
          seller_fb=("ok", "", 6890, "", True), seller_counts={"sn": 6890, "spct": 99.9, "bn": 433, "bpct": 100.0, "exact": True},
          battery=78, battery_note="батарея 78% < 87% → заміна 1600 грн (~$35) врахована")
txt = R.render({"verdict": "buy", "reject": [], "warn": [], "facts": fx})
check("card: seller line exact", "Відгуки: як продавець 6890 (99.9%) · як покупець 433 (100%) (тест: ✅)" in txt, True)
check("card: battery once", (txt.count("78%"), "\nБатарея 78% < 87% → заміна" in txt, "Оцінка" in txt), (1, True, False))
txt2 = R.render({"verdict": "buy", "reject": [], "warn": ["є сліди використання (стан 4)"], "facts": fx})
check("card ✅: no name, no Used, no notes", ("w ·" in txt2, "Used" in txt2, "Примітки" in txt2), (False, False, False))
txt3 = R.render({"verdict": "check", "reject": [], "warn": ["батарея не вказана"], "facts": fx})
check("card ⚠️: risks kept", "Ризики: батарея не вказана" in txt3, True)
fm = dict(fx, margin=(107, 160, 110), sale=(700, 760), grade=5)
clean, bents = R.take_bold(R.render({"verdict": "buy", "reject": [], "warn": [], "facts": fm}))
u = clean.encode("utf-16-le")
check("grade 5 is bold in the margin line",
      [u[e["offset"] * 2:(e["offset"] + e["length"]) * 2].decode("utf-16-le") for e in bents], ["160$ (21%) - 5/5"])
check("no markers left", ("\x01" in clean, "\x02" in clean), (False, False))
fb = FakeBuild([[dict(ok_ev, facts=dict(fm))]])
out = fb.build({"message_id": 1, "chat": {"id": 1}, "text": "lot"})[0][1]
bt = out["text"].encode("utf-16-le")
check("build: bold entity on grade 5 segment",
      [bt[e["offset"] * 2:(e["offset"] + e["length"]) * 2].decode("utf-16-le") for e in out["entities"] if e["type"] == "bold"][1:],
      ["160$ (21%) - 5/5"])
fb = FakeBuild([[dict(hid_ev, reject=["AI: тріщина на задньому склі"])]])
check("any ❌ lot is not posted", fb.build(txt if isinstance(txt, dict) else {"message_id": 1, "chat": {"id": 1}, "text": "lot"}), [])
class FakeInfo(R.SellerCheck):
    def info(self, u):
        return {"n": 50, "neg12": 0, "neg_old": 0, "pct": 100.0, "reg": NOW - 10 * Y}


evm = {"verdict": "buy", "reject": [], "warn": [], "title": "t",
       "facts": {"bin": 499.98, "margin": (482, 548, (210, 223)), "buyback": (747, 813), "sale": (1053, 1117)}}
evm = FakeInfo("", "shadow").apply(evm, {"seller": {"username": "x", "feedbackScore": 100}})
check("MacBook $500 vs buyback $747: not 'cheap'", evm["facts"]["seller_fb"][0], "ok")
# owner, 18.12: dormant seller (no seller feedback in 12 months) -> warn, never hidden for that alone
check("dormant 30 as seller, 100%: warn", T(dict(info(30), recent=0), 500, 300), "warn")
check("active 30 as seller: ok", T(dict(info(30), recent=3), 500, 300), "ok")
check("dormant but 94%: still hidden", T(dict(info(17, neg_old=1, pct=94.1), recent=0), 550, 165), "hide")
check("old cache without recent: ok", T(info(30), 500, 300), "ok")
print(f"FAILS {FAILS}")
