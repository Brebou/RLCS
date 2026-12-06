import sys
sys.path.insert(0, "/workspace/lab")
from roundrobin import ROSTER, build_jobs
from runner2 import run_matrix
jobs, meta = build_jobs(ROSTER, 1)
res = run_matrix(jobs, workers=4, progress=True)
with open("/tmp/rr_fresh.rows", "w") as f:
    for (a,b,s,r), rr in zip(meta, res):
        f.write(f"{a:11s} vs {b:11s} seed={s} R={int(r)} {rr['outcome']:5s} hp {rr['hp_me']:.0f}/{rr['hp_en']:.0f} frames {rr['frames']}\n")
old = {}
for line in open("/tmp/rr.txt.rows"):
    p = line.split()
    old[(p[0], p[2], int(p[3].split("=")[1]), int(p[4].split("=")[1]))] = line.strip()
diff = same = err = 0
for (a,b,s,r), rr in zip(meta, res):
    if rr["outcome"] == "Error":
        err += 1; continue
    key = (a,b,s,int(r))
    new = f"{a:11s} vs {b:11s} seed={s} R={int(r)} {rr['outcome']:5s} hp {rr['hp_me']:.0f}/{rr['hp_en']:.0f} frames {rr['frames']}"
    if key not in old:
        diff += 1
    elif old[key] == new:
        same += 1
    else:
        diff += 1
        if diff <= 12:
            print("DIFF old:", old[key]); print("      new:", new)
print(f"same={same} diff={diff} err={err} total={len(meta)}")
seen = {}; dups = 0
for (a,b,s,r), rr in zip(meta, res):
    if rr["outcome"] == "Error": continue
    sig = (rr["outcome"], round(rr["hp_me"]), round(rr["hp_en"]), rr["frames"])
    if sig in seen and seen[sig] != (a,b,s,int(r)):
        dups += 1
    seen[sig] = (a,b,s,int(r))
print("duplicate-signature pairs in fresh batch:", dups)
