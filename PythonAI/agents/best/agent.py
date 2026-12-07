"""
BEST — ParticipantAgent for the Automathon bridge.

The synthesis bot (round 7): mva2 v14 keeps command of movement and fire
(band discipline, fire licensing, 12-frame micro-sim local search); two
deterministic, globally-correct grafts add what the reference bot
structurally lacks:

  1. Warhead shoot-down stream (core.py, Vulture-validated trait):
     gun-ready fire at the closing-triangle lead onto inbound warheads
     (2.2-7.0 u, ti <= 1.3 s), plus live-stream bend while the intercept
     window is open; our own launch is suppressed during an active
     intercept. The reference bot answers rounds only with dash/shield.
  2. FM forward-model overlay (this file, Middle's structural edge, X4
     family): 24-cap x 60-frame worst-case HP pricing via the C planner
     (agents/middle/vulture_fm.c). Default OFF: once the view-conversion
     bug was fixed and the overlay actually fired, it scored 29/60 vs mva2
     and 54/60 vs middle - both BELOW the overlay-off arm (34/60, 56/60).
     It duplicates v14's own 12-frame micro-sim local search at coarser
     fidelity (model ensemble vs true sim) and overrules better-priced
     decisions. VULTURE_BEST_FM=1 re-enables it for research.

Clean-harness A/B (60 games each, workers=1, orphan servers reaped;
FM overlay off, i.e. the shipped default):
  vs mva2   34/60 (57%), ledger +51 (mirror floor 28/60)
  vs middle 56/60 (93%), ledger +434

Round-7 note: an earlier lab adapter passed the raw lab view to fm_overlay
and the KeyError was swallowed - the FM graft contributed nothing there.
This bridge adapter builds the native vulture view directly, so the overlay
is wired correctly from the start.

Round-9 correction: the 34/60 and 56/60 figures above were noise-contaminated
(v14's 2.8 ms clock guard is nondeterministic under CPU contention). Under
the deterministic harness the shoot-down graft is a real -4 (28/60 vs 32/60
clean) and is now default OFF, matching agents/Final_agent; see core.py
docstring for the full causal record.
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
