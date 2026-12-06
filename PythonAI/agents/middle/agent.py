"""
MIDDLE — ParticipantAgent for the Automathon bridge.

The synthesis flagship (population round 6): Vulture's full stack — C-scored
hierarchical heuristics, trace-hardened overlays, missile/dash ladders — plus
the C forward-model planner ALWAYS ON (fm=True, fm_dash_base=True). The planner
rollouts 24 directions x 4 enemy policies over a 1 s horizon (~0.98 us/frame)
and vetoes death-class commitments; that structural edge is what separates
Middle (124/126 in the population round-robin) from Vulture (122/126).

Structure:
  vulture_core.c   C hot path (movement scorer)  — compiled once at import
  vulture_fm.c     C forward model + rollout planner — compiled if no .so
  policy.py        hierarchy (HUNT/BRAWL/ZONE) + forecast + FM overlay
  agent.py (this)  bridge adapter: GameState -> plain view -> action tuple ->
                   AIAction.  Pure-Python fallback if no C compiler exists.

Memory is disabled (VULTURE_NO_MEM) — never load-bearing, deterministic.

Structure:
  vulture_core.c   C hot path (movement scorer)  — compiled once at import
  policy.py        hierarchy (HUNT/BRAWL/ZONE) + forecast + persistent memory
  agent.py (this)  bridge adapter: GameState -> plain view -> action tuple ->
                   AIAction.  Pure-Python fallback if no C compiler exists.
"""

import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import math

from bridge.datatypes import GameState, AIAction, FixedVector2

from .policy import Vulture


def _f(x):
    try:
        return float(x)
    except Exception:
        return 0.0


class ParticipantAgent:
    def __init__(self):
        # memory OFF: deterministic, nothing written, nothing loaded
        os.environ.setdefault("VULTURE_NO_MEM", "1")
        self.brain = Vulture(fm=True, fm_dash_base=True)
        self._last_team = None

    # ---- GameState -> plain view ------------------------------------------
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
                   _f(m.Velocity.X), _f(m.Velocity.Y)]
            (emissiles if m.Owner != mine else mmissiles).append(row)

        obb = []
        for w in s.WallStates:
            r = _f(w.Rotation)
            obb.append([_f(w.Position.X), _f(w.Position.Y),
                        _f(w.Size.X) * 0.5, _f(w.Size.Y) * 0.5,
                        math.cos(r), math.sin(r), 0.0])
        for sh in s.ShieldStates:
            r = _f(sh.Rotation)
            # shields: Size=(LENGTH=1.5, HEIGHT=0.2) are FULL lengths
            # (BoxCollider uses Width/2) -> true half-extents = Size * 0.5
            row = [_f(sh.Position.X), _f(sh.Position.Y),
                   _f(sh.Size.X) * 0.5, _f(sh.Size.Y) * 0.5,
                   math.cos(r), math.sin(r),
                   2.0 if sh.Owner == mine else 1.0]
            obb.append(row)

        return dict(
            frame=int(s.Frame), t=int(s.Frame) / 60.0,
            me=ship(me), en=ship(en),
            ebullets=ebullets, mbullets=mbullets,
            emissiles=emissiles, mmissiles=mmissiles,
            obb=obb,
            zhx=_f(s.ZoneHalfSize.X), zhy=_f(s.ZoneHalfSize.Y),
            outcome=s.Outcome,
        )

    # ---- action tuple -> AIAction ------------------------------------------
    def get_action(self, state: GameState) -> AIAction:
        v = self._view(state)
        a = self.brain.decide(v)
        return AIAction(
            MovingDirection=FixedVector2(a[0], a[1]),
            AimingDirection=FixedVector2(a[2], a[3]),
            MachineGun=bool(a[4]),
            Missile=bool(a[5]),
            Shield=bool(a[6]),
            Dash=bool(a[7]),
        )
