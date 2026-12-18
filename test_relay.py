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
 ("2 good no margin", "MacBook Pro 16 M1 Pro 2021 16GB 512GB | C4 review", it("2021 Apple MacBook Pro 16 A2485 MK1E3LL/A M1 Pro 16GB RAM 512GB SSD Silver",650,"FUNCTIONALITY: Tested, fully functional. The battery cycle count is 495 (82% max capacity). Shows light wear on keys, a few minor scratches on the chassis. Ships WITHOUT the charger.<br>COSMETIC CONDITION: Good.<br>FAIR: Shows significant signs of use (dents, cracks, etc.).<br>HEAVY WEAR: Excessive use: large cracks, broken and/or missing pieces.",57928,99.7,"Apple M1 Pro","16 GB","512 GB","16 in",cond_desc="DOES NOT INCLUDE THE CHARGER!"), "buy"),  # 17.12: 20% of retail
 ("3 fair m2pro", "MacBook Pro 16 M2 Pro 2023 16GB 512GB | C4 review", it('Apple MacBook Pro 16" (2023) M2 Pro 16GB RAM 512GB SSD Silver',810,"It is in fair shape. Some nicks and scratches found throughout. no charger included. battery health currently at ~89%",228,100,"Apple M2 Pro","16 GB","512 GB","16 in"), "buy"),  # 17.12: 20% of retail
 ("4 generic", "MacBook Air 13.6 M2 2022 8GB 256GB | C4 review", it("Apple MacBook Air 13.6” (2022) M2 Chip 8GB RAM 256GB SSD- Space Gray (A2681)",450,"The Apple MacBook Air 13.6\" (2022) with M2 Chip is a powerful and sleek laptop designed for performance. ** comes with clear cover in pictures** Please ask any questions before purchasing.",984,99.4,"Apple M2","8 GB","256 GB","13.6 in"), "check"),
 ("5 excellent", "MacBook Air 13.6 M2 2022 8GB 512GB | C4 review", it('Apple MacBook Air 13.6" M2 (2022) 8GB RAM 512GB SSD Silver Touch ID',475,"Excellent condition. No dents, dings or scratches. Comes with original box and accessories. Reformatted hard drive for fresh iOS startup",174,100,"Apple M2","8 GB","512 GB","13.6-inch",cond_desc="Excellent condition. No dents, dings or scratches."), "buy"),
 ("6 screen defect", "MacBook Air 13.6 M2 2022 8GB 256GB | C4 review", it("Apple MacBook Air 13” (M2)- 8GB RAM 256GB SSD- Midnight",390.99,"",11660,99.8,"Apple M2","8 GB","256 GB","13 in",cond_desc="* Has screen defect *see in video provided above*. Missing box, charger, a few minor chips around perimeter, dent on front lid and scratches on Apple logo. *Battery Health: 99%Cycle Count: 125"), "no"),
 ("7 damaged lcd", "MacBook Air 13.3 M1 2020 8GB 256GB | C4 review", it('Apple MacBook Air 13.3" M1 8GB 256GB SSD 2020 Gold macOS Sonoma',285,"Apple MacBook Air 13.3\" M1 8GB 256GB SSD 2020 Gold macOS Sonoma<br>- MacBook works great.<br>- Damaged LCD panel.",11,100,"Apple M1","8 GB","256 GB","13.3 in"), "no"),
 ("8 clean low margin", "MacBook Pro 16 M1 Pro 2021 16GB 1TB | C4 review", it("Apple MacBook Pro 16” M1 Pro 16GB RAM 1TB SSD A2485 BH83%",689.99,"The MacBook has no physical damage. Normal wear from use no damages. There's a some wear on the side. Battery health: 83%. Battery cycle count: 188. Physical damage: None. Functionality: No known issues. Screen, keyboard, speakers, and ports all work perfectly",1491,99.6,"Apple M1 Pro","16 GB","1 TB","16 in",ret=True), "buy"),  # 17.12: 20% of retail
 ("9 as-is low margin", "MacBook Pro 16 M1 Pro 2021 16GB 512GB | C4 review", it("Apple MacBook Pro Used A2485 | 16\", M1 Pro, 2021, 16GB, 512GB SSD | 84% Health",609,"Laptop is in standard working order. Any issues with failed components will be listed below. Laptop is sold AS-IS. Battery capacity is at 84% with 93 recharge cycles. NO CHARGER. Completely UNLOCKED",6285,99.8,"Apple M1 Pro","16 GB","512 GB","16.2",cond_desc="Please read the description for more details"), "check"),  # 17.12: 20% of retail
 ("10 generic", "MacBook Pro 16 M1 Pro 2021 16GB 1TB | C4 review", it("Apple MacBook Pro 16” M1 Pro 2021 A2485 10-Core 16GB RAM, 1TB SSD - Space Gray",650,"The Apple MacBook Pro 16” M1 Pro 2021 A2485 is a high-performance notebook featuring an Apple M1 Pro processor, 16GB RAM, and a 1TB SSD.",2157,98.1,"Apple M1 Pro","16 GB","1 TB","16 in",cond_desc="used",ret=True), "check"),  # 17.12: 20% of retail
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
print("FAILS", bad)
