"""Full per-decision dump: every action, both bots, threats annotated."""
import sys
import math

sys.path.insert(0, "/workspace/github__Brebou__RLCS/PythonAI")
sys.path.insert(0, "/workspace/lab")
from analyze_mva2 import trace_match, inbound_bullets, inbound_missiles  # noqa: E402


def cardinal(a):
    x, y = a[0], a[1]
    n = math.hypot(x, y)
    if n < 0.1:
        return "··"
    x, y = x / n, y / n
    dirs = ["→", "↗", "↑", "↖", "←", "↙", "↓", "↘"]
    k = int(round(math.atan2(y, x) / (math.pi / 4))) % 8
    return dirs[k]


def fmt(row):
    me, en = row["me"], row["en"]
    a = row["act"]
    ea = row["en_act"]
    d = math.hypot(en[0] - me[0], en[1] - me[1]) if me and en else 0
    btn = f"{'G' if a[4] else '.'}{'M' if a[5] else '.'}{'S' if a[6] else '.'}{'D' if a[7] else '.'}"
    ebtn = f"{'G' if ea[4] else '.'}{'M' if ea[5] else '.'}{'S' if ea[6] else '.'}{'D' if ea[7] else '.'}"
    tags = []
    if row["n_ib"]:
        tags.append(f"INB{row['n_ib']}@{row['min_ib']:.2f}s")
    if row["n_im"]:
        tags.append(f"MIS{row['im_min']:.1f}u{'+A' if row['im_armed'] else '-a'}")
    if row["out_zone"]:
        tags.append("OUTZONE")
    if row["dmg"] > 0.5:
        tags.append(f"TK-{row['dmg']:.0f}")
    if row["edmg"] > 0.5:
        tags.append(f"HIT{row['edmg']:.0f}")
    cd = row["cds"]
    ecd = row["en_cds"]
    return (f"t={row['t']:6.2f} d={d:5.2f} hp={row['hp']:6.1f}/{row['ehp']:6.1f} "
            f"mv={cardinal(a)} aim={cardinal(a[2:4])} [{btn}] cds={cd[0]:.1f},{cd[1]:.1f},{cd[2]:.1f},{cd[3]:.1f} "
            f"| en mv={cardinal(ea)} [{ebtn}] ecds={ecd[0]:.1f},{ecd[1]:.1f},{ecd[2]:.1f},{ecd[3]:.1f} "
            f"me=({me[0]:5.1f},{me[1]:5.1f}) en=({en[0]:5.1f},{en[1]:5.1f}) {' '.join(tags)}")


if __name__ == "__main__":
    seed = int(sys.argv[1])
    side_right = bool(int(sys.argv[2])) if len(sys.argv) > 2 else False
    t0 = float(sys.argv[3]) if len(sys.argv) > 3 else 0.0
    t1 = float(sys.argv[4]) if len(sys.argv) > 4 else 999.0
    rows, outcome, hp, ehp = trace_match(seed, side_right, "middle", "mva2")
    print(f"seed {seed} OUTCOME={outcome} hp={hp:.0f}/{ehp:.0f}")
    for r in rows:
        if t0 <= r["t"] <= t1:
            print(fmt(r))
