"""Adapter: lab view -> native-like state for the verbatim mva_2 v14 opponent
reference (research/lab/opponents/mva2_agent.py). The opponent file is stored
verbatim and never edited; all bridging happens here."""
import os
import random
import sys
import types

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))


def _ensure_bridge():
    try:
        import bridge.datatypes  # noqa: F401
        return
    except Exception:
        pass
    bridge = types.ModuleType("bridge")
    datatypes = types.ModuleType("bridge.datatypes")

    class FixedVector2:
        def __init__(self, x=0.0, y=0.0):
            self.X = float(x)
            self.Y = float(y)

    class AIAction:
        def __init__(self, MovingDirection=None, AimingDirection=None,
                     MachineGun=False, Missile=False, Shield=False, Dash=False):
            self.MovingDirection = MovingDirection
            self.AimingDirection = AimingDirection
            self.MachineGun = MachineGun
            self.Missile = Missile
            self.Shield = Shield
            self.Dash = Dash

    datatypes.FixedVector2 = FixedVector2
    datatypes.AIAction = AIAction
    bridge.datatypes = datatypes
    sys.modules["bridge"] = bridge
    sys.modules["bridge.datatypes"] = datatypes


_ensure_bridge()

sys.path.insert(0, os.path.join(_HERE, "opponents"))
from mva2_agent import ParticipantAgent  # noqa: E402
import mva2_agent as _mva2_mod  # noqa: E402

if os.environ.get("VULTURE_TEST_DET", "0") == "1":
    _mva2_mod.perf_counter = lambda: 0.0


class _Vec:
    __slots__ = ("X", "Y")

    def __init__(self, x, y):
        self.X = float(x)
        self.Y = float(y)


class _Ship:
    __slots__ = ("Position", "Velocity", "AimingDirection", "Health", "MaxHealth", "Team",
                 "MachineGunCooldownFramesLeft", "MissileCooldownFramesLeft",
                 "ShieldCooldownFramesLeft", "DashCooldownFramesLeft")


class _Wall:
    __slots__ = ("Position", "Size", "Rotation")


class _Shield:
    __slots__ = ("Position", "Size", "Rotation", "Health", "Owner")


class _Bullet:
    __slots__ = ("Position", "Velocity", "Owner")


class _Missile:
    __slots__ = ("Position", "Velocity", "Owner", "Armed")


class _State:
    __slots__ = ("SelfShip", "EnemyShip", "ZoneHalfSize", "Frame", "WallStates",
                 "ShieldStates", "BulletStates", "MissileStates")


def _frames(sec):
    return int(round(sec * 60.0))


class Mva2Bot:
    """act(v) contract identical to the other lab bots."""

    def __init__(self):
        self.agent = ParticipantAgent()

    def reset_match(self):
        # per-match determinism: the pool caches bot instances across games,
        # so the agent's counters AND its spray rng must rewind to the
        # fresh-instance state or a seed's outcome depends on which games a
        # worker ran before it (measured: 2 W/L flips in 8 replayed seeds).
        self.agent._reset()
        self.agent.rng = random.Random(2026)

    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return np.zeros(8)

        def ship(s, team):
            w = _Ship()
            w.Position = _Vec(s["x"], s["y"])
            w.Velocity = _Vec(s["vx"], s["vy"])
            w.AimingDirection = _Vec(s["ax"], s["ay"])
            w.Health = s["hp"]
            w.MaxHealth = s["maxhp"]
            w.Team = team
            w.MachineGunCooldownFramesLeft = _frames(s["cd_mg"])
            w.MissileCooldownFramesLeft = _frames(s["cd_ms"])
            w.ShieldCooldownFramesLeft = _frames(s["cd_sh"])
            w.DashCooldownFramesLeft = _frames(s["cd_da"])
            return w

        walls = []
        for wx, wy, hl, ht, rot in v["walls"]:
            W = _Wall()
            W.Position = _Vec(wx, wy)
            W.Size = _Vec(2.0 * hl, 2.0 * ht)
            W.Rotation = float(rot)
            walls.append(W)

        shields = []
        for i, row in enumerate(v["shields"]):
            sx, sy, hl, ht, rot, hp = row
            S = _Shield()
            S.Position = _Vec(sx, sy)
            S.Size = _Vec(2.0 * hl, 2.0 * ht)
            S.Rotation = float(rot)
            S.Health = float(hp)
            S.Owner = int(v["shield_owner"][i])
            shields.append(S)

        bullets = []
        for i, row in enumerate(v["bullets"]):
            bx, by, bvx, bvy, _r = row
            B = _Bullet()
            B.Position = _Vec(bx, by)
            B.Velocity = _Vec(bvx, bvy)
            B.Owner = int(v["bullet_owner"][i])
            bullets.append(B)

        missiles = []
        for i, row in enumerate(v["missiles"]):
            mx, my, mvx, mvy, _rot, _r = row
            M = _Missile()
            M.Position = _Vec(mx, my)
            M.Velocity = _Vec(mvx, mvy)
            M.Owner = int(v["missile_owner"][i])
            M.Armed = bool(v["missile_armed"][i])
            missiles.append(M)

        st = _State()
        st.SelfShip = ship(me, 0)
        st.EnemyShip = ship(en, 1)
        st.ZoneHalfSize = _Vec(v["zone"][0], v["zone"][1])
        st.Frame = int(v["frame"])
        st.WallStates = walls
        st.ShieldStates = shields
        st.BulletStates = bullets
        st.MissileStates = missiles

        a = self.agent.get_action(st)
        out = np.zeros(8)
        out[0] = a.MovingDirection.X
        out[1] = a.MovingDirection.Y
        out[2] = a.AimingDirection.X
        out[3] = a.AimingDirection.Y
        out[4] = 1.0 if a.MachineGun else 0.0
        out[5] = 1.0 if a.Missile else 0.0
        out[6] = 1.0 if a.Shield else 0.0
        out[7] = 1.0 if a.Dash else 0.0
        return out
