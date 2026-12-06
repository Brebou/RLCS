import sys
sys.path.insert(0, "/workspace/lab")
from runner import run_series
names = ["sentinel", "striker", "stonewall", "harasser", "edgerunner", "feinter"]
for n in names:
    res = run_series(("Vulture", {}), (n, {}), n=6, workers=3, seed0=770001)
    w = sum(1 for r in res if r["outcome"] == "Win")
    bad = [(r["seed"], int(r["right"]), r["outcome"], round(r["hp_me"]), round(r["hp_en"]))
           for r in res if r["outcome"] != "Win"]
    print(f"{n:10s} {w}/{len(res)}  {bad}", flush=True)
