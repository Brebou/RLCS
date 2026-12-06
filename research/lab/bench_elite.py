import sys
sys.path.insert(0, "/workspace/lab")
from runner import run_series
names = ["joker", "tumbler", "warden", "cross"]
for n in names:
    res = run_series(("Vulture", {}), (n, {}), n=6, workers=3, seed0=888001)
    w = sum(1 for r in res if r["outcome"] == "Win")
    bad = [(r["seed"], r["right"], r["outcome"]) for r in res if r["outcome"] != "Win"]
    print(f"{n:8s} {w}/{len(res)}  {bad}", flush=True)
