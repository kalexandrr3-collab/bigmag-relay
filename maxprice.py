import json, sys, relay
P = relay.load_prices("prices.json"); R = 45.44
def maxbin(p):
    best = 0
    for b in range(1, 1100):
        c = b*1.15; need = relay.margin_threshold(c)
        if need is None: break
        if p/R - c >= need: best = b
    return best
cur = {
"MacBook Pro 14 M3 2023 8GB 512GB":527,"MacBook Pro 14 M3 2023 8GB 1TB":603,"MacBook Pro 16 M2 Pro 2023 16GB 512GB":888,
"MacBook Pro 14 M3 Pro 2023 18GB 512GB":822,"MacBook Pro 16 M3 Pro 2023 18GB 512GB":1011,"MacBook Pro 14 M3 Pro 2023 18GB 1TB":954,
"MacBook Pro 16 M2 Pro 2023 16GB 1TB":1001,"MacBook Pro 14 M2 Pro 2023 16GB 512GB":822,"MacBook Pro 14 M2 Pro 2023 16GB 1TB":879,
"MacBook Pro 16 M1 Max 2021 32GB 512GB":621,"MacBook Pro 16 M1 Max 2021 32GB 1TB":695,"MacBook Pro 16 M1 Pro 2021 16GB 512GB":687,
"MacBook Pro 16 M1 Pro 2021 16GB 1TB":747,"MacBook Pro 14 M1 Max 2021 32GB 512GB":621,"MacBook Pro 14 M1 Max 2021 32GB 1TB":695,
"MacBook Pro 14 M1 Pro 2021 16GB 512GB":640,"MacBook Pro 14 M1 Pro 2021 16GB 1TB":695,"MacBook Pro 13 M2 2022 8GB 256GB":462,
"MacBook Pro 13 M2 2022 16GB 256GB":527,"MacBook Pro 13 M2 2022 8GB 512GB":499,"MacBook Pro 13 M1 2020 8GB 256GB":347,
"MacBook Pro 13 M1 2020 16GB 256GB":422,"MacBook Pro 13 M1 2020 8GB 512GB":403,"MacBook Pro 13 M1 2020 16GB 512GB":443,
"MacBook Air 15 M4 2025 16GB 256GB":813,"MacBook Air 15 M4 2025 16GB 512GB":926,"MacBook Air 13.6 M4 2025 16GB 256GB":695,
"MacBook Air 13.6 M4 2025 16GB 512GB":747,"MacBook Air 15 M3 2024 8GB 256GB":574,"MacBook Air 15 M3 2024 16GB 256GB":668,
"MacBook Air 15 M3 2024 8GB 512GB":668,"MacBook Air 13.6 M3 2024 8GB 256GB":546,"MacBook Air 13.6 M3 2024 16GB 256GB":640,
"MacBook Air 13.6 M3 2024 8GB 512GB":640,"MacBook Air 15 M2 2023 8GB 256GB":499,"MacBook Air 15 M2 2023 16GB 256GB":621,
"MacBook Air 15 M2 2023 8GB 512GB":612,"MacBook Air 13.6 M2 2022 8GB 256GB":452,"MacBook Air 13.6 M2 2022 16GB 256GB":527,
"MacBook Air 13.6 M2 2022 8GB 512GB":527,"MacBook Air 13.3 M1 2020 8GB 256GB":309,"MacBook Air 13.3 M1 2020 16GB 256GB":384,
"MacBook Air 13.3 M1 2020 8GB 512GB":347,"MacBook Air 13.3 M1 2020 16GB 512GB":434}
plan = {}
for a, c in cur.items():
    k = relay.spec_key(relay.spec_from_alias(a))
    if k not in P: print("NOKEY", a, k); continue
    n5 = maxbin(P[k][0]); n4 = maxbin(P[k][1])
    new = min(c, n5)
    plan[a + " | C4 review"] = new
    print(f"{a:42s} {c:5d} -> {new:5d}  (ст5 {n5}, ст4 {n4}){'' if new<c else '  =без змін'}")
json.dump(plan, open("maxprice_plan.json","w"), ensure_ascii=False)
print(len(plan), "changed:", sum(1 for a in plan if plan[a] < cur[a.replace(' | C4 review','')]))
