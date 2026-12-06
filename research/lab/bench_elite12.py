import sys
sys.path.insert(0, "/workspace/lab")
from runner import run_series
names = ["joker", "tumbler", "warden", "cross"]
for n in names:
    res = run_series(("Vulture", {}), (n, {}), n=12, workers=3, seed0=6102462)
    w = sum(1 for r in res if r["outcome"] == "Win")
    bad = [(r["seed"], int(r["right"]), r["outcome"], round(r["hp_me"]), round(r["hp_en"]))
           for r in res if r["outcome"] != "Win"]
    print(f"{n:8s} {w}/{len(res)}  {bad}", flush=True)
