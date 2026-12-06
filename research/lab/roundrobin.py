"""Round-robin tournament of the whole population (+ Vulture anchor).

Field data for the self-improvement loop: who beats whom, margins, and
patterned-loss lists.  One persistent pool, ~2 seeds per pairing-side.
"""
import sys
import time
import zlib
import numpy as np
from collections import defaultdict

sys.path.insert(0, "/workspace/lab")
from runner2 import run_matrix

ROSTER = ["sentinel", "striker", "stonewall", "harasser", "edgerunner",
          "feinter", "joker", "tumbler", "warden", "cross",
          "dummy", "rush", "turtle", "kite", "missilespam", "dancer",
          "shutter", "ghost", "farmer", "vice", "middle"]


def build_jobs(roster, seeds_per_side=1, include_anchor=("Vulture", {})):
    names = roster + ([a[0] for a in [include_anchor]] if include_anchor else [])
    jobs = []
    meta = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            # stable pairing seed: str hash() is per-process randomized
            # (PYTHONHASHSEED) - raw hash() re-rolls the whole tournament
            # every run, making round-over-round deltas meaningless
            rng = np.random.RandomState(
                zlib.crc32(f"{a}|{b}".encode()) % (2 ** 31))
            for s in range(seeds_per_side):
                seed = int(rng.randint(1, 2 ** 30))
                for right in (False, True):
                    meta.append((a, b, seed, right))
                    jobs.append(((a, {}), (b, {}), seed, right))
    return jobs, meta


def main(roster=None, seeds_per_side=1, out="/tmp/rr.txt"):
    roster = roster or ROSTER
    names = roster + (["Vulture"] if True else [])
    jobs, meta = build_jobs(roster, seeds_per_side)
    t0 = time.time()
    res = run_matrix(jobs, workers=4, progress=True)
    # full audit trail: every non-Win row with frames, so phantom rows
    # (worker corruption) can be told from real losses post-hoc
    with open(out + ".rows", "w") as f:
        for (a, b, seed, right), r in zip(meta, res):
            f.write(f"{a:11s} vs {b:11s} seed={seed} R={int(right)} "
                    f"{r['outcome']:5s} hp {r['hp_me']:.0f}/{r['hp_en']:.0f} "
                    f"frames {r['frames']}\n")
    # results from A's perspective; res[i] corresponds to meta[i] with specA=a
    wins = defaultdict(int)
    games = defaultdict(int)
    margin = defaultdict(float)
    losses = defaultdict(list)
    for (a, b, seed, right), r in zip(meta, res):
        o = r["outcome"]
        hp_me, hp_en = float(r["hp_me"]), float(r["hp_en"])
        if o == "Error":
            continue
        # PHANTOM FILTER: worker corruption surfaces as a full match that
        # ends absurdly fast with the loser at exactly 0 and the winner at
        # (near) full hull - solo replays of the same seed win comfortably.
        # Replay any such row once and trust the replay.
        if (r["frames"] < 300 and (hp_me <= 1.0 or hp_en <= 1.0)
                and max(hp_me, hp_en) > 900.0):
            from runner2 import _job
            r2 = _job((( a, {}), (b, {}), seed, right))
            if r2["outcome"] != "Error":
                res[res.index(r)] = r2
                r = r2
                hp_me, hp_en = float(r["hp_me"]), float(r["hp_en"])
                o = r["outcome"]
        games[a] += 1; games[b] += 1
        m = hp_me - hp_en
        margin[a] += m
        margin[b] -= m
        if o == "Win":
            wins[a] += 1
            losses[b].append((a, seed, int(right), round(hp_en), round(hp_me)))
        else:
            wins[b] += 1
            losses[a].append((b, seed, int(right), round(hp_me), round(hp_en)))
    order = sorted(names, key=lambda n: -(wins[n] / max(games[n], 1)))
    lines = [f"ROUND-ROBIN  n_g={seeds_per_side}  wall={time.time()-t0:.0f}s",
             f"{'bot':12s} {'W/G':>5s} {'avgMarg':>8s}  worst beaters"]
    for n in order:
        lines.append(f"{n:12s} {wins[n]}/{games[n]:<3d} {margin[n]/max(games[n],1):8.1f}  "
                     f"{sorted(losses[n], key=lambda x: x[3])[:4]}")
    txt = "\n".join(lines)
    print(txt)
    with open(out, "w") as f:
        f.write(txt + "\n")


if __name__ == "__main__":
    main()
