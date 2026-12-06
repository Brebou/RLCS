"""Fan-exchange ledger: why do our fans land ~0 while theirs land?

For every fan-landing (dmg cluster >=55) on either side, snapshot the
geometry ~0.2 s BEFORE the hits (the fire moment): distance, both speeds,
both radial velocities along the firing line, firer's aim alignment,
target's alignment back, and the target's strafe direction flip rate.
Also: fire-denial census - decisions where a fan would have been
well-aimed (alignment > 0.9, dist < 8, cd_mg == 0) but we held fire.
"""
import sys
import math

sys.path.insert(0, "/workspace/github__Brebou__RLCS/PythonAI")
sys.path.insert(0, "/workspace/lab")
from analyze_mva2 import trace_match  # noqa: E402


def _align(a, mv):
    ax, ay = a[2], a[3]
    n = math.hypot(ax, ay) or 1.0
    ax, ay = ax / n, ay / n
    return ax * mv[0] + ay * mv[1]


def events(rows):
    """Collapse consecutive damage rows into events; snapshot fire-time state."""
    out = []
    i = 0
    n = len(rows)
    while i < n:
        r = rows[i]
        if r["dmg"] < 55.0 and r["edmg"] < 55.0:
            i += 1
            continue
        ev_rows = []
        if r["me"] is None or r["en"] is None:
            i += 1
            continue
        mine = r["dmg"] >= 55.0
        while i < n and rows[i]["me"] is not None and \
                ((rows[i]["dmg"] >= 55.0) == mine) and \
                (rows[i]["dmg"] >= 55.0 or rows[i]["edmg"] >= 55.0):
            ev_rows.append(rows[i])
            i += 1
        tot = sum(x["dmg"] if mine else x["edmg"] for x in ev_rows)
        t0 = ev_rows[0]["t"]
        # fire moment ~ flight time back (bullets 17 u/s)
        d0 = math.hypot(ev_rows[0]["en"][0] - ev_rows[0]["me"][0],
                        ev_rows[0]["en"][1] - ev_rows[0]["me"][1])
        t_fire = t0 - min(d0 / 17.0 + 0.1, 0.7)
        ref = None
        for x in rows:
            if x["t"] >= t_fire:
                ref = x
                break
        if ref is None or ref["me"] is None:
            continue
        me, en = ref["me"], ref["en"]
        dx, dy = en[0] - me[0], en[1] - me[1]
        d = math.hypot(dx, dy) or 1e-6
        ux, uy = dx / d, dy / d
        a = ref["act"]
        ea = ref["en_act"]
        aimg = _align(a, (ux, uy))
        eaimg = _align(ea, (-ux, -uy))
        mspd = math.hypot(a[0], a[1])
        espd = math.hypot(ea[0], ea[1])
        mrad = a[0] * ux + a[1] * uy
        erad = ea[0] * (-ux) + ea[1] * (-uy)
        mtan = abs(a[0] * (-uy) + a[1] * ux)
        etan = abs(ea[0] * uy + ea[1] * (-ux))
        out.append(dict(side="WE_TAKE" if mine else "WE_DEAL", t=t0,
                        dmg=tot, d_fire=d, aimg=round(aimg, 2),
                        eaimg=round(eaimg, 2), mspd=round(mspd, 2),
                        espd=round(espd, 2), mrad=round(mrad, 2),
                        erad=round(erad, 2), mtan=round(mtan, 2),
                        etan=round(etan, 2),
                        cd_mg=ref["cds"][0], en_cd_mg=ref["en_cds"][0]))
    return out


def denial_census(rows):
    n_could = 0
    n_fired = 0
    bands = {}
    for r in rows:
        if r["me"] is None or r["en"] is None:
            continue
        me, en = r["me"], r["en"]
        dx, dy = en[0] - me[0], en[1] - me[1]
        d = math.hypot(dx, dy) or 1e-6
        ux, uy = dx / d, dy / d
        a = r["act"]
        aimg = _align(a, (ux, uy))
        cd = r["cds"][0]
        band = "0-2" if d < 2 else ("2-4" if d < 4 else ("4-6" if d < 6 else ("6-8" if d < 8 else "8+")))
        if cd == 0.0 and aimg > 0.9 and d < 8.0:
            key = (band, "fired" if a[4] > 0 else "held")
            bands[key] = bands.get(key, 0) + 1
            n_could += 1
            n_fired += a[4] > 0
    return n_could, n_fired, bands


if __name__ == "__main__":
    seeds = [int(s) for s in sys.argv[1:]] or [324633725, 457175122, 290876774,
                                               659577592, 986507084, 960721250]
    tot = {"WE_TAKE": 0, "WE_DEAL": 0}
    bands = {}
    denial = [0, 0]
    band_deny = {}
    for s in seeds:
        rows, outcome, hp, ehp = trace_match(s, False, "middle", "mva2")
        evs = events(rows)
        nc, nf, b = denial_census(rows)
        denial[0] += nc
        denial[1] += nf
        for k, v in b.items():
            band_deny[k] = band_deny.get(k, 0) + v
        print(f"--- seed {s} {outcome} hp {hp:.0f}/{ehp:.0f}")
        for e in evs:
            tot[e["side"]] += e["dmg"]
            if e["dmg"] < 55:
                continue
            print(f"  {e['side']:8} t={e['t']:6.2f} dmg={e['dmg']:5.0f} d={e['d_fire']:5.2f} "
                  f"aim={e['aimg']:+.2f}/{e['eaimg']:+.2f} spd={e['mspd']:.1f}/{e['espd']:.1f} "
                  f"rad={e['mrad']:+.1f}/{e['erad']:+.1f} tan={e['mtan']:.1f}/{e['etan']:.1f} "
                  f"cd={e['cd_mg']:.1f}/{e['en_cd_mg']:.1f}")
    print(f"\nTOTAL taken={tot['WE_TAKE']:.0f} dealt={tot['WE_DEAL']:.0f} over {len(seeds)} games")
    print(f"could-fire decisions: {denial[0]}, fired {denial[1]} ({100.0*denial[1]/max(denial[0],1):.0f}%)")
    for k in sorted(band_deny):
        print("  band", k[0], k[1], band_deny[k])
