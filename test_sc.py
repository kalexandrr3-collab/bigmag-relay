"""Owner, 28.12: iPhone lots are compared with the SC wholesale price list (test prices are synthetic)."""
import relay


def it(title, price, desc, net="Unlocked", storage="256 GB", model="Apple iPhone 14 Pro", cid="3000"):
    return {"title": title, "price": {"value": str(price)}, "description": desc, "condition": "Used", "conditionId": cid,
            "buyingOptions": ["FIXED_PRICE"], "estimatedAvailabilities": [{"estimatedAvailabilityStatus": "IN_STOCK"}],
            "seller": {"username": "x", "feedbackScore": 500, "feedbackPercentage": "99.5"},
            "shippingOptions": [{"shippingCost": {"value": "0"}}],
            "localizedAspects": [{"name": "Model", "value": model}, {"name": "Storage Capacity", "value": storage},
                                 {"name": "Network", "value": net}]}

P = relay.load_prices("prices.json")
R = 45.44
SC = {"date": "28-Dec-2026", "items": [
    {"model": "iPhone 13 Pro", "gb": "128GB", "grade": "A / A-", "price": 330},
    {"model": "iPhone 13 Pro", "gb": "128GB", "grade": "AB", "price": 300},
    {"model": "iPhone 13 Pro Max", "gb": "256GB", "grade": "AB", "price": 400},      # no A/A-
    {"model": "iPhone 14", "gb": "256GB", "grade": "A / A-", "price": 310},          # no AB
    {"model": "iPhone 14 (Psim)", "gb": "128GB", "grade": "AB", "price": 250},
    {"model": "iPhone 14", "gb": "128GB", "grade": "AB", "price": 230},
    {"model": "iPhone 16 Pro Max", "gb": "256GB", "grade": "A / A-", "price": 670},
    {"model": "iPhone 16 Pro Max", "gb": "256GB", "grade": "AB", "price": 630},
    {"model": "iPhone 17 Air", "gb": "256GB", "grade": "AB", "price": 600},
    {"model": "iPhone 16e", "gb": "128GB", "grade": "AB", "price": 340},
    {"model": "iPhone 15 Pro", "gb": "1TB", "grade": "AB", "price": 470},
]}
bad = 0


def chk(name, got, want):
    global bad
    ok = got == want
    bad += not ok
    print(("OK " if ok else "XX ") + name, got)


chk("bare compare", relay.sc_compare({4: 300, 5: 330}, 255)[4][:5], (300, 255, 45, 15.0, 15))
chk("tiers", [relay.sc_need_pct(x) for x in (349, 350, 499, 500, 699, 700, 950, 1400)], [15, 10, 10, 8, 8, 5, 5, 5])
chk("model air", relay.sc_model("iPhone 17 Air"), ("air", "esim"))
chk("model psim", relay.sc_model("iPhone 14 (Psim)"), ("14", "sim"))
chk("model 16e", relay.sc_model("iPhone 16e"), ("16e", "esim"))
chk("model pro max", relay.sc_model("iPhone 16 Pro Max"), ("16 pro max", "esim"))
sc = relay.parse_sc(SC)
chk("parse", (sc["p"]["13 pro|128|esim"], sc["p"]["15 pro|1024|esim"], sc["p"]["14|128|sim"]), ({5: 330, 4: 300}, {4: 470}, {4: 250}))
P2 = dict(P, _sc=sc)


def ev(title, price, desc, model, storage, alias, cid="3000"):
    return relay.evaluate(it(title, price, desc, model=model, storage=storage, cid=cid), alias, P2, R)


A13 = "iPhone 13 Pro 128GB | C4 review"
# SC AB 300 (< $350), need 15% -> the lot (BIN + US shipping) <= $255
e = ev("Apple iPhone 13 Pro 128GB Unlocked", 255, "Works great, minor scratches. Battery 80%.", "Apple iPhone 13 Pro", "128 GB", A13)
chk("13 Pro 4/5 $255 passes (battery not counted)", (e["verdict"], round(e["facts"]["sc"][4][3])), ("buy", 15))
e = ev("Apple iPhone 13 Pro 128GB Unlocked", 260, "Works great, minor scratches.", "Apple iPhone 13 Pro", "128 GB", A13)
chk("13 Pro 4/5 $260 fails", (e["verdict"], e["reject"][0][:24]), ("no", "маржа: дешевше за SC лиш"))
e = ev("Apple iPhone 13 Pro 128GB Unlocked", 280, "Mint condition, like new. Fully tested, all original parts, Face ID works.", "Apple iPhone 13 Pro", "128 GB", A13)
chk("13 Pro 5/5 $280 vs A/A- passes", (e["verdict"], e["facts"]["sc"][5][5]), ("buy", 5))
card = relay.render(e).replace(relay.B0, "").replace(relay.B1, "")
chk("card line", [l for l in card.splitlines() if l.startswith("Дешевше за SC")][0],
    "Дешевше за SC: 20$ (7%) - 4/5 / 50$ (15%) - 5/5, поріг 15%")
_rrc = P["iphone|13 pro|128|sim"][1] / R
chk("card RRC + SC lines", [l for l in card.splitlines() if "РРЦ BigMag" in l or "прайс SC" in l], [f"{_rrc:.0f}$ РРЦ BigMag", "330$ прайс SC"])
# no A/A-: a 5/5 lot is compared with AB at 8-2 = 6%
e = ev("Apple iPhone 13 Pro Max 256GB Unlocked", 360, "Mint, like new. Fully tested, all original parts, Face ID works.", "Apple iPhone 13 Pro Max", "256 GB",
       "iPhone 13 Pro max 256GB | C4 review")
chk("no A/A-: 5/5 vs AB at 10-2=8%", (e["facts"]["sc"][5][5], e["facts"]["sc"][5][4], e["verdict"]), (4, 8, "buy"))
chk("card says (AB)", "400$ прайс SC (AB)" in relay.render(e), True)
# no AB: a 4/5 lot is compared with A/A- at 8+2 = 10%
e = ev("Apple iPhone 14 256GB Unlocked", 255, "Works great, light scratches on the frame, fully tested.", "Apple iPhone 14", "256 GB", "iPhone 14 256GB | C4 review")
chk("no AB: 4/5 vs A/A- at 15+2=17%", (e["facts"]["sc"][4][5], e["facts"]["sc"][4][4]), (5, 17))
# SC price >= $500: 5%
# SC AB 630 (< $700), 8% -> lot <= $579
e = ev("Apple iPhone 16 Pro Max 256GB Unlocked", 575, "Works great, light scratches on the frame, fully tested.", "Apple iPhone 16 Pro Max", "256 GB",
       "iPhone 16 Pro max 256GB | C4 review")
chk("$500-700: 8%", (e["facts"]["sc"][4][4], e["verdict"]), (8, "buy"))
# not in the SC list -> ⚠️, never a margin reject
e = ev("Apple iPhone 15 Plus 128GB Unlocked", 200, "Works great, light scratches on the frame, fully tested.", "Apple iPhone 15 Plus", "128 GB",
       "iPhone 15 plus 128GB | C4 review")
chk("not in SC list", (e["verdict"], "моделі немає в прайсі SC — вигоду не пораховано" in e["warn"]), ("check", True))
# unlocked / defects still apply
e = ev("Apple iPhone 13 Pro 128GB", 200, "Carrier locked to AT&T.", "Apple iPhone 13 Pro", "128 GB", A13)
chk("lock still rejects", e["verdict"], "no")
# AI sees grade 5 on photos: margin passes only at 5/5 -> rescued
e = ev("Apple iPhone 13 Pro 128GB Unlocked", 280, "Works great, light scratches on the frame, fully tested.", "Apple iPhone 13 Pro", "128 GB", A13)
v0 = e["verdict"]
e2 = relay.apply_ai(e, {"verdict": "ok", "grade": 5}, it("x", 280, "", model="Apple iPhone 13 Pro", storage="128 GB"), A13, P2, R)
chk("AI grade 5 rescue", (v0, e2["verdict"], e2["facts"]["grade"]), ("no", "buy", 5))
print("FAILS", bad)
