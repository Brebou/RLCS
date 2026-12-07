"""Per-decision trace + aggregate analytics: my bot vs mva2 (opponent reference).

Every decision is recorded; every HP swing is attributed (enemy bullets /
enemy missile / own missile splash / zone bleed / ship collision).  Produces
(a) an event timeline per game and (b) cross-game action statistics.
"""
import sys
import math
import numpy as np

sys.path.insert(0, "/workspace/github__Brebou__RLCS/PythonAI")
sys.path.insert(0, "/workspace/lab")
from lab import Client, view_from_raw, DECISION_INTERVAL  # noqa: E402
from runner import swap_view  # noqa: E402
from botreg import import_bot  # noqa: E402

V_B = 17.0


def inbound_bullets(view, pad_t=0.6, hit_r=0.75):
    """Enemy bullets that will pass within hit_r of me within pad_t seconds."""
    me = view["self"]
    if me is None:
        return []
    out = []
    for b, own in zip(view["bullets"], view["bullet_owner"]):
        if own != 1:
            continue
        rx, ry = me["x"] - b[0], me["y"] - b[1]
        v2 = b[2] ** 2 + b[3] ** 2
        if v2 < 1.0:
            continue
        tca = (rx * b[2] + ry * b[3]) / v2
        if tca < -0.1 or tca > pad_t:
            continue
        miss = abs(rx * b[3] - ry * b[2]) / math.sqrt(v2)
        if miss < hit_r:
            out.append((tca, miss))
    return out


def inbound_missiles(view):
    me = view["self"]
    if me is None:
        return []
    out = []
    for m, own, armed in zip(view["missiles"], view["missile_owner"], view["missile_armed"]):
        if own != 1:
            continue
        d = math.hypot(m[0] - me["x"], m[1] - me["y"])
        out.append((d, bool(armed)))
    return out


def trace_match(seed, side_right, a_name, b_name, aparams=None):
    abot = import_bot((a_name, aparams or {}))
    bbot = import_bot((b_name, {}))
    c = Client()
    raw = c.reset(seed=seed, self_on_right=side_right)
    my_team = 1 if side_right else 0
    view = view_from_raw(raw, my_team)
    rows = []
    last_hp = 1000.0
    last_ehp = 1000.0
    while not (view["done"] or view["outcome"] != "Ongoing"):
        pre = view
        ib = inbound_bullets(pre)
        im = inbound_missiles(pre)
        a_me = abot.act(pre)
        a_en = bbot.act(swap_view(pre))
        raw = c.step(a_me, a_en, DECISION_INTERVAL)
        view = view_from_raw(raw, my_team)
        dmg = last_hp - (view["self"]["hp"] if view["self"] else 0)
        edmg = last_ehp - (view["enemy"]["hp"] if view["enemy"] else 0)
        last_hp = view["self"]["hp"] if view["self"] else 0.0
        last_ehp = view["enemy"]["hp"] if view["enemy"] else 0.0
        me, en = view["self"], view["enemy"]
        zx, zy = view["zone"]
        row = dict(
            t=view["t"], frame=view["frame"], dmg=dmg, edmg=edmg, hp=last_hp, ehp=last_ehp,
            me=(me["x"], me["y"]) if me else None, en=(en["x"], en["y"]) if en else None,
            act=[float(x) for x in a_me], en_act=[float(x) for x in a_en],
            cds=(me["cd_mg"], me["cd_ms"], me["cd_sh"], me["cd_da"]) if me else None,
            en_cds=(en["cd_mg"], en["cd_ms"], en["cd_sh"], en["cd_da"]) if en else None,
            n_ib=len(ib), min_ib=min((t for t, m in ib), default=9.0),
            n_im=len(im), im_armed=any(a for d, a in im), im_min=min((d for d, a in im), default=99.0),
            im_preflight=any((not a) for d, a in im),
            out_zone=bool(me and (abs(me["x"]) > zx or abs(me["y"]) > zy)),
            zone=(zx, zy), n_eb=int((view["bullet_owner"] == 1).sum()),
            en_speed=math.hypot(en["vx"], en["vy"]) if en else 0.0,
        )
        rows.append(row)
    c.close()
    return rows, view["outcome"], last_hp, last_ehp


def attribute(row):
    if row["dmg"] <= 0.5:
        return None
    d = row["dmg"]
    if 2.0 < d < 5.0:
        return "zone"
    if d >= 300:
        if row["im_min"] < 2.0:
            return "missile"
        return "missile?"
    if row["min_ib"] < 0.35 or row["n_ib"] > 0:
        return "bullets"
    if row["im_min"] < 2.5:
        return "missile-splash"
    return "other"


def classify_mv(row):
    a = row["act"]
    if row["me"] is None or row["en"] is None:
        return "dead"
    mx, my = row["me"]
    ex, ey = row["en"]
    dx, dy = ex - mx, ey - my
    d = math.hypot(dx, dy) or 1e-6
    ux, uy = dx / d, dy / d
    mv = (a[0], a[1])
    n = math.hypot(*mv)
    if n < 0.1:
        return "hold"
    mv = (mv[0] / n, mv[1] / n)
    rad = mv[0] * ux + mv[1] * uy
    if rad > 0.4:
        return "approach"
    if rad < -0.4:
        return "retreat"
    return "strafe"


def game_report(rows, outcome, seed, verbose=True):
    ev = []
    for r in rows:
        att = attribute(r)
        if att:
            ev.append((r["t"], "TAKE", att, r["dmg"], r["hp"], r["ehp"]))
        if r["edmg"] > 0.5:
            att2 = ("my-missile" if r["act"][5] else "my-bullets") if r["edmg"] > 50 else "chip"
            ev.append((r["t"], "DEAL", att2, r["edmg"], r["hp"], r["ehp"]))
    n_act = {"approach": 0, "retreat": 0, "strafe": 0, "hold": 0, "dead": 0}
    mg_dec = ms_dec = sh_dec = da_dec = 0
    out_zone_dec = 0
    first_take = next((e for e in ev if e[1] == "TAKE"), None)
    for r in rows:
        n_act[classify_mv(r)] += 1
        a = r["act"]
        mg_dec += a[4] > 0
        ms_dec += a[5] > 0
        sh_dec += a[6] > 0
        da_dec += a[7] > 0
        out_zone_dec += r["out_zone"]
    print(f"--- seed {seed} OUTCOME={outcome}")
    print(f"  decisions={len(rows)} mv: {n_act}  buttons: mg={mg_dec} ms={ms_dec} sh={sh_dec} da={da_dec}  out_zone={out_zone_dec}")
    if first_take:
        print(f"  first damage taken: t={first_take[0]:.2f} {first_take[2]} ({first_take[3]:.0f} hp) -> hp {first_take[4]:.0f}/{first_take[5]:.0f}")
    for e in ev:
        print(f"    t={e[0]:6.2f} {e[1]} {e[2]:>14} -{e[3]:6.1f}  hp {e[4]:6.1f}/{e[5]:6.1f}")
    return ev


if __name__ == "__main__":
    seeds = [int(s) for s in sys.argv[1:]] or [12345]
    for seed in seeds:
        rows, outcome, hp, ehp = trace_match(seed, False, "middle", "mva2")
        game_report(rows, outcome, seed)
