"""Vulture vs whole deck on FRESH seeds — the generalization-gap probe."""
import sys
import time
sys.path.insert(0, "/workspace/lab")
from runner2 import run_matrix

ROSTER = ["sentinel", "striker", "stonewall", "harasser", "edgerunner",
          "feinter", "joker", "tumbler", "warden", "cross",
          "dummy", "rush", "turtle", "kite", "missilespam", "dancer",
          "shutter", "ghost", "farmer", "vice"]

SEEDS = [101, 202, 303, 404, 505, 606]   # fresh, not from any bench set


def main():
    jobs, meta = [], []
    for name in ROSTER:
        for s in SEEDS:
            for right in (False, True):
                meta.append((name, s, right))
                jobs.append((("Vulture", {}), (name, {}), s * 1000003 + s, right))
    t0 = time.time()
    res = run_matrix(jobs, workers=4)
    byname = {}
    for (name, s, right), r in zip(meta, res):
        byname.setdefault(name, []).append(r)
    tot_w = tot = 0
    loss_rows = []
    for name in ROSTER:
        rs = byname[name]
        w = sum(1 for r in rs if r["outcome"] == "Win")
        tot_w += w; tot += len(rs)
        bad = [(int(r["right"]), r["outcome"], round(r["hp_me"]), round(r["hp_en"]),
                r["seed"]) for r in rs if r["outcome"] != "Win"]
        if bad:
            print(f"{name:11s} {w}/{len(rs)}  {bad}", flush=True)
            loss_rows.append((name, bad))
    print(f"TOTAL {tot_w}/{tot}  wall {time.time()-t0:.0f}s", flush=True)
    with open("/tmp/gap.txt", "w") as f:
        for name, bad in loss_rows:
            f.write(f"{name} {bad}\n")


if __name__ == "__main__":
    main()
