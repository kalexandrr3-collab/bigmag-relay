import json, relay
P = relay.load_prices("prices.json"); R = 45.43
def it(title, price, desc, score, pct, proc, ram, ssd, scr, cond_desc="", cond="Used", cid="3000", ret=False):
    return {"title": title, "price": {"value": str(price)}, "description": desc, "conditionDescription": cond_desc,
            "condition": cond, "conditionId": cid, "buyingOptions": ["FIXED_PRICE"],
            "estimatedAvailabilities": [{"estimatedAvailabilityStatus": "IN_STOCK"}],
            "seller": {"username": "s", "feedbackScore": score, "feedbackPercentage": str(pct)},
            "returnTerms": {"returnsAccepted": ret},
            "localizedAspects": [{"name": "Processor", "value": proc}, {"name": "RAM Size", "value": ram},
                                 {"name": "SSD Capacity", "value": ssd}, {"name": "Screen Size", "value": scr}]}
C = [
 ("1 screen line", "MacBook Pro 16 M1 Pro 2021 16GB 512GB | C4 review", it('MacBook Pro 16" 2021 M1 Pro 16GB RAM 512GB SSD Space Gray A2485 Screen Line',649,"",96,100,"Apple M1 Pro","16 GB","512 GB","16.2 in"), "no"),
 ("2 good no margin", "MacBook Pro 16 M1 Pro 2021 16GB 512GB | C4 review", it("2021 Apple MacBook Pro 16 A2485 MK1E3LL/A M1 Pro 16GB RAM 512GB SSD Silver",650,"FUNCTIONALITY: Tested, fully functional. The battery cycle count is 495 (82% max capacity). Shows light wear on keys, a few minor scratches on the chassis. Ships WITHOUT the charger.<br>COSMETIC CONDITION: Good.<br>FAIR: Shows significant signs of use (dents, cracks, etc.).<br>HEAVY WEAR: Excessive use: large cracks, broken and/or missing pieces.",57928,99.7,"Apple M1 Pro","16 GB","512 GB","16 in",cond_desc="DOES NOT INCLUDE THE CHARGER!"), "no"),  # 18.12: battery replacement / charger in the cost
 ("3 fair m2pro", "MacBook Pro 16 M2 Pro 2023 16GB 512GB | C4 review", it('Apple MacBook Pro 16" (2023) M2 Pro 16GB RAM 512GB SSD Silver',810,"It is in fair shape. Some nicks and scratches found throughout. no charger included. battery health currently at ~89%",228,100,"Apple M2 Pro","16 GB","512 GB","16 in"), "no"),  # 18.12: battery replacement / charger in the cost
 ("4 generic", "MacBook Air 13.6 M2 2022 8GB 256GB | C4 review", it("Apple MacBook Air 13.6” (2022) M2 Chip 8GB RAM 256GB SSD- Space Gray (A2681)",450,"The Apple MacBook Air 13.6\" (2022) with M2 Chip is a powerful and sleek laptop designed for performance. ** comes with clear cover in pictures** Please ask any questions before purchasing.",984,99.4,"Apple M2","8 GB","256 GB","13.6 in"), "no"),  # 18.12: battery replacement / charger in the cost
 ("5 excellent", "MacBook Air 13.6 M2 2022 8GB 512GB | C4 review", it('Apple MacBook Air 13.6" M2 (2022) 8GB RAM 512GB SSD Silver Touch ID',475,"Excellent condition. No dents, dings or scratches. Comes with original box and accessories. Reformatted hard drive for fresh iOS startup",174,100,"Apple M2","8 GB","512 GB","13.6-inch",cond_desc="Excellent condition. No dents, dings or scratches."), "buy"),
 ("6 screen defect", "MacBook Air 13.6 M2 2022 8GB 256GB | C4 review", it("Apple MacBook Air 13” (M2)- 8GB RAM 256GB SSD- Midnight",390.99,"",11660,99.8,"Apple M2","8 GB","256 GB","13 in",cond_desc="* Has screen defect *see in video provided above*. Missing box, charger, a few minor chips around perimeter, dent on front lid and scratches on Apple logo. *Battery Health: 99%Cycle Count: 125"), "no"),
 ("7 damaged lcd", "MacBook Air 13.3 M1 2020 8GB 256GB | C4 review", it('Apple MacBook Air 13.3" M1 8GB 256GB SSD 2020 Gold macOS Sonoma',285,"Apple MacBook Air 13.3\" M1 8GB 256GB SSD 2020 Gold macOS Sonoma<br>- MacBook works great.<br>- Damaged LCD panel.",11,100,"Apple M1","8 GB","256 GB","13.3 in"), "no"),
 ("8 clean low margin", "MacBook Pro 16 M1 Pro 2021 16GB 1TB | C4 review", it("Apple MacBook Pro 16” M1 Pro 16GB RAM 1TB SSD A2485 BH83%",689.99,"The MacBook has no physical damage. Normal wear from use no damages. There's a some wear on the side. Battery health: 83%. Battery cycle count: 188. Physical damage: None. Functionality: No known issues. Screen, keyboard, speakers, and ports all work perfectly",1491,99.6,"Apple M1 Pro","16 GB","1 TB","16 in",ret=True), "no"),  # 18.12: battery replacement / charger in the cost
 ("9 as-is low margin", "MacBook Pro 16 M1 Pro 2021 16GB 512GB | C4 review", it("Apple MacBook Pro Used A2485 | 16\", M1 Pro, 2021, 16GB, 512GB SSD | 84% Health",609,"Laptop is in standard working order. Any issues with failed components will be listed below. Laptop is sold AS-IS. Battery capacity is at 84% with 93 recharge cycles. NO CHARGER. Completely UNLOCKED",6285,99.8,"Apple M1 Pro","16 GB","512 GB","16.2",cond_desc="Please read the description for more details"), "no"),  # 18.12: battery replacement / charger in the cost
 ("10 generic", "MacBook Pro 16 M1 Pro 2021 16GB 1TB | C4 review", it("Apple MacBook Pro 16” M1 Pro 2021 A2485 10-Core 16GB RAM, 1TB SSD - Space Gray",650,"The Apple MacBook Pro 16” M1 Pro 2021 A2485 is a high-performance notebook featuring an Apple M1 Pro processor, 16GB RAM, and a 1TB SSD.",2157,98.1,"Apple M1 Pro","16 GB","1 TB","16 in",cond_desc="used",ret=True), "no"),  # 18.12: battery replacement / charger in the cost
]
FP = ["No cracks, no dents, screen is perfect. Battery health 91%, 210 cycles. Tested, works great.",
      "MDM free. iCloud removed, Find My is off, activation lock: removed. Fully functional, battery 88%.",
      "Screen has no scratches or dead pixels. Keyboard and trackpad work perfectly. Battery 90%.",
      "Not locked. No water damage. Never repaired. Battery cycle count 150, 92% capacity. Works great.",
      "Minor scuffs on bottom case. Display flawless. Battery 86%. Tested and fully working."]
TP = ["Works fine but there is a small line on the screen.", "Keyboard not working, needs repair.",
      "MDM locked, cannot sign in.", "iCloud locked, sold for parts.", "Battery service recommended, works only plugged in.",
      "Small dent on the corner.", "Display has some spots visible on white background.", "Anti-glare coating wear on screen.",
      "Liquid damage on logic board.", "Won't turn on."]
for t_ in FP:
    h = relay.find_hard(relay.clean_boilerplate(t_)); print("FP-OK" if not h else "FP-XX", t_[:50], h)
for t_ in TP:
    h = relay.find_hard(relay.clean_boilerplate(t_)); print("TP-OK" if h else "TP-XX", t_[:50], [x[0] for x in h])
bad=0
for name, alias, item, exp in C:
    ev = relay.evaluate(item, alias, P, R)
    ok = ev["verdict"]==exp
    bad += not ok
    print(("OK " if ok else "XX ")+name, "->", ev["verdict"]); print("   ", relay.render(ev).replace("\n","\n    "))
MDM_TP = ["Apple Business Account Activated", "Device is enrolled in DEP.", "ABM enrolled, read description",
          "Corporate-owned device, sold as is.", "Supervised device.", "Business account activated."]
MDM_FP = ["No MDM, not enrolled in any business account.", "Great for business use.", "Apple Business Account: removed",
          "Not managed, no supervision.", "Department store box included."]
for t_ in MDM_TP:
    h = relay.find_hard(relay.clean_boilerplate(t_)); ok = any("MDM" in x[0] for x in h); bad += not ok
    print("MDM-TP-OK" if ok else "MDM-TP-XX", t_)
for t_ in MDM_FP:
    h = relay.find_hard(relay.clean_boilerplate(t_)); ok = not any("MDM" in x[0] for x in h); bad += not ok
    print("MDM-FP-OK" if ok else "MDM-FP-XX", t_, h)
# 17.12: margin threshold = 20% of the retail price at the determined grade
ev = relay.evaluate(C[1][2], C[1][1], P, R)
m4, m5, need = ev["facts"]["margin"]
ok = abs(need[0] - max(ev["facts"]["sale"][0] * 0.25, 150)) < 0.01 and "поріг 25% і $150" in relay.render(ev); bad += not ok
print("PCT-OK" if ok else "PCT-XX", [round(x) for x in need])
# 18.12: MacBook battery replacement and charger tables (owner)
def _chk(name, got, want):
    ok = got == want
    print(("OK " if ok else "XX ") + name, got)
    return not ok
SP = lambda fam, size, chip, year=None: {"fam": fam, "size": size, "chip": chip, "year": year}
M = relay
for name, got, want in [
    ("batt air intel", M.mac_battery_uah(SP("air", 13, "i5 1.6", 2019)), 2800),
    ("batt air m1", M.mac_battery_uah(SP("air", 13, "m1")), 3000),
    ("batt air 15 m3", M.mac_battery_uah(SP("air", 15, "m3")), 3900),
    ("batt air m4 = m3", M.mac_battery_uah(SP("air", 13, "m4")), 3900),
    ("batt pro13 2017", M.mac_battery_uah(SP("pro", 13, "i5 2.3", 2017)), 3000),
    ("batt pro13 2019", M.mac_battery_uah(SP("pro", 13, "i5 1.4", 2019)), 3200),
    ("batt pro13 2020 intel", M.mac_battery_uah(SP("pro", 13, "i5 2.0", 2020)), 4000),
    ("batt pro13 m1", M.mac_battery_uah(SP("pro", 13, "m1")), 4000),
    ("batt pro13 m2 = m1", M.mac_battery_uah(SP("pro", 13, "m2")), 4000),
    ("batt pro15 2019", M.mac_battery_uah(SP("pro", 15, "i9 2.3", 2019)), 3200),
    ("batt pro16 2019", M.mac_battery_uah(SP("pro", 16, "i7 2.6", 2019)), 4000),
    ("batt 14 m1 pro", M.mac_battery_uah(SP("pro", 14, "m1 pro")), 4500),
    ("batt 16 m1 max", M.mac_battery_uah(SP("pro", 16, "m1 max")), 4500),
    ("batt 16 m2 pro", M.mac_battery_uah(SP("pro", 16, "m2 pro")), 5000),
    ("batt 14 m3", M.mac_battery_uah(SP("pro", 14, "m3")), 4500),
    ("batt 14 m3 pro = m2 pro", M.mac_battery_uah(SP("pro", 14, "m3 pro")), 5000),
    ("chg air m1", M.mac_charger_uah(SP("air", 13, "m1"))[0], 1750),
    ("chg air m2", M.mac_charger_uah(SP("air", 15, "m2"))[0], 2600),
    ("chg pro13 intel", M.mac_charger_uah(SP("pro", 13, "i5 1.4", 2019))[0], 1800),
    ("chg pro13 m2", M.mac_charger_uah(SP("pro", 13, "m2"))[0], 1900),
    ("chg pro14 m1 pro", M.mac_charger_uah(SP("pro", 14, "m1 pro"))[0], 2750),
    ("chg pro14 m1 max", M.mac_charger_uah(SP("pro", 14, "m1 max"))[0], 3050),
    ("chg pro15 intel", M.mac_charger_uah(SP("pro", 15, "i7 2.6", 2019))[0], 2050),
    ("chg pro16 intel", M.mac_charger_uah(SP("pro", 16, "i9 2.3", 2019))[0], 2200),
    ("chg pro16 m2 pro", M.mac_charger_uah(SP("pro", 16, "m2 pro"))[0], 3750),
]:
    bad += _chk(name, got, want)
for t_, want in [("Ships WITHOUT the charger.", "no"), ("NO CHARGER", "no"), ("laptop only", "no"),
                 ("Comes with original charger and box", "yes"), ("Includes 67W USB-C power adapter", "yes"),
                 ("Charger is included.", "yes"), ("Comes with original box and accessories", "yes"),
                 ("Charger not included", "no"), ("Battery health 90%", None)]:
    bad += _chk("charger: " + t_, M.mac_charger_state(t_), want)
def _x(pct, cyc, chip="m1 pro", prob=False, ch="yes"):
    f = {}
    v = M.mac_extras(SP("pro", 16, chip, 2019 if chip.startswith("i") else None), pct, cyc, prob, ch, 40.0, f)
    return round(v), f.get("battery_note", "")[:14]
for name, got, want in [
    ("mac: 90% 200 cyc ok", _x(90, 200), (0, "")),
    ("mac: 85% ok (AS)", _x(85, None), (0, "")),
    ("mac: 84% AS repl", _x(84, None)[0], 112),
    ("mac: 83% intel ok", _x(83, 300, "i7 2.6"), (0, "")),
    ("mac: 82% intel repl", _x(82, 300, "i7 2.6")[0], 100),
    ("mac: 500 cycles ok", _x(95, 500), (0, "")),
    ("mac: 501 cycles repl", _x(95, 501)[0], 112),
    ("mac: unknown repl", _x(None, None)[0], 112),
    ("mac: service recommended", _x(95, 50, prob=True)[0], 112),
    ("mac: no charger 140W", _x(90, 100, ch="no")[0], 94),
    ("mac: charger not mentioned", _x(90, 100, ch=None)[0], 94),
]:
    bad += _chk(name, got, want)
# 19.12: same seller / title / price under another item ID = duplicate
a = {"seller": {"username": "Bob"}, "title": "iPhone 17 Pro 256GB Orange!", "price": {"value": "800.00"}}
b = {"seller": {"username": "bob"}, "title": "iPhone 17 Pro  256GB Orange", "price": {"value": "800"}}
c = dict(b, price={"value": "790"})
bad += _chk("dup key same", relay.content_key(a) == relay.content_key(b), True)
bad += _chk("dup key other price", relay.content_key(a) == relay.content_key(c), False)
bad += _chk("dup key no seller", relay.content_key({"title": "x", "price": {"value": "1"}}), None)
# 19.12: weekly report = previous Monday–Sunday, ✅ per day
import tempfile, os as _os
from datetime import datetime as _dt
_tmp = tempfile.mkdtemp(); _p = _os.path.join(_tmp, "stats.jsonl")
with open(_p, "w") as _f:
    for i, v in enumerate(["buy", "buy", "no", "check", "buy", "no", "buy"]):
        ts = _dt(2026, 12, 14 + i, 12, 0, tzinfo=relay.KYIV).timestamp()
        _f.write(json.dumps({"ts": ts, "id": str(i), "cat": "iphone", "v": v, "margin": 200 if v == "buy" else 50,
                             "why": ["маржа"] if v == "no" else [], "hidden": v == "no", "sfb": None}) + "\n")
_st = relay.Stats(_p)
_w = _st.summary("2026-12-14", days=7)
bad += _chk("week header", _w.splitlines()[0], "📅 Підсумок тижня 14.12–20.12.2026 (Київ)")
bad += _chk("week per day", [l for l in _w.splitlines() if l.startswith("✅ по днях")],
            ["✅ по днях: пн 1 · вт 1 · ср 0 · чт 0 · пт 1 · сб 0 · нд 1"])
bad += _chk("week totals", "✅ підходять: 4 · ⚠️ перевірити: 1 · ❌ ні: 2" in _w, True)
bad += _chk("week avg margin", "  середня маржа ✅: $200" in _w, True)
_d = _st.summary("2026-12-15")
bad += _chk("day still one day", ("✅ підходять: 1 · ⚠️ перевірити: 0 · ❌ ні: 0" in _d, "по днях" in _d), (True, False))
# 22.12: seller put the SSD size into «RAM Size» (256 GB) -> ignored, RAM from the search; AI About screenshot wins
_a = "MacBook Pro 13 M2 2022 8GB 256GB | C4 review"
_it = it("Apple MacBook Pro 13 M2 2022 256GB Space Gray", 440, "Works great. Battery 90%, 212 cycles. Comes with charger.",
         475, 99.0, "Apple M2", "256 GB", "256 GB", "13.3 in")
_e = relay.evaluate(_it, _a, P, R)
bad += _chk("ram 256 in specifics ignored", (_e["facts"]["spec"], "price_note" in _e["facts"]), ("MBP 13 M2 8/256", False))
_it2 = it("Apple MacBook Pro 13 M2 2022 256GB Space Gray", 440, "Works great. Battery 90%, 212 cycles. Comes with charger.",
          475, 99.0, "Apple M2", "16 GB", "256 GB", "13.3 in")
_e2 = relay.evaluate(_it2, _a, P, R)
_e3 = relay.apply_ai(_e2, {"verdict": "ok", "ram_gb": 8}, _it2, _a, P, R)
bad += _chk("AI About RAM 8 overrides 16", (_e2["facts"]["spec"], _e3["facts"]["spec"], bool(_e3["facts"].get("ram_note"))),
            ("MBP 13 M2 16/256", "MBP 13 M2 8/256", True))
# 26.12: no «uBuyFirst» and no its links in the channel
_t = "🔔 uBuyFirst: 1 new item\nTitle bold\n🔗 https://ubf.link/abc\n🔗 View on eBay"
_off = len("🔔 uBuyFirst: 1 new item\n".encode("utf-16-le")) // 2
_ents = [{"type": "bold", "offset": _off, "length": 10},
         {"type": "text_link", "offset": _off + 11 + len("🔗 https://ubf.link/abc\n".encode("utf-16-le")) // 2, "length": 15,
          "url": "https://www.ebay.com/itm/1"}]
_nt, _ne = relay.no_ubf(_t, _ents)
bad += _chk("no ubf text", (_nt, "ubuyfirst" in _nt.lower(), "ubf.link" in _nt), ("🔔 UBF: 1 new item\nTitle bold\n🔗 View on eBay", False, False))
_u16 = _nt.encode("utf-16-le")
bad += _chk("no ubf entities", [_u16[e["offset"]*2:(e["offset"]+e["length"])*2].decode("utf-16-le") for e in _ne],
            ["Title bold", "🔗 View on eBay"])
bad += _chk("stats says UBF", "Знайдено UBF і перевірено" in _w and "uBuyFirst" not in _w, True)
print("FAILS", bad)
