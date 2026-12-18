import relay
P=relay.load_prices("prices.json"); R=45.44
def it(title, price, desc, net="Unlocked", storage="256 GB", model="Apple iPhone 14 Pro", score=500, pct=99.5, cid="3000"):
    return {"title":title,"price":{"value":str(price)},"description":desc,"condition":"Used","conditionId":cid,
            "buyingOptions":["FIXED_PRICE"],"estimatedAvailabilities":[{"estimatedAvailabilityStatus":"IN_STOCK"}],
            "seller":{"username":"x","feedbackScore":score,"feedbackPercentage":str(pct)},"returnTerms":{"returnsAccepted":True},
            "localizedAspects":[{"name":"Model","value":model},{"name":"Storage Capacity","value":storage},{"name":"Network","value":net}]}
A="iPhone 14 Pro 256GB | C4 review"
cases=[
 ("good", it("Apple iPhone 14 Pro 256GB Unlocked Deep Purple",250,"Excellent condition, battery health 91%, all original parts, Face ID works. Fully tested."), "buy"),
 ("low batt", it("Apple iPhone 14 Pro 256GB Unlocked",220,"Works great. Battery health 82%."), "check"),
 ("86% pro", it("Apple iPhone 14 Pro 256GB Unlocked",300,"Like new, battery health 86%. All original."), "buy"),
 ("low batt kills margin", it("Apple iPhone 14 Pro 256GB Unlocked",355,"Battery health 80%. Minor scratches. Tested, works."), "no"),
 ("no batt", it("Apple iPhone 14 Pro 256GB Unlocked",220,"Works great, minor scratches. Tested."), "check"),
 ("verizon", it("Apple iPhone 14 Pro 256GB",380,"Battery 90%. Works.",net="Verizon"), "no"),
 ("locked text", it("Apple iPhone 14 Pro 256GB Unlocked",380,"Battery 90%. Carrier locked to AT&T."), "no"),
 ("unknown part", it("Apple iPhone 14 Pro 256GB Unlocked",380,"Battery 92%. Shows unknown part message for display."), "no"),
 ("screen replaced", it("Apple iPhone 14 Pro 256GB Unlocked",380,"Battery 92%. Screen was replaced last year."), "no"),
 ("apple repair", it("Apple iPhone 14 Pro 256GB Unlocked",300,"Battery 92%. Battery replaced by Apple store, genuine."), "check"),
 ("faceid", it("Apple iPhone 14 Pro 256GB Unlocked",380,"Battery 92%. Face ID not working."), "no"),
 ("no unknown", it("Apple iPhone 14 Pro 256GB Unlocked",250,"Like new. Battery 95%. No unknown parts, Face ID works perfectly. Never repaired."), "buy"),
 ("margin", it("Apple iPhone 14 Pro 256GB Unlocked",470,"Like new. Battery 95%."), "no"),
 ("blacklist", it("Apple iPhone 14 Pro 256GB Unlocked",300,"Battery 95%. IMEI is blacklisted, sold as is."), "no"),
]
e=relay.evaluate(it("Apple iPhone 17 Pro 256GB Unlocked",700,"Like new, battery 84%. All original.",model="Apple iPhone 17 Pro"),"iPhone 17 Pro 256GB | C4 review",P,R)
print(("OK " if e["verdict"]=="no" else "XX ")+"17 pro low batt", e["reject"])
e=relay.evaluate(it("Apple iPhone 16e 128GB Unlocked",150,"Like new, battery 90%. All original.",model="Apple iPhone 16e",storage="128 GB"),"iPhone 16e 128GB | C4 review",P,R)
print(("OK " if e["verdict"]=="buy" else "XX ")+"16e ok batt", e["verdict"], e["reject"], e["warn"])
bad=0
for n,item,exp in cases:
    ev=relay.evaluate(item,A,P,R); ok=ev["verdict"]==exp; bad+=not ok
    print(("OK " if ok else "XX ")+n, ev["verdict"], "|", relay.render(ev).replace("\n"," / ")[:260])
for t,a in [("Apple iPhone 16e 128GB","iPhone 16e 128GB | C4 review"),("iPhone 15 Pro Max 512GB","iPhone 15 Pro max 512GB | C4 review"),("Apple iPhone Air 256GB","iPhone Air 256GB | C4 review"),("iPhone 13 mini 128gb","iPhone 13 mini 128GB | C4 review")]:
    print(relay.iphone_model(t), relay.iphone_model(a), relay.iphone_threshold(relay.iphone_model(a)))
# 17.12: 16 Pro and newer Pro → 15%, others 20%
pm = [(m, relay.iphone_min_pct(m)) for m in ("15 pro max", "16", "16 pro", "16 pro max", "17 pro", "18 pro max", "air", "16e")]
ok = pm == [("15 pro max", 25), ("16", 25), ("16 pro", 25), ("16 pro max", 20), ("17 pro", 20), ("18 pro max", 20), ("air", 25), ("16e", 25)]  # 18.12
print(("OK " if ok else "XX ") + "min pct", pm); bad += not ok
print("FAILS",bad)
