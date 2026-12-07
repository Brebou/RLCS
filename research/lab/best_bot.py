"""BEST - mva2 v14 core + Vulture/middle grafted algorithms.

Different kind, not another v14 copy: the reference bot's proven movement
economy (band discipline, fire licensing, 12-frame 5-cap local search) keeps
command; the grafts add the two middle algorithms that deterministic testing
validated and that v14 structurally lacks:

  1. Warhead shoot-down stream (vulture interceptor, in best_agent.py):
     gun-ready fire at the closing-triangle lead plus a live-stream bend;
     the knife fire economy is untouched (intercept window 2.2-7.0 u vs the
     anti-tank license < 3.6 u), our own round's guidance is preserved.

  2. FM forward-model rollout planner (middle's structural edge, X4 family):
     24 caps x 60 frames worst-case HP pricing with the archetype-matched
     enemy ensemble; the anchor cap's two nearest neighbours win only on a
     decisive 8 HP margin, every 2nd hot decision, non-desperate states.
     Complements (never duplicates) v14's own short-horizon search: 24
     candidates vs 5, 1.0 s horizon vs 0.2 s, warhead lanes priced.

Deterministic per match (rng rewound, FM shield ledger cleared).
"""
import math
import os
import random
import sys

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, os.path.join(_REPO, "PythonAI"))

from mva2_bot import Mva2Bot  # noqa: E402  (bridge stub + native adapter)

from best_agent import ParticipantAgent as _BestAgent  # noqa: E402

from agents.middle.policy import CANDS, NDIR, fm_overlay  # noqa: E402

ZONE_END = 40.0
ZONE_DPS = 50.0


def _middle_view(v):
    """lab view -> vulture/middle view (the format fm_overlay consumes).

    Round-7 fix: the first BestBot passed the raw lab view and fm_overlay's
    v["me"] raised KeyError inside the try/except - the FM graft was a
    silent no-op in every pre-fix A/B. Mirrors vulture_lab.act's conversion."""
    ebullets = [b[:4].tolist() for b, o in
                zip(v["bullets"], v["bullet_owner"]) if o == 1]
    mbullets = [b[:4].tolist() for b, o in
                zip(v["bullets"], v["bullet_owner"]) if o == 0]
    emissiles, mmissiles = [], []
    for mi, (m, o) in enumerate(zip(v["missiles"], v["missile_owner"])):
        (emissiles if o == 1 else mmissiles).append(
            m[:4].tolist() + [float(v["missile_armed"][mi])])
    obb = []
    for w in v["walls"]:
        r = w[4]
        obb.append([w[0], w[1], w[2], w[3], math.cos(r), math.sin(r), 0.0])
    for s, o in zip(v["shields"], v["shield_owner"]):
        r = s[4]
        obb.append([s[0], s[1], s[2], s[3], math.cos(r), math.sin(r),
                    1.0 if o == 1 else 2.0])
    return dict(frame=v["frame"], t=v["t"], me=v["self"], en=v["enemy"],
                ebullets=ebullets, mbullets=mbullets, emissiles=emissiles,
                mmissiles=mmissiles, obb=obb,
                zhx=v["zone"][0], zhy=v["zone"][1], outcome=v["outcome"])


class BestBot(Mva2Bot):
    """act(v) contract identical to the other lab bots."""

    def __init__(self):
        super().__init__()
        self.agent = _BestAgent()
        if os.environ.get("VULTURE_BEST_MHOLD", "0") == "1":
            self.agent.p["missile_timing"] = True
        if os.environ.get("VULTURE_BEST_MUR", "0") == "1":
            self.agent.p["missile_mur"] = True
        self._fm_seen = {}
        self._n = 0

    def reset_match(self):
        super().reset_match()
        self._fm_seen = {}
        self._n = 0

    def act(self, v):
        self._n += 1
        out = super().act(v)
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return out
        # for ledger shields: remember first-seen frame (FM age pricing)
        for row in v["shields"]:
            key = (round(row[0], 2), round(row[1], 2))
            if key not in self._fm_seen:
                self._fm_seen[key] = v["frame"]

        if os.environ.get("VULTURE_BEST_FM", "0") != "1":
            return out
        try:
            dist = math.hypot(en["x"] - me["x"], en["y"] - me["y"])
            lead = me["hp"] - en["hp"]
            desperate = (-lead) > ZONE_DPS * max(ZONE_END - v["t"], 0.0) + 60.0
            ms_inbound = bool(v["missiles"]) and any(
                v["missile_owner"][i] != 0
                and math.hypot(v["missiles"][i][0] - me["x"],
                               v["missiles"][i][1] - me["y"]) < 12.0
                for i in range(len(v["missiles"])))
            hot = (en["cd_mg"] < 1.9 or ms_inbound or dist < 7.0)
            if not hot or desperate or dist > 7.5 or self._n % 2:
                return out
            pen = fm_overlay(_middle_view(v), self._fm_seen, frames=60)
            # X4 NEIGHBOR-LOCAL SWAP: anchor = nearest 24-cap to v14's cap
            a = min(range(NDIR),
                    key=lambda j: -(
                        CANDS[j][0] * out[0] + CANDS[j][1] * out[1]))
            bc, bi = pen[a], a
            for k in (1, -1, 2, -2):
                j = (a + k) % NDIR
                if pen[j] < bc - 8.0:
                    bc, bi = pen[j], j
            if bi != a:
                out[0], out[1] = CANDS[bi]
        except Exception:
            pass
        return out
