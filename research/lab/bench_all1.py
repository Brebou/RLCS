import sys
sys.path.insert(0, "/workspace/lab")
from runner import run_series

def grp(title, names, n, seed0, lab=""):
    print(title, flush=True)
    tw = tt = 0
    for nme in names:
        res = run_series(("Vulture", {}), (nme, {}), n=n, workers=3, seed0=seed0)
        w = sum(1 for r in res if r["outcome"] == "Win")
        tw += w; tt += len(res)
        bad = [(r["seed"], int(r["right"]), r["outcome"], round(r["hp_me"]), round(r["hp_en"]))
               for r in res if r["outcome"] != "Win"]
        print(f"{nme:11s} {w}/{len(res)} {bad}", flush=True)
    print(f"-> {lab} {tw}/{tt}", flush=True)

elites = ["joker", "tumbler", "warden", "cross"]
gens = ["sentinel", "striker", "stonewall", "harasser", "edgerunner", "feinter"]
grp("GEN A (770001 n=6)", gens, 6, 770001, "genA")
grp("GEN B (333733 n=6)", gens, 6, 333733, "genB")
grp("ELITE A (888001 n=6)", elites, 6, 888001, "elA")
grp("ELITE B (6102462 n=6)", elites, 6, 6102462, "elB")
