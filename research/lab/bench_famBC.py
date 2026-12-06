import sys
sys.path.insert(0, "/workspace/lab")
from runner import run_series
names = ["dummy", "rush", "turtle", "kite", "missilespam", "dancer",
         "shutter", "ghost", "farmer"]
tw = tt = 0
print("FAMILY B (9152736, n=6)", flush=True)
for n in names:
    res = run_series(("Vulture", {}), (n, {}), n=6, workers=3, seed0=9152736)
    w = sum(1 for r in res if r["outcome"] == "Win")
    tw += w; tt += len(res)
    print(f"{n:12s} {w}/{len(res)}", flush=True)
print(f"B total {tw}/{tt}", flush=True)
tw = tt = 0
print("FAMILY C (555001, n=6)", flush=True)
for n in names:
    res = run_series(("Vulture", {}), (n, {}), n=6, workers=3, seed0=555001)
    w = sum(1 for r in res if r["outcome"] == "Win")
    tw += w; tt += len(res)
    print(f"{n:12s} {w}/{len(res)}", flush=True)
print(f"C total {tw}/{tt}", flush=True)
