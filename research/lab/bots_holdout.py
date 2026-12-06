"""Held-out opponents for generalization testing.

NEVER used in any trace, wedge derivation, bench, or round-robin.  Each
implements a global strategy absent from the tuning population.  Used
ONLY to test whether a brain's improvement generalizes or is
population-overfit.
"""
import math
import numpy as np

import sys
sys.path.insert(0, "/workspace/lab")
from bots import act, unit, BULLET_SPEED, MISSILE_SPEED, DASH_SPEED
from lab import segment_blocked

ZONE_END = 40.0

STOP = np.zeros(8)


def _lead(me, en, speed=BULLET_SPEED, iters=3):
    u = unit((en["x"] - me["x"], en["y"] - me["y"]))
    muz = (me["x"] + u[0] * 0.7, me["y"] + u[1] * 0.7)
    tgt = np.array([en["x"], en["y"]])
    for _ in range(iters):
        L = ((tgt[0] - muz[0]) ** 2 + (tgt[1] - muz[1]) ** 2) ** 0.5
        t = L / speed
        tgt = np.array([en["x"] + en["vx"] * t, en["y"] + en["vy"] * t])
    return unit((tgt[0] - me["x"], tgt[1] - me["y"]))


class HoldoutOrbiter:
    """Fixed-radius circle around the arena centre, lead bursts, tangential
    dash on intrusion.  Movement style absent from the pool."""
    def _reset(self):
        self.ang = 0.0

    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        if v["frame"] == 0:
            self.ang = math.atan2(me["y"], me["x"])
        zx, zy = v["zone"]
        # orbit radius tracks the shrinking rect (stay inside, stay moving)
        r = 0.55 * min(zx, zy)
        cx, cy = math.cos(self.ang), math.sin(self.ang)
        px, py = me["x"], me["y"]
        pr = max(math.hypot(px, py), 1e-6)
        # target point: current angle, desired radius
        tx, ty = px / pr * r, py / pr * r
        # tangential advance
        tang = (-py / pr, px / pr)
        rad = (tx - px, ty - py)
        rl = max(math.hypot(*rad), 1e-6)
        m = (tang[0] * 0.8 + rad[0] / rl * 0.5,
             tang[1] * 0.8 + rad[1] / rl * 0.5)
        d = math.hypot(en["x"] - me["x"], en["y"] - me["y"])
        if d < 4.0:
            u = unit((me["x"] - en["x"], me["y"] - en["y"]))
            m = (u[0] * 0.7 + tang[0] * 0.5, u[1] * 0.7 + tang[1] * 0.5)
        aim = _lead(me, en)
        clear = not segment_blocked(me["x"], me["y"], en["x"], en["y"],
                                    v["walls"], v["shields"], 0.15)
        fire = me["cd_mg"] <= 1e-6 and clear and d < 14.0
        ms = me["cd_ms"] <= 1e-6 and 4.0 < d < 12.0 and clear
        dash = me["cd_da"] <= 1e-6 and d < 3.0
        self.ang += 0.05
        return act(unit(m), aim, fire, ms, 0, dash)


class HoldoutSiege:
    """Advances behind a redeployed fence, warheads over the fence.
    Shield-walker: no pool bot advances permanently behind its own picket."""
    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        d = math.hypot(en["x"] - me["x"], en["y"] - me["y"])
        u = unit((en["x"] - me["x"], en["y"] - me["y"]))
        zx, zy = v["zone"]
        # advance to ~6.5 of the enemy, else hold the siege line
        m = (0, 0)
        if d > 7.0:
            m = (u[0] * 0.55, u[1] * 0.55)
        elif d < 5.0:
            m = (-u[0] * 0.5, -u[1] * 0.5)
        # stay inside the shrinking rect
        if abs(me["x"]) > zx - 2.0 or abs(me["y"]) > zy - 2.0:
            m = (-me["x"] / max(abs(me["x"]), 1e-6) * 0.5,
                 -me["y"] / max(abs(me["y"]), 1e-6) * 0.5)
        aim = _lead(me, en)
        clear = not segment_blocked(me["x"], me["y"], en["x"], en["y"],
                                    v["walls"], v["shields"], 0.15)
        fire = me["cd_mg"] <= 1e-6 and clear and d < 15.0
        ms = me["cd_ms"] <= 1e-6 and d > 3.0
        sh = me["cd_sh"] <= 1e-6 and d < 14.0
        return act(m, aim, fire, ms, sh, 0)


class HoldoutJinker:
    """Chaos dash-rusher: closes with 3-sign LCG jinks, point-blank bursts,
    dash-spam on approach.  Unpredictable attacker style absent from pool."""
    def _reset(self):
        self.lcg = 12345

    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        if v["frame"] == 0:
            self.lcg = 12345
        self.lcg = (self.lcg * 1103515245 + 12345) & 0x7fffffff
        d = math.hypot(en["x"] - me["x"], en["y"] - me["y"])
        u = unit((en["x"] - me["x"], en["y"] - me["y"]))
        perp = (-u[1], u[0])
        js = ((self.lcg % 3) - 1) * 0.9
        m = (u[0] * 0.9 + perp[0] * js, u[1] * 0.9 + perp[1] * js)
        zx, zy = v["zone"]
        if abs(me["x"]) > zx - 1.5 or abs(me["y"]) > zy - 1.5:
            m = (-me["x"] / max(abs(me["x"]), 1e-6) * 0.7,
                 -me["y"] / max(abs(me["y"]), 1e-6) * 0.7)
        aim = _lead(me, en, iters=1)
        clear = not segment_blocked(me["x"], me["y"], en["x"], en["y"],
                                    v["walls"], v["shields"], 0.15)
        fire = me["cd_mg"] <= 1e-6 and (clear or d < 2.0)
        dash = me["cd_da"] <= 1e-6 and 1.0 < d < 6.5 and (self.lcg % 100) < 40
        return act(unit(m), aim, fire, 0, 0, dash)


HOLDOUTS = {"orbiter": HoldoutOrbiter, "siege": HoldoutSiege,
            "jinker": HoldoutJinker}
