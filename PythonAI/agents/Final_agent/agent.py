"""
FINAL_AGENT — ParticipantAgent for the Automathon bridge.

Round-9 ship: the mva2 v14 reference policy verbatim (core.py) behind the
battle-tested bridge adapter (native vulture view, optional Middle FM
overlay), with every experimental graft measured under the deterministic
harness and shipped OFF. Round 9 root-caused all prior measurement noise:
v14's 2.8 ms clock guard in the micro-sim local search is nondeterministic
under CPU contention (orphaned Headless servers), worth sigma ~3-5 wins/60
- it had been swamping every A/B. With VULTURE_TEST_DET=1 the guard is
lifted on both sides and the same config reproduces exactly (28/60 twice,
identical per-seed outcomes and damage totals).

Causal round-9 verdicts (60 games/arm, deterministic, vs mva2):
  clean v14 core            32/60   <- shipped
  + warhead shoot-down      28/60   real -4; re-rolls 30/60 games
  + dash-landing intercept  26/60   real -6
  + warhead death-save      28/60   inert: 0 activations (gate needs
        sim_missile to predict a direct hit, but the traced killing rounds
        arrive via wall-AOE detonation, which sim_missile never models)
  + unarmed-dud hug v2      11/60   catastrophic
  vs middle (clean core)    54/60   (90%)

Kill switches (all default OFF; env "1" re-enables for research):
  VULTURE_BEST_SD (shoot-down), VULTURE_BEST_FM (Middle FM overlay),
  VULTURE_BEST_DLI/DLI2/DUD/DUDV2/MHOLD/WHARD (targeted grafts),
  VULTURE_TEST_DET (deterministic test mode).

The docstring in core.py is the reference author's, extended with the
graft-by-graft forensics record (rounds 7-9).
"""

import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import math

from bridge.datatypes import GameState, AIAction, FixedVector2

from .core import ParticipantAgent as _CoreAgent
from agents.middle.policy import CANDS, NDIR, fm_overlay

FM_FRAMES = 60
FM_MARGIN = 8.0
ZONE_END = 40.0
ZONE_DPS = 50.0


def _f(x):
    try:
        return float(x)
    except Exception:
        return 0.0


class ParticipantAgent:
    def __init__(self):
        self.core = _CoreAgent()
        self._fm_seen = {}
        self._n = 0
        self._last_team = None

    def _view(self, s: GameState) -> dict:
        me, en = s.SelfShip, s.EnemyShip
        my_team = me.Team if me is not None else self._last_team
        if my_team is not None:
            self._last_team = my_team

        def ship(b):
            if b is None:
                return None
            return dict(x=_f(b.Position.X), y=_f(b.Position.Y),
                        vx=_f(b.Velocity.X), vy=_f(b.Velocity.Y),
                        ax=_f(b.AimingDirection.X), ay=_f(b.AimingDirection.Y),
                        rot=_f(b.Rotation), hp=_f(b.Health),
                        maxhp=_f(b.MaxHealth),
                        cd_mg=int(b.MachineGunCooldownFramesLeft) / 60.0,
                        cd_ms=int(b.MissileCooldownFramesLeft) / 60.0,
                        cd_sh=int(b.ShieldCooldownFramesLeft) / 60.0,
                        cd_da=int(b.DashCooldownFramesLeft) / 60.0)

        mine = my_team if my_team is not None else ""
        ebullets, mbullets = [], []
        for b in s.BulletStates:
            row = [_f(b.Position.X), _f(b.Position.Y),
                   _f(b.Velocity.X), _f(b.Velocity.Y)]
            (ebullets if b.Owner != mine else mbullets).append(row)

        emissiles, mmissiles = [], []
        for m in s.MissileStates:
            row = [_f(m.Position.X), _f(m.Position.Y),
                   _f(m.Velocity.X), _f(m.Velocity.Y),
                   1.0 if getattr(m, "Armed", True) else 0.0]
            (emissiles if m.Owner != mine else mmissiles).append(row)

        obb = []
        for w in s.WallStates:
            r = _f(w.Rotation)
            obb.append([_f(w.Position.X), _f(w.Position.Y),
                        _f(w.Size.X) * 0.5, _f(w.Size.Y) * 0.5,
                        math.cos(r), math.sin(r), 0.0])
        for sh in s.ShieldStates:
            r = _f(sh.Rotation)
            obb.append([_f(sh.Position.X), _f(sh.Position.Y),
                        _f(sh.Size.X) * 0.5, _f(sh.Size.Y) * 0.5,
                        math.cos(r), math.sin(r),
                        2.0 if sh.Owner == mine else 1.0])

        return dict(
            frame=int(s.Frame), t=int(s.Frame) / 60.0,
            me=ship(me), en=ship(en),
            ebullets=ebullets, mbullets=mbullets,
            emissiles=emissiles, mmissiles=mmissiles,
            obb=obb,
            zhx=_f(s.ZoneHalfSize.X), zhy=_f(s.ZoneHalfSize.Y),
            outcome=getattr(s, "Outcome", None),
        )

    def get_action(self, state: GameState) -> AIAction:
        self._n += 1
        a = self.core.get_action(state)
        if os.environ.get("VULTURE_BEST_FM", "0") != "1":
            return a
        try:
            v = self._view(state)
            me, en = v["me"], v["en"]
            if me is None or en is None:
                return a
            for row in v["obb"]:
                if row[6] != 0.0:
                    key = (round(row[0], 2), round(row[1], 2))
                    if key not in self._fm_seen:
                        self._fm_seen[key] = v["frame"]
            dist = math.hypot(en["x"] - me["x"], en["y"] - me["y"])
            lead = me["hp"] - en["hp"]
            desperate = (-lead) > ZONE_DPS * max(ZONE_END - v["t"], 0.0) + 60.0
            ms_inbound = any(
                math.hypot(m[0] - me["x"], m[1] - me["y"]) < 12.0
                for m in v["emissiles"])
            hot = (en["cd_mg"] < 1.9 or ms_inbound or dist < 7.0)
            if not hot or desperate or dist > 7.5 or self._n % 2:
                return a
            pen = fm_overlay(v, self._fm_seen, frames=FM_FRAMES)
            mv = (a.MovingDirection.X, a.MovingDirection.Y)
            idx = max(range(NDIR),
                      key=lambda j: CANDS[j][0] * mv[0] + CANDS[j][1] * mv[1])
            bc, bi = pen[idx], idx
            for k in (1, -1, 2, -2):
                j = (idx + k) % NDIR
                if pen[j] < bc - FM_MARGIN:
                    bc, bi = pen[j], j
            if bi != idx:
                a.MovingDirection = FixedVector2(CANDS[bi][0], CANDS[bi][1])
        except Exception:
            pass
        return a
