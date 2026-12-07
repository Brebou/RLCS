"""Round-5 miner: WHERE does the advantage flip?

For each game: lead(t) = cumulative dealt - cumulative taken. Find the largest
sustained lead drops (the collapse windows) and snapshot our state BEFORE the
drop begins (onset - 1.0 s .. onset): distance band, gun/dash/shield state on
both sides, zone/edge position, movement mode, and what the drop consisted of.
"""
import sys, math, json
sys.path.insert(0, "/workspace/github__Brebou__RLCS/research/lab")
sys.path.insert(0, "/workspace/lab")
from analyze_mva2 import trace_match, attribute, classify_mv  # noqa: E402

SEEDS = [655685736, 224869948, 266444376, 901343304, 366160512, 760196520,
         974910255, 79440665, 82485139, 618601103, 401035100, 342248275]

def collapse_windows(rows, win=2.5, topk=2):
    """Largest lead drops over a `win`-second sliding window."""
    ts = [r["t"] for r in rows]
    lead = []
    c = 0.0
    for r in rows:
        c += r["edmg"] - r["dmg"]
        lead.append(c)
    out = []
    i = 0
    for i in range(len(rows)):
        j = i
        while j < len(rows) and rows[j]["t"] - rows[i]["t"] < win:
            j += 1
        j -= 1
        if j > i:
            out.append((lead[i] - lead[j], rows[i]["t"], rows[j]["t"]))
    out.sort(reverse=True)
    picked = []
    for drop, t0, t1 in out:
        if all(abs(t0 - p[1]) > 2.0 for p in picked):
            picked.append((drop, t0, t1))
        if len(picked) >= topk:
            break
    return picked, lead[-1]

def state_at(rows, t):
    best = None
    for r in rows:
        if r["t"] <= t and r["me"] and r["en"]:
            best = r
        elif r["t"] > t:
            break
    return best

def profile(rows, t0, t1):
    """Our state in [t0-1.0, t0] and the damage mix in [t0, t1]."""
    pre = [r for r in rows if t0 - 1.0 <= r["t"] <= t0]
    drop = [r for r in rows if t0 <= r["t"] <= t1]
    s = state_at(rows, t0)
    if not s or not s["me"] or not s["en"]:
        return None
    d = math.hypot(s["en"][0] - s["me"][0], s["en"][1] - s["me"][1])
    zx, zy = s["zone"]
    marge = min(zx - abs(s["me"][0]), zy - abs(s["me"][1]))
    edge = min(13.28 - abs(s["me"][0]), 7.28 - abs(s["me"][1]))
    # net radial drift over the pre-window
    drift = 0.0
    if len(pre) >= 2:
        p0, p1 = pre[0], pre[-1]
        dd0 = math.hypot(p0["en"][0] - p0["me"][0], p0["en"][1] - p0["me"][1])
        dd1 = math.hypot(s["en"][0] - s["me"][0], s["en"][1] - s["me"][1])
        drift = dd1 - dd0
    mv_modes = {}
    for r in pre:
        m = classify_mv(r)
        mv_modes[m] = mv_modes.get(m, 0) + 1
    dmg_mix = {}
    for r in drop:
        a = attribute(r)
        dmg_mix[a] = dmg_mix.get(a, 0.0) + r["dmg"]
    modes = sorted(mv_modes.items(), key=lambda kv: -kv[1])
    return dict(
        t_onset=round(t0, 2), drop=round(t1 - t0, 2),
        dist=round(d, 2), drift=round(drift, 2), marge=round(marge, 2),
        edge=round(edge, 2), out_zone=sum(1 for r in pre if r["out_zone"]),
        mv="+".join(f"{m}:{n}" for m, n in modes[:2]),
        my_mg=round(s["cds"][0], 2), my_da=round(s["cds"][3], 2), my_sh=round(s["cds"][2], 2),
        en_mg=round(s["en_cds"][0], 2), en_da=round(s["en_cds"][3], 2),
        en_speed=round(s["en_speed"], 1),
        mix=", ".join(f"{k}:{round(v)}" for k, v in sorted(dmg_mix.items(), key=lambda kv: -kv[1])))

all_events = []
for seed in SEEDS:
    rows, outcome, hp, ehp = trace_match(seed, False, "middle", "mva2")
    dealt = sum(r["edmg"] for r in rows)
    taken = sum(r["dmg"] for r in rows)
    wins, final_lead = collapse_windows(rows)
    print(f"== seed {seed}: {outcome} dealt {dealt:.0f} taken {taken:.0f} lead {final_lead:+.0f}")
    for drop, t0, t1 in wins:
        p = profile(rows, t0, t1)
        if p:
            p["seed"] = seed
            p["drop_total"] = round(drop)
            all_events.append(p)
            print(json.dumps(p))
json.dump(all_events, open("/tmp/round5_events.json", "w"))

print("\n--- aggregate at collapse onset ---")
from collections import Counter
mix = Counter()
mv = Counter()
band = Counter()
for e in all_events:
    for part in e["mix"].split(", "):
        k = part.rsplit(":", 1)[0]
        mix[k] += int(part.rsplit(":", 1)[1])
    mv[e["mv"].split("+")[0].split(":")[0]] += 1
    d = e["dist"]
    band["knife<2.6" if d < 2.6 else ("band2.6-4" if d < 4 else ("mid4-7" if d < 7 else "far7+"))] += 1
print("damage mix in collapses:", dict(mix))
print("movement mode at onset:", dict(mv))
print("distance band at onset:", dict(band))
oob = sum(1 for e in all_events if e["out_zone"] > 0)
print(f"out-of-zone during pre-window: {oob}/{len(all_events)}")
edge = sum(1 for e in all_events if e["edge"] < 1.5)
print(f"within 1.5 u of arena edge: {edge}/{len(all_events)}")
cold = sum(1 for e in all_events if e["my_mg"] > 0.4)
print(f"our gun cold (>0.4) at onset: {cold}/{len(all_events)}")
dashdown = sum(1 for e in all_events if e["my_da"] > 0.05)
print(f"our dash not ready at onset: {dashdown}/{len(all_events)}")
