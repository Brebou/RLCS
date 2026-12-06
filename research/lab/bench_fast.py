"""Full-deck sweep on ONE persistent pool (see runner2.py)."""
import sys
import time
sys.path.insert(0, "/workspace/lab")
from runner2 import run_matrix, series_jobs

t00 = time.time()


def grp(title, names, n, seed0):
    print(title, flush=True)
    tw = tt = 0
    jobs = []
    spans = []
    for nme in names:
        j = series_jobs(("Vulture", {}), (nme, {}), n, seed0)
        spans.append((nme, len(jobs), len(jobs) + len(j)))
        jobs.extend(j)
    res = run_matrix(jobs, workers=4)
    for nme, i0, i1 in spans:
        r = res[i0:i1]
        w = sum(1 for x in r if x["outcome"] == "Win")
        tw += w; tt += len(r)
        bad = [(x["seed"], int(x["right"]), x["outcome"], round(x["hp_me"]), round(x["hp_en"]))
               for x in r if x["outcome"] != "Win"]
        print(f"{nme:11s} {w}/{len(r)} {bad}", flush=True)
    print(f"-> {title.split()[0]} {tw}/{tt}  [{time.time()-t00:.0f}s]", flush=True)
    return tw, tt


gens = ["sentinel", "striker", "stonewall", "harasser", "edgerunner", "feinter"]
elites = ["joker", "tumbler", "warden", "cross"]
orig = ["dummy", "rush", "turtle", "kite", "missilespam", "dancer",
        "shutter", "ghost", "farmer"]

T = W = 0
for g, names, seed0 in (("genA", gens, 770001), ("genB", gens, 333733),
                        ("elA", elites, 888001), ("elB", elites, 6102462),
                        ("oB", orig, 9152736), ("oC", orig, 555001),
                        ("oD", orig, 622911)):
    w, t = grp(g.upper(), names, 6, seed0)
    W += w; T += t
print(f"TOTAL {W}/{T}  wall {time.time()-t00:.0f}s", flush=True)
