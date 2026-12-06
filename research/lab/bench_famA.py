import sys
sys.path.insert(0, "/workspace/lab")
from runner import run_series
names = ["dummy", "rush", "turtle", "kite", "missilespam", "dancer",
         "shutter", "ghost", "farmer"]
for n in names:
    res = run_series(("Vulture", {}), (n, {}), n=12, workers=3, seed0=424242)
    w = sum(1 for r in res if r["outcome"] == "Win")
    print(f"{n:12s} {w}/{len(res)}", flush=True)
