"""Round-4 miner: for every damage cluster taken, find the ENEMY'S EXACT FIRE TICK
(cd_mg transition to ~120) and snapshot both sides' state at that tick.
No timing estimation: the fire tick is read off the recorded cooldowns.
"""
import sys, math, json
sys.path.insert(0, "/workspace/github__Brebou__RLCS/research/lab")
sys.path.insert(0, "/workspace/lab")
from analyze_mva2 import trace_match  # noqa: E402

SEEDS = [655685736, 224869948, 266444376, 901343304, 366160512, 760196520]

def clusters(rows, thr=55.0):
    """Damage-taken clusters >= thr within a 0.6 s gap; returns (t_start, t_end, total, d_at_first_hit)."""
    out = []
    cur = None
    for r in rows:
        if r["dmg"] <= 0.5:
            continue
        if cur is None or r["t"] - cur["t_end"] > 0.6:
            if cur is not None:
                out.append(cur)
            cur = dict(t_start=r["t"], t_end=r["t"], total=0.0, d=None)
        cur["t_end"] = r["t"]
        cur["total"] += r["dmg"]
        if cur["d"] is None and r["me"] and r["en"]:
            cur["d"] = math.hypot(r["en"][0] - r["me"][0], r["en"][1] - r["me"][1])
    if cur is not None:
        out.append(cur)
    return [c for c in out if c["total"] >= thr]

def fire_tick(rows, idx, window=2.2):
    """Scan back from cluster-start row idx for enemy cd_mg jump low->2.0 s (burst fired)."""
    for j in range(idx, max(0, idx - 140), -1):
        cd = rows[j]["en_cds"][0]
        prev = rows[j - 1]["en_cds"][0] if j > 0 else 99.0
        if cd >= 1.9 and prev <= 0.2:
            return j
        if rows[idx]["t"] - rows[j]["t"] > window:
            break
    return None

def da_state(cd_da):
    if cd_da <= 0.05:
        return "ready"
    if cd_da >= 0.55:
        return "just-spent"
    return "recovering"

events = []
for seed in SEEDS:
    rows, outcome, hp, ehp = trace_match(seed, False, "middle", "mva2")
    dealt = sum(r["edmg"] for r in rows)
    taken = sum(r["dmg"] for r in rows)
    print(f"== seed {seed}: {outcome} dealt {dealt:.0f} taken {taken:.0f} rows {len(rows)}")
    from analyze_mva2 import attribute
    for cl in clusters(rows):
        att = attribute(next(r for r in rows if r["t"] >= cl["t_start"] - 1e-9))
        i0 = next(i for i, r in enumerate(rows) if r["t"] >= cl["t_start"] - 1e-9)
        j = fire_tick(rows, i0)
        if j is None:
            events.append(dict(seed=seed, t=cl["t_start"], total=cl["total"], fire="not-found", att=att))
            continue
        f = rows[j]
        # our dash activity in the 0.7 s before THEIR fire tick
        dashed_recent = any(r["act"][7] > 0.5 for r in rows[max(0, j - 42):j])
        dt_fire = f["t"] - cl["t_start"]
        d_fire = math.hypot(f["en"][0] - f["me"][0], f["en"][1] - f["me"][1]) if f["me"] and f["en"] else -1
        ev = dict(seed=seed, t=round(cl["t_start"], 2), total=round(cl["total"], 0),
                  fire_t=round(f["t"], 2), flight=round(dt_fire, 2), d_fire=round(d_fire, 2),
                  my_da=da_state(f["cds"][3]), my_da_cd=round(f["cds"][3], 2),
                  my_mg_cd=round(f["cds"][0], 2), my_sh_cd=round(f["cds"][2], 2),
                  dashed_before=round((f["t"] - max((r["t"] for r in rows[max(0, j - 42):j] if r["act"][7] > 0.5), default=-9)), 2),
                  en_mg=round(f["en_cds"][0], 2), en_da=round(f["en_cds"][3], 2),
                  my_dmg_last1s=round(sum(r["dmg"] for r in rows[max(0, j - 60):j]), 0),
                  att=att)
        events.append(ev)
        print(json.dumps(ev))

json.dump(events, open("/tmp/round4_events.json", "w"))
print("\n--- pattern totals ---")
from collections import defaultdict
agg = defaultdict(lambda: [0, 0.0])
for e in events:
    if e.get("fire") == "not-found":
        k = "fire-not-found"
    else:
        k = f"da={e['my_da']},dashed_before={'y' if e['dashed_before'] <= 0.7 else 'n'}"
    agg[k][0] += 1
    agg[k][1] += e["total"]
for k, (n, tot) in sorted(agg.items(), key=lambda kv: -kv[1][1]):
    print(f"{k}: {n} events, {tot:.0f} dmg")
