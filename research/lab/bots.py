"""Bots for Automathon 1.0.0. action = [movx,movy,aimx,aimy, mg,missile,shield,dash] (floats, buttons >0)."""
import numpy as np
import math
from lab import ARENA_X, ARENA_Y, segment_blocked

SHIP_R = 0.419
BULLET_SPEED = 17.0
MISSILE_SPEED = 9.0
SHIP_SPEED = 7.0
DASH_SPEED = 25.0

STOP = np.zeros(8)


def act(mv, aim, mg=0, ms=0, sh=0, da=0):
    a = np.zeros(8)
    a[0], a[1], a[2], a[3] = mv[0], mv[1], aim[0], aim[1]
    a[4], a[5], a[6], a[7] = mg, ms, sh, da
    return a


def unit(v):
    n = (v[0] * v[0] + v[1] * v[1]) ** 0.5
    if n < 1e-9:
        return (0.0, 0.0)
    return (v[0] / n, v[1] / n)


# =====================================================================
# Baseline opponents (representative archetypes)
# =====================================================================

class RushBot:
    """Official rush_bot semantics - plus the JAVELIN SHOULDER-CHECK (traced
    vs missilespam 1046600570: closed INTO a converging warhead, ate 600 at
    t=1.5 while the dash sat ready).  The bull no longer blind-spams the
    dash: when a warhead's terminal approach converges on him, the ONE dash
    is spent side-stepping it (9 immunity frames at impact).  Point-blank
    warheads are holstered - an unarmed missile is a dud."""
    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        dx, dy = en["x"] - me["x"], en["y"] - me["y"]
        d2 = dx * dx + dy * dy
        n = d2 ** 0.5
        if n < 1e-6:
            u = (1.0, 0.0)
        else:
            u = (dx / n, dy / n)
        # JAVELIN CHECK: armed steel converging inside 1.7u with impact in
        # (0.04, 0.55) s -> side-step dash across the rail
        steel = None
        for m, own in zip(v["missiles"], v["missile_owner"]):
            if own != 1:
                continue
            sp = max((m[2] ** 2 + m[3] ** 2) ** 0.5, 1e-6)
            mux, muy = m[2] / sp, m[3] / sp
            rel = (me["x"] - m[0]) * mux + (me["y"] - m[1]) * muy
            if rel <= 0:
                continue
            cpa2 = (m[0] + mux * rel - me["x"]) ** 2 + (m[1] + muy * rel - me["y"]) ** 2
            tau = rel / sp
            if cpa2 < 3.0 ** 2:
                steel = (mux, muy, cpa2, tau)
                if cpa2 < 1.7 ** 2 and 0.04 < tau < 0.55 and me["cd_da"] <= 1e-6:
                    return act((-muy, mux), u, me["cd_mg"] <= 1e-6, 0,
                               me["cd_sh"] <= 1e-6 and n < 9, 1)
        # the blind charge-dash is SPENT CAPITAL: never burn it while steel
        # is inbound (traced vs missilespam 1046600570: cd_da=0.45 at
        # impact - the dodge can never fire if the dash is spammed on cd),
        # and angle the charge across the rail while the warhead closes
        if steel is not None:
            mux, muy, cpa2, tau = steel
            px_, py_ = -muy, mux
            s_ = 1.0 if ((me["x"] * py_ - me["y"] * px_) > 0) else -1.0
            m = (u[0] * 0.6 + px_ * s_ * 0.8, u[1] * 0.6 + py_ * s_ * 0.8)
            return act(m, u, me["cd_mg"] <= 1e-6,
                       1 if (me["cd_ms"] <= 1e-6 and n > 4.0) else 0,
                       me["cd_sh"] <= 1e-6, 0)
        m = u if d2 > 2 * 2 else (-u[0], -u[1])
        return act(m, u, me["cd_mg"] <= 1e-6,
                   1 if (me["cd_ms"] <= 1e-6 and n > 4.0) else 0,
                   me["cd_sh"] <= 1e-6, me["cd_da"] <= 1e-6)


class DummyShooter:
    """TURRET RETROFIT (traced vs missilespam 798721233: ate a 600 warhead at
    t=7.5 with shield unused and cd_mg firing at raw bore).  Still an
    emplacement - it never walks off its pad - but a turret mounts a real
    fire director: velocity-lead traverse, a shivering mount that breaks
    guided convergence, an AA fence that owns the shield vs an inbound
    warhead, and the howitzer for targets that hide beyond fan range."""
    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        d = max(((en["x"] - me["x"]) ** 2 + (en["y"] - me["y"]) ** 2) ** 0.5, 1e-6)
        # lead the traverse (3 fixed-point iterations, the fort solver)
        tgt = np.array([en["x"], en["y"]])
        for _ in range(3):
            L = ((tgt[0] - me["x"]) ** 2 + (tgt[1] - me["y"]) ** 2) ** 0.5
            t = L / BULLET_SPEED
            tgt = np.array([en["x"] + en["vx"] * t, en["y"] + en["vy"] * t])
        aim = unit((tgt[0] - me["x"], tgt[1] - me["y"]))
        # micro-traverse: the mount shivers, never translates - a guided
        # warhead re-steering toward a moving point converges slower, and
        # burst brackets aimed at the old pad land behind
        ph = v["t"] * 3.1
        mv = (0.22 * np.sin(ph), 0.22 * np.cos(ph * 0.7))
        # AA fence: steel in the air outranks steel on the bore
        sh = ms = 0
        for m, own in zip(v["missiles"], v["missile_owner"]):
            if own != 1:
                continue
            sp = max((m[2] ** 2 + m[3] ** 2) ** 0.5, 1e-6)
            ux_, uy_ = m[2] / sp, m[3] / sp
            rel = (me["x"] - m[0]) * ux_ + (me["y"] - m[1]) * uy_
            if rel <= 0:
                continue
            cpa2 = (m[0] + ux_ * rel - me["x"]) ** 2 + (m[1] + uy_ * rel - me["y"]) ** 2
            if cpa2 < 1.8 ** 2 and me["cd_sh"] <= 1e-6:
                sh = 1
                aim = (ux_, uy_)          # fence lies across the rail
                break
        # the howitzer: anything holding beyond fan reach earns a warhead
        ms = 1 if (me["cd_ms"] <= 1e-6 and d > 7.0) else 0
        return act(mv, aim, me["cd_mg"] <= 1e-6, ms, sh, 0)


class KiteBot:
    """Keeps ~9-11 units, lead-fires bursts, retreats on approach."""
    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        dx, dy = en["x"] - me["x"], en["y"] - me["y"]
        d = (dx * dx + dy * dy) ** 0.5
        u = unit((dx, dy))
        perp = (-u[1], u[0])
        sign = 1.0 if (v["frame"] // 60) % 2 == 0 else -1.0
        if d < 9.0:
            m = (-u[0] + 0.3 * perp[0] * sign, -u[1] + 0.3 * perp[1] * sign)
        else:
            m = (0.35 * perp[0] * sign, 0.35 * perp[1] * sign)
        # CRENELLATED RETREAT: a retreat that crosses the shrinking rect's
        # edge is a bleed sentence - the kiter dies pinned at the boundary
        # while the chaser holds the interior.  But a pure orbit at the
        # edge surrendered the retreat speed and got shredded (traced
        # RR v12: L=84 -> 93, every predator 6/6).  Slide ALONG the
        # inside of the rect edge instead: keep the tangential part of
        # the retreat, drop only the outward normal - the ring stays
        # inside and the range keeps opening.
        zx, zy = v["zone"]
        nx, ny = me["x"] + m[0] * 1.2, me["y"] + m[1] * 1.2
        if nx > zx - 1.5 and m[0] > 0: m = (0.0, m[1])
        if nx < -(zx - 1.5) and m[0] < 0: m = (0.0, m[1])
        if ny > zy - 1.5 and m[1] > 0: m = (m[0], 0.0)
        if ny < -(zy - 1.5) and m[1] < 0: m = (m[0], 0.0)
        # lead
        muz = (me["x"] + u[0] * 0.7, me["y"] + u[1] * 0.7)
        tgt = np.array([en["x"], en["y"]])
        for _ in range(3):
            L = ((tgt[0] - muz[0]) ** 2 + (tgt[1] - muz[1]) ** 2) ** 0.5
            t = L / BULLET_SPEED
            tgt = np.array([en["x"] + en["vx"] * t, en["y"] + en["vy"] * t])
        aim = unit((tgt[0] - me["x"], tgt[1] - me["y"]))
        clear = not segment_blocked(muz[0], muz[1], tgt[0], tgt[1], v["walls"], v["shields"], 0.15)
        fire = me["cd_mg"] <= 1e-6 and clear and d < 16
        return act(unit(m), aim, fire, 0, 0, 0)


class MissileSpamBot:
    """Mid-range missile spam + bursts."""
    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        dx, dy = en["x"] - me["x"], en["y"] - me["y"]
        d = (dx * dx + dy * dy) ** 0.5
        u = unit((dx, dy))
        perp = (-u[1], u[0])
        sign = 1.0 if (v["frame"] // 45) % 2 == 0 else -1.0
        band = 9.0
        rad = d - band
        m = (u[0] * np.clip(rad, -1, 1) * 0.6 + perp[0] * 0.8 * sign, u[1] * np.clip(rad, -1, 1) * 0.6 + perp[1] * 0.8 * sign)
        muz = (me["x"], me["y"])
        tgt = np.array([en["x"], en["y"]])
        for _ in range(3):
            L = ((tgt[0] - muz[0]) ** 2 + (tgt[1] - muz[1]) ** 2) ** 0.5
            t = L / 17
            tgt = np.array([en["x"] + en["vx"] * t, en["y"] + en["vy"] * t])
        aim = unit((tgt[0] - me["x"], tgt[1] - me["y"]))
        # WARHEAD-RIDE (engine-true): the guided round steers toward the
        # SHOOTER'S AIM VECTOR at 0.04 rad/frame, so a wandering bore throws
        # the warhead into empty space; and a warhead flies at 9 u/s, not
        # the 17 u/s bullets lead with - spamming leads overshoot every
        # mover.  While our round is up, aim is steered from the WARHEAD's
        # own position at a missile-speed intercept; launches lead at 9.
        mine_ms = [mm for mm, ow in zip(v["missiles"], v["missile_owner"])
                   if len(v["missile_owner"]) and ow == 0] if len(v["missiles"]) else []
        if mine_ms:
            gx, gy = mine_ms[0][0], mine_ms[0][1]
            for _ in range(2):
                tau = ((en["x"] - gx) ** 2 + (en["y"] - gy) ** 2) ** 0.5 / 9.0
                gx = en["x"] + en["vx"] * tau
                gy = en["y"] + en["vy"] * tau
            aim = unit((gx - mine_ms[0][0], gy - mine_ms[0][1]))
        elif me["cd_ms"] <= 1e-6:
            tgt9 = np.array([en["x"], en["y"]])
            for _ in range(3):
                L9 = ((tgt9[0] - me["x"]) ** 2 + (tgt9[1] - me["y"]) ** 2) ** 0.5
                t9 = L9 / 9.0
                tgt9 = np.array([en["x"] + en["vx"] * t9, en["y"] + en["vy"] * t9])
            aim = unit((tgt9[0] - me["x"], tgt9[1] - me["y"]))
        clear = me["cd_ms"] <= 1e-6 and d >= 3.6 and not segment_blocked(muz[0], muz[1], en["x"], en["y"], v["walls"], v["shields"], 0.3)
        return act(unit(m), aim, me["cd_mg"] <= 1e-6 and d < 13, clear, 0, 0)


class TurtleBot:
    """Shield spam toward enemy + bursts from behind own wall."""
    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        u = unit((en["x"] - me["x"], en["y"] - me["y"]))
        my_shields = [r for r, o in zip(v["shields"], v["shield_owner"]) if len(v["shield_owner"]) and o == 0]
        # fire only if line clear of own shields
        muz = (me["x"] + u[0] * 0.7, me["y"] + u[1] * 0.7)
        tgt = np.array([en["x"], en["y"]])
        for _ in range(3):
            L = ((tgt[0] - muz[0]) ** 2 + (tgt[1] - muz[1]) ** 2) ** 0.5
            t = L / BULLET_SPEED
            tgt = np.array([en["x"] + en["vx"] * t, en["y"] + en["vy"] * t])
        aim = unit((tgt[0] - me["x"], tgt[1] - me["y"]))
        clear = not segment_blocked(muz[0], muz[1], tgt[0], tgt[1], v["walls"], my_shields, 0.15)
        d = ((en["x"] - me["x"]) ** 2 + (en["y"] - me["y"]) ** 2) ** 0.5
        # back toward zone center slowly if zone shrinking
        zx, zy = v["zone"]
        m = (0, 0)
        # FORT MARCH: the fortress must be inside the shrinking rect - the
        # old walk (-u*0.3) retreated AWAY FROM THE ENEMY, which outside
        # the rect means OUTWARD (traced vs kite 749439116: stood at
        # (-10,0) until t=13, then walked to x=-13.3 and bled 50/s dead).
        # March to the rect interior whenever outside it, from any time -
        # a turtle that plants early never pays bleed.
        if abs(me["x"]) > zx - 2.0 or abs(me["y"]) > zy - 2.0:
            mx0, my0 = -me["x"], -me["y"]
            ml = max((mx0 * mx0 + my0 * my0) ** 0.5, 1e-6)
            m = (mx0 / ml * 0.5, my0 / ml * 0.5)
        elif d < 4.0:
            # pressed at the fort: hold, the wall and burst do the work
            m = (0, 0)
        return act(m, aim, me["cd_mg"] <= 1e-6 and clear, 
                   1 if (me["cd_ms"] <= 1e-6 and d > 6.0) else 0,
                   me["cd_sh"] <= 1e-6 and d < 12, 0)


class DancerBot:
    """Strafes hard, dashes when threatened, bursts point-blankish."""
    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        dx, dy = en["x"] - me["x"], en["y"] - me["y"]
        d = (dx * dx + dy * dy) ** 0.5
        u = unit((dx, dy))
        perp = (-u[1], u[0])
        ph = v["t"] * 4.0
        # SHRINKING DANCE FLOOR (traced vs vice 845507022: pure tangential
        # strafe held d~13 for the whole match - every fan fenced at range,
        # dealt=0 - then the floor vanished and the dancer bled out pinned
        # at x=-13.3).  Two dance-true fixes: the dance BREATHES (closes on
        # the half-phase, so bursts land point-blank where fences cannot
        # reach), and every step off the shrinking floor's edge is danced
        # back IN, never zeroed - the figure keeps moving.
        sgn = np.sign(np.sin(ph))
        breath = np.sin(ph * 0.5)
        m = (perp[0] * 0.9 * sgn + u[0] * 0.55 * breath,
             perp[1] * 0.9 * sgn + u[1] * 0.55 * breath)
        zx, zy = v["zone"]
        if abs(me["x"]) > zx - 1.8:
            m = (-np.sign(me["x"]) * abs(m[0]), m[1])
        if abs(me["y"]) > zy - 1.8:
            m = (m[0], -np.sign(me["y"]) * abs(m[1]))
        tgt = np.array([en["x"] + en["vx"] * d / BULLET_SPEED, en["y"] + en["vy"] * d / BULLET_SPEED])
        aim = unit((tgt[0] - me["x"], tgt[1] - me["y"]))
        clear = not segment_blocked(me["x"], me["y"], tgt[0], tgt[1], v["walls"], v["shields"], 0.15)
        dash = me["cd_da"] <= 1e-6 and d < 7
        return act(m, aim, me["cd_mg"] <= 1e-6 and clear and d < 14, 0, 0, dash)


class ShutterBot:
    """Shield-cycler: picket wall facing the enemy; fires only through gaps in its own shutters,
    hides behind pickets during enemy bursts, re-angles pickets by slow orbiting."""
    def _reset(self):
        self.last_en_cd = 2.0
        self.en_fired_t = 99.0
        self.orbit_sign = 1.0
    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        if v["frame"] == 0:
            self._reset()
        if en["cd_mg"] > self.last_en_cd + 1.0:
            self.en_fired_t = v["t"]
        self.last_en_cd = en["cd_mg"]
        dx, dy = en["x"] - me["x"], en["y"] - me["y"]
        d = (dx * dx + dy * dy) ** 0.5
        u = unit((dx, dy))
        perp = (-u[1], u[0])
        if ((v["frame"] // 84) % 4) == 0:
            self.orbit_sign *= -1
        muz = (me["x"] + u[0] * 0.7, me["y"] + u[1] * 0.7)
        tgt = np.array([en["x"], en["y"]])
        for _ in range(3):
            L = ((tgt[0] - muz[0]) ** 2 + (tgt[1] - muz[1]) ** 2) ** 0.5
            t = L / BULLET_SPEED
            tgt = np.array([en["x"] + en["vx"] * t, en["y"] + en["vy"] * t])
        aim = unit((tgt[0] - me["x"], tgt[1] - me["y"]))
        my_sh = [r for r, o in zip(v["shields"], v["shield_owner"]) if len(v["shield_owner"]) and o == 0]
        open_line = not segment_blocked(muz[0], muz[1], tgt[0], tgt[1], v["walls"], my_sh, 0.12)
        threatened = self.en_fired_t < 1.2
        shield = me["cd_sh"] <= 1e-6 and (threatened or d < 5.0) and d < 11
        rad = np.clip((d - 4.8) / 2.0, -1, 1)
        m = (u[0] * rad * 0.6 + perp[0] * 0.55 * self.orbit_sign,
             u[1] * rad * 0.6 + perp[1] * 0.55 * self.orbit_sign)
        if threatened and d < 7:
            m = (-u[0] * 0.35 + perp[0] * 0.25 * self.orbit_sign, -u[1] * 0.35 + perp[1] * 0.25 * self.orbit_sign)
        if not open_line:
            m = (perp[0] * 0.8 * self.orbit_sign, perp[1] * 0.8 * self.orbit_sign)
        fire = me["cd_mg"] <= 1e-6 and open_line and d < 15
        return act(unit(m), aim, fire, 0, shield, 0)


class GhostBot:
    """Dash-ghost assassin: holds 5.5-7.5 with strafe, dash-in along move dir, bursts point-blank,
    dashes out to orbit. Never holds a band under fire."""
    def _reset(self):
        self.dash_in_t = 99.0
        self.orbit_sign = 1.0
    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        if v["frame"] == 0:
            self._reset()
        dx, dy = en["x"] - me["x"], en["y"] - me["y"]
        d = (dx * dx + dy * dy) ** 0.5
        u = unit((dx, dy))
        perp = (-u[1], u[0])
        speed = (me["vx"] ** 2 + me["vy"] ** 2) ** 0.5
        if speed > 12:
            self.dash_in_t = 0.0
        else:
            self.dash_in_t += 1 / 15
        if ((v["frame"] // 66) % 3) == 0:
            self.orbit_sign *= -1
        tgt = np.array([en["x"], en["y"]])
        for _ in range(3):
            L = ((tgt[0] - me["x"]) ** 2 + (tgt[1] - me["y"]) ** 2) ** 0.5
            t = L / BULLET_SPEED
            tgt = np.array([en["x"] + en["vx"] * t, en["y"] + en["vy"] * t])
        aim = unit((tgt[0] - me["x"], tgt[1] - me["y"]))
        clear = not segment_blocked(me["x"] + aim[0] * 0.7, me["y"] + aim[1] * 0.7,
                                    tgt[0], tgt[1], v["walls"], v["shields"], 0.12)
        dash = 0
        if self.dash_in_t < 0.20 or d < 2.2:
            # mid dash-in or point-blank: unload everything
            fire = me["cd_mg"] <= 1e-6
            missile = me["cd_ms"] <= 1e-6 and d > 3.0
            m = u
        else:
            can_kill = me["cd_da"] <= 1e-6 and me["cd_mg"] <= 0.4 and 3.2 < d < 5.6
            can_flee = me["cd_da"] <= 1e-6 and d < 2.6
            if can_kill:
                dash = 1
                m = u
            elif can_flee:
                dash = 1
                m = (-u[0], -u[1])
            else:
                rad = np.clip((d - 6.5) / 2.0, -1, 1)
                m = (u[0] * rad * 0.5 + perp[0] * 0.75 * self.orbit_sign,
                     u[1] * rad * 0.5 + perp[1] * 0.75 * self.orbit_sign)
            fire = me["cd_mg"] <= 1e-6 and clear and d < 14
            missile = me["cd_ms"] <= 1e-6 and clear and d > 3.6
        zx, zy = v["zone"]
        if v["t"] > 12 and (abs(me["x"]) > zx - 2 or abs(me["y"]) > zy - 2):
            # ROUND-4 fix (corner-bleed death, dummy 17954285 T: the old
            # escape -u pointed AWAY from the enemy = into the top-left
            # corner; the border stopped the hull at (-13.3, 7.3) and the
            # ghost bled 97->0 frozen while the zone closed).  A ghost
            # escapes by its legs, along the violated axis, inward.
            ox = abs(me["x"]) > zx - 2
            oy = abs(me["y"]) > zy - 2
            ix = -1.0 if me["x"] > 0 else 1.0
            iy = -1.0 if me["y"] > 0 else 1.0
            if ox and oy:
                m = (ix, iy)
            elif oy:
                m = (perp[0] * 0.6 * self.orbit_sign, iy)
            else:
                m = (ix, perp[1] * 0.6 * self.orbit_sign)
            m = unit(m)
            # deep-bleed dash: spend the legs on the re-entry, never
            # grind a wall corner (inward = away from the wall, so the
            # dash collision rule cannot re-pin us)
            if me["cd_da"] <= 1e-6 and (abs(me["x"]) > zx + 1.0
                                        or abs(me["y"]) > zy + 1.0):
                dash = 1
        return act(unit(m), aim, fire, missile, 0, dash)


class FarmerBot:
    """Zone farmer: camps the shrinking zone interior on the far side of centre, constant pickets
    when threatened, fires only inside threat range; wins the endgame HP race via zone bleed."""
    def _reset(self):
        self.last_en_cd = 2.0
        self.en_fired_t = 99.0
        self.last_x = None
        self.last_y = None
        self.last_t = 0.0
        self.stuck_t = 0.0
        self.plow_t = -9.0
        self.plow_v = (0.0, 0.0)
    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        if v["frame"] == 0:
            self._reset()
        if en["cd_mg"] > self.last_en_cd + 1.0:
            self.en_fired_t = v["t"]
        self.last_en_cd = en["cd_mg"]
        dx, dy = en["x"] - me["x"], en["y"] - me["y"]
        d = (dx * dx + dy * dy) ** 0.5
        u = unit((dx, dy))
        perp = (-u[1], u[0])
        zx, zy = v["zone"]
        # home: mirror of the enemy through centre, clamped well inside the zone
        hx = np.clip(-en["x"] * 0.25, -(zx - 2.0), zx - 2.0)
        hy = np.clip(-en["y"] * 0.25, -(zy - 2.0), zy - 2.0)
        mx, my = (0, 0)
        hd = ((hx - me["x"]) ** 2 + (hy - me["y"]) ** 2) ** 0.5
        if hd > 1.0:
            mx, my = ((hx - me["x"]) / hd * 0.6, (hy - me["y"]) / hd * 0.6)
        elif d < 4.5:
            mx, my = (perp[0] * 0.5, perp[1] * 0.5)
        else:
            # camped but NEVER a statue (harasser 202201384: we stood at
            # (-3,-0.6) for 12 s - zero movement, zero fire, zero shield -
            # and the enemy walked in at leisure and fanned us down 640->0
            # in 2.5 s): slow orbit around the home point so lead-aim has
            # to track us, and graze away from anything closing inside 10
            # - the pen fence stays at fan range, the zone clock is ours.
            sgn = 1.0 if (int(v["frame"] // 90) % 2) else -1.0
            mx, my = (perp[0] * 0.3 * sgn, perp[1] * 0.3 * sgn)
            if d < 10.0:
                mx -= u[0] * 0.45
                my -= u[1] * 0.45
        # THE PLOW (traced vs vice 690389849: wedged on the lintel tip at
        # (-7.30,-0.03) - commanded (0.35,+0) while wall contact zeroed the
        # velocity, frozen at (-7.98,0.01) forever, bled out post-40).
        # A plow that hits a rock goes around it: commanded motion with no
        # displacement means wedged - veer along the wall tangent, side
        # alternating, until the wheels turn again.
        dt_ = max(v["t"] - self.last_t, 1e-3)
        if abs(mx) + abs(my) > 0.2 and self.last_x is not None:
            moved = ((me["x"] - self.last_x) ** 2 + (me["y"] - self.last_y) ** 2) ** 0.5
            self.stuck_t = 0.0 if moved > 0.08 else self.stuck_t + dt_
            if self.stuck_t > 0.6:
                sp_ = max((mx * mx + my * my) ** 0.5, 1e-6)
                ux_, uy_ = mx / sp_, my / sp_
                s_ = 1.0 if (int(v["frame"] // 13) % 2) else -1.0
                self.plow_v = (uy_ * s_, -ux_ * s_)
                self.plow_t = v["t"]
                self.stuck_t = 0.0
        self.last_x, self.last_y, self.last_t = me["x"], me["y"], v["t"]
        if v["t"] - self.plow_t < 1.0:
            mx, my = self.plow_v
        muz = (me["x"] + u[0] * 0.7, me["y"] + u[1] * 0.7)
        tgt = np.array([en["x"], en["y"]])
        for _ in range(3):
            L = ((tgt[0] - muz[0]) ** 2 + (tgt[1] - muz[1]) ** 2) ** 0.5
            t = L / BULLET_SPEED
            tgt = np.array([en["x"] + en["vx"] * t, en["y"] + en["vy"] * t])
        aim = unit((tgt[0] - me["x"], tgt[1] - me["y"]))
        my_sh = [r for r, o in zip(v["shields"], v["shield_owner"]) if len(v["shield_owner"]) and o == 0]
        open_line = not segment_blocked(muz[0], muz[1], tgt[0], tgt[1], v["walls"], my_sh, 0.12)
        # fan-incoming: bullets on a rail that reaches us within 0.5 s
        # (cd-jump sniffing missed the cast entirely - cd_sh stayed 0.00
        # through a 660 HP fan death; the bullets themselves cannot lie)
        fan_in = False
        for btl, own in zip(v["bullets"], v["bullet_owner"]):
            if own != 1:
                continue
            sp = max((btl[2] ** 2 + btl[3] ** 2) ** 0.5, 1e-6)
            bx, by = btl[2] / sp, btl[3] / sp
            rel = (me["x"] - btl[0]) * bx + (me["y"] - btl[1]) * by
            if rel <= 0:
                continue
            lat = abs((me["x"] - btl[0]) * by - (me["y"] - btl[1]) * bx)
            if lat < 1.6 and rel / sp < 0.5:
                fan_in = True
                break
        threatened = self.en_fired_t < 1.0
        shield = me["cd_sh"] <= 1e-6 and d < 11 and (fan_in or threatened or d < 6 or v["t"] > 30)
        # shoot the herd when it stops moving: a fan at a 7 u/s orbiter
        # whiffs, and every whiff opens our reload window to a rhythm bot
        # (harasser 202201384: 60 damage dealt ALL GAME - we fed it)
        espeed = (en["vx"] ** 2 + en["vy"] ** 2) ** 0.5
        fire = (me["cd_mg"] <= 1e-6 and open_line and d < 12
                and (espeed < 6.0 or d < 5.0))
        # harvest shot: warheads are for the slow or the already-culling,
        # never a trade war with a spammer (the zone clock is our weapon)
        missile = (me["cd_ms"] <= 1e-6 and d > 5.0 and
                   (threatened or espeed < 1.5 or en["hp"] < 500.0))
        return act((mx, my), aim, fire, missile, shield, 0)


ALL_BASELINES = {"rush": RushBot, "dummy": DummyShooter, "kite": KiteBot,
                 "missilespam": MissileSpamBot, "turtle": TurtleBot, "dancer": DancerBot,
                 "shutter": ShutterBot, "ghost": GhostBot, "farmer": FarmerBot}


# =====================================================================
# Kestrel: full-spectrum heuristic
# =====================================================================

CAND_DIRS = [np.array([np.cos(a), np.sin(a)]) for a in np.linspace(0, 2 * np.pi, 16, endpoint=False)] + [np.zeros(2)]
ESC8 = [(np.cos(a), np.sin(a)) for a in np.linspace(0, 2 * np.pi, 8, endpoint=False)]


K_DEFAULTS = dict(
    d_band=7.0,          # preferred engagement distance
    hp_up=350,           # hp lead -> deny mode
    hp_down=-150,        # hp deficit -> all-in mode
    zone_margin=1.6,
    missile_min=4.0, missile_max=14.5, missile_axis_tol=0.15,
    bullet_cpa_dash=0.55, bullet_t_dash=0.32,
    bullet_cpa_threat=0.7,
    missile_cpa_threat=1.5,
    recede_close=4.6,
    strafe_tol=1.2,
    gun_range=15.0,
    poke_extra=2.5,
    corner_pen=800.0,
    border_pen=800.0,
    flank_bonus=260.0,
    shadow_bonus=300.0,
    los_keep=45.0,
    H=0.30,
)

CAND_DIRS = [np.array([np.cos(a), np.sin(a)]) for a in np.linspace(0, 2 * np.pi, 16, endpoint=False)] + [np.zeros(2)]
ESC8 = [(np.cos(a), np.sin(a)) for a in np.linspace(0, 2 * np.pi, 8, endpoint=False)]


def seg_hitted(px, py, qx, qy, rx, ry, rad):
    """min distance from segment p->q to point r (then compare to rad)."""
    dx, dy = qx - px, qy - py
    L2 = dx * dx + dy * dy
    if L2 < 1e-12:
        return ((rx - px) ** 2 + (ry - py) ** 2) ** 0.5
    t = ((rx - px) * dx + (ry - py) * dy) / L2
    t = min(max(t, 0.0), 1.0)
    cx, cy = px + dx * t, py + dy * t
    return ((rx - cx) ** 2 + (ry - cy) ** 2) ** 0.5


class Kestrel:
    """Mid-range dancer with enemy-intent adaptation."""

    def __init__(self, **kw):
        self.p = dict(K_DEFAULTS)
        self.p.update(kw)
        self.last_move = np.zeros(2)
        self.ms_fire_age = 99.0        # decisions since own missile launch
        self.enemy = dict(dsum=0.0, dn=0, burs=0, mis=0, shs=0, dash=0, prev_d=None, prev_hp=None,
                          closing=0.0, classify="unknown", shots_on_me=0)
        self.strafe_sign = 1.0
        self._sign_age = 0
        self.pinned_t = 0.0
        self._blocked_t = 0.0
        self._presteer = None
        self._en_dash_t = 99.0
        self.jink = 1.0
        self.jink_age = 99
        self.jink_mode = "t"
        self.rng = np.random.RandomState(7)
        self.gun_open_t = 0
        self.prev_en_sh = 0

    # ---------- enemy intent ----------
    def observe_enemy(self, v, dist):
        en = v["enemy"]
        e = self.enemy
        if e["prev_d"] is not None:
            dd = (e["prev_d"] - dist) / 0.0667 / 60 * 1.0  # rough closing rate u/s (per decision dt 4 frames)
            dd = (e["prev_d"] - dist) * 15.0
            e["closing"] = 0.7 * e["closing"] + 0.3 * float(np.clip(dd, -30, 30))
        e["prev_d"] = dist
        if en["cd_mg"] > 0.02 and en["cd_mg"] < 1.99:
            e["burs"] += 1
        if en["cd_ms"] > 0.02 and en["cd_ms"] < 1.49:
            e["mis"] += 1
        if en["cd_sh"] > 0.02 and en["cd_sh"] < 1.99:
            e["shs"] += 1
        if en["cd_da"] > 0.02 and en["cd_da"] < 0.69:
            e["dash"] += 1
        if e["dn"] < 40:
            e["dn"] += 1
        else:
            if e["classify"] == "unknown":
                n = float(e["dn"])
                if e["shs"] / n > 0.25:
                    e["classify"] = "turtle"
                elif e["closing"] > 4.0 and e["dash"] / n > 0.1:
                    e["classify"] = "rush"
                elif e["mis"] / n > 0.25:
                    e["classify"] = "missilespam"
                elif e["closing"] < -0.5:
                    e["classify"] = "kite"
                elif e["dash"] / n > 0.25:
                    e["classify"] = "dancer"
                else:
                    e["classify"] = "mid"

    def _match_reset(self, v):
        self.enemy = dict(dsum=0.0, dn=0, burs=0, mis=0, shs=0, dash=0, prev_d=None, prev_hp=None,
                          closing=0.0, classify="unknown", shots_on_me=0)
        self.strafe_sign = 1.0
        self._sign_age = 0
        self.pinned_t = 0.0
        self.ms_fire_age = 99.0
        self.last_move = np.zeros(2)
        # entropy opponent cannot predict from past matches of ours: hash the whole map layout
        h = 0
        for w in v.get("walls", []):
            h = (h * 1000003 + int(w[0] * 1024) + int(w[1] * 512) + int(w[2] * 128) + int(w[3] * 128)) % (2 ** 31)
        self.enemy = dict(dsum=0.0, dn=0, burs=0, mis=0, shs=0, dash=0, prev_d=None, prev_hp=None,
                          closing=0.0, classify="unknown", shots_on_me=0)
        self.strafe_sign = 1.0
        self._sign_age = 0
        self.pinned_t = 0.0
        self._blocked_t = 0.0
        self._presteer = None
        self._en_dash_t = 99.0
        self.jink = 1.0
        self.jink_mode = "t"
        self.ms_fire_age = 99.0
        self.last_move = np.zeros(2)
        self.gun_open_t = 0
        self.prev_en_sh = 0
        # entropy opponent cannot predict from past matches of ours: hash the whole map layout
        h = 0
        for w in v.get("walls", []):
            h = (h * 1000003 + int(w[0] * 1024) + int(w[1] * 512) + int(w[2] * 128) + int(w[3] * 128)) % (2 ** 31)
        self.rng = np.random.RandomState(h + 7)

    def act(self, v):
        me, en = v["self"], v["enemy"]
        p = self.p
        if me is None or v["done"]:
            return STOP
        if v["frame"] == 0:
            self._match_reset(v)
        if en is None:
            return act((0, 0), (0.0, 0.0), 0, 0, 0, 0)

        my_x, my_y = me["x"], me["y"]
        zx, zy = v["zone"]
        en_x, en_y = en["x"], en["y"]
        dx, dy = en_x - my_x, en_y - my_y
        dist = (dx * dx + dy * dy) ** 0.5
        u = unit((dx, dy))
        my_hp = me["hp"]
        hp_diff = my_hp - en["hp"]
        self.observe_enemy(v, dist)
        mode = self.enemy["classify"]

        # ---------- threat model ----------
        bthr = []
        for b, own in zip(v["bullets"], v["bullet_owner"]):
            if own != 1:
                continue
            rvx, rvy = my_x - b[0], my_y - b[1]
            bvn = (b[2] ** 2 + b[3] ** 2) ** 0.5
            if bvn < 1e-6:
                continue
            t = (rvx * b[2] + rvy * b[3]) / (bvn * bvn)
            t = min(max(t, 0.0), 0.8)
            if t * bvn > 15.0:
                continue
            cx, cy = rvx - b[2] * t, rvy - b[3] * t
            cpa = (cx * cx + cy * cy) ** 0.5
            bthr.append((t, cpa, (b[2] / bvn, b[3] / bvn)))
        mthr = []
        for mi, (m_i, own) in enumerate(zip(v["missiles"], v["missile_owner"])):
            if own != 1:
                continue
            rvx, rvy = my_x - m_i[0], my_y - m_i[1]
            mvn = (m_i[2] ** 2 + m_i[3] ** 2) ** 0.5
            if mvn < 1e-6:
                continue
            t = (rvx * m_i[2] + rvy * m_i[3]) / (mvn * mvn)
            t = min(max(t, 0.0), 1.5)
            cx, cy = rvx - m_i[2] * t, rvy - m_i[3] * t
            cpa = (cx * cx + cy * cy) ** 0.5
            mthr.append((t, cpa, (m_i[2] / mvn, m_i[3] / mvn), bool(v["missile_armed"][mi])))
        n_burst = sum(1 for t, c, _ in bthr if t < 0.55 and c < 1.1)
        if (en["cd_mg"] > 1.2 and en["cd_mg"] < 2.0 or 0.35 < en["cd_mg"] < 0.55) and self.jink_age > 2:
            # flip on burst END (cd in 1.2-2.0) and PRE-burst (cd 0.35-0.55): the pre-flip means our
            # escape motion is already in progress when their burst spawns one decision later
            self.jink_age = 0
            self.jink = -self.jink if self.rng.rand() < 0.55 else self.jink
            # diversify the escape shape: usually tangential jink, sometimes radial (harder to learn
            # a single conditional policy off us)
            self.jink_mode = "r" if self.rng.rand() < 0.25 else "t"
        self.jink_age += 1
        self._sign_age += 1
        if self._sign_age > 13:
            self._sign_age = 0
            self.strafe_sign *= -1.0
        pairs = [(t, c) for t, c, _ in bthr]
        min_b_cpa = min((c for t, c in pairs), default=99.0)
        min_b_t = min((t for t, c in pairs if c < 1.0), default=99.0)
        inc_missile = min(mthr, key=lambda x: x[1], default=None)

        # ---------- DASH ----------
        dash = False
        dodge_dir = None
        en_speed2 = (en["vx"] ** 2 + en["vy"] ** 2) ** 0.5
        en_dashing_now = en_speed2 > 14
        # bounce-lock (their muzzle spawns inside our hull): dash unconditionally
        if me["cd_da"] <= 1e-6 and dist < 1.05:
            tang = unit((-u[1], u[0]))
            if me["vx"] * u[0] + me["vy"] * u[1] < 0:
                dodge_dir = (-tang[0], -tang[1])
            else:
                dodge_dir = tang
            fx, fy = my_x + dodge_dir[0] * 3.7, my_y + dodge_dir[1] * 3.7
            if not segment_blocked(my_x, my_y, fx, fy, v["walls"], [], 0.5):
                dash = True
        # point-blank reset: real in-flight bullets, OR the pre-burst frame (their gun returns in
        # 0.30-0.55 while we stand inside the unblockable band) vacating BEFORE the fan spawns;
        # only when their own dash is spent (else we need ours for the dash-in counter).
        # Away-vector first, then side-exits: a single wall must not cancel the whole dash
        # (the standing-in-the-band death is what kills close trades)
        pb_trigger = n_burst > 0 or (dist < 2.6 and 0.30 < en["cd_mg"] < 0.55 and en["cd_da"] > 0.25)
        if not dash and me["cd_da"] <= 1e-6 and dist < 3.3 and pb_trigger:
            cands = [(-u[0], -u[1])]
            tang = (-u[1], u[0])
            for sg in (1.0, -1.0):
                cands.append((sg * tang[0], sg * tang[1]))
                cands.append(unit((-u[0] + sg * tang[0] * 0.8, -u[1] + sg * tang[1] * 0.8)))
            for ddv in cands:
                fx, fy = my_x + ddv[0] * 3.7, my_y + ddv[1] * 3.7
                if (v["t"] <= 10 or (abs(fx) < v["zone"][0] - 0.3 and abs(fy) < v["zone"][1] - 0.3)) \
                        and not segment_blocked(my_x, my_y, fx, fy, v["walls"], [], 0.55):
                    dodge_dir = ddv
                    dash = True
                    break
        en_dash_incoming = en_speed2 > 12 and (en["vx"] * -dx + en["vy"] * -dy) > 0 and dist < 6.0
        gun_er = en["cd_mg"] < 0.55
        kill_floor = dist < 2.3 and gun_er
        if kill_floor and me["cd_da"] <= 1e-6 and not dash:
            dodge_dir = (-u[0], -u[1])
            fx, fy = my_x + dodge_dir[0] * 3.7, my_y + dodge_dir[1] * 3.7
            if (v["t"] <= 10 or (abs(fx) < v["zone"][0] - 0.3 and abs(fy) < v["zone"][1] - 0.3)) \
                    and not segment_blocked(my_x, my_y, fx, fy, v["walls"], [], 0.55):
                dash = True
        if not dash and me["cd_da"] <= 1e-6 and en_dash_incoming and dist < 5.0 and hp_diff > p["hp_down"] - 600:
            # their dash dir is fixed at onset (movement dir): dash PERPENDICULAR - their landing
            # overshoots us by 2.5+ units, they must turn around (2-3 decisions of free punish)
            evn = (en["vx"] / en_speed2, en["vy"] / en_speed2)
            perp = (-evn[1], evn[0])
            if perp[0] * u[0] + perp[1] * u[1] < 0:
                perp = (-perp[0], -perp[1])
            dodge_dir = perp
            fx, fy = my_x + dodge_dir[0] * 3.7, my_y + dodge_dir[1] * 3.7
            if v["t"] <= 10 or (abs(fx) < v["zone"][0] - 0.3 and abs(fy) < v["zone"][1] - 0.3):
                if not segment_blocked(my_x, my_y, fx, fy, v["walls"], [], 0.55):
                    dash = True
                else:
                    dodge_dir = (-u[0], -u[1])
                    fx, fy = my_x + dodge_dir[0] * 3.7, my_y + dodge_dir[1] * 3.7
                    if not segment_blocked(my_x, my_y, fx, fy, v["walls"], [], 0.55):
                        dash = True
        lattice_now = mode == "turtle" and v["t"] > 20 and dist < 6.0 and en["cd_mg"] > 0.8
        if not dash and me["cd_da"] <= 1e-6 and ((self._blocked_t > 0.5 or lattice_now) and 1.0 < dist < 6.0):
            # cage-break: no firing line for >0.5s (or late-game turtle-camp race) -> dash THROUGH
            # the enemy shield lattice
            # (Dash ignores Bullet/Missile/Shield layers). Dash still collides with Tank and Wall,
            # so offset the through-line just past their body edge and require a landing with a clear
            # shot back (their aim shadow).
            dodge_dir = None
            for sgn in (0.35, -0.35, 0.7, -0.7, 1.1, -1.1):
                th = (u[0] * np.cos(sgn) - u[1] * np.sin(sgn), u[0] * np.sin(sgn) + u[1] * np.cos(sgn))
                fx, fy = my_x + th[0] * 3.7, my_y + th[1] * 3.7
                body_clear = ((fx - en_x) ** 2 + (fy - en_y) ** 2) ** 0.5 > 1.05
                if body_clear and not segment_blocked(my_x, my_y, fx, fy, v["walls"], [], 0.55) \
                        and (v["t"] <= 10 or (abs(fx) < v["zone"][0] - 0.3 and abs(fy) < v["zone"][1] - 0.3)) \
                        and not segment_blocked(fx, fy, en_x, en_y, v["walls"], v["shields"], 0.12):
                    dodge_dir = th
                    break
            if dodge_dir is not None:
                # only invade the lattice while their gun is down: burst at the landing covers it
                dash = en["cd_mg"] > 0.8
        # dash budget priority: their DASH-IN (deadly, cannot strafe-beat) outranks their BURST
        # (survivable by strafe math at dist>2.0). Never spend the dash on a burst when a dash-in
        # is still available to them and within reach.
        dash_reserve = en["cd_da"] < 0.25 and dist < 5.0
        if not dash and me["cd_da"] <= 1e-6 and dist > 1.2:
            if min_b_cpa < p["bullet_cpa_dash"] and min_b_t < p["bullet_t_dash"] and not dash_reserve:
                th = min(bthr, key=lambda x: x[1])[2]
                dodge_dir = (-th[1], th[0])
                dash = True
            elif inc_missile and inc_missile[1] < 1.25 and inc_missile[0] < 0.55:
                th = inc_missile[2]
                dodge_dir = (-th[1], th[0])
                dash = True
        speed_now = (me["vx"] ** 2 + me["vy"] ** 2) ** 0.5
        commanded = (self.last_move[0] ** 2 + self.last_move[1] ** 2) ** 0.5 * SHIP_SPEED
        if not dash and me["cd_da"] <= 1e-6 and commanded > 4.0 and speed_now < 1.4:
            self.pinned_t += 0.0667
        else:
            self.pinned_t = 0.0
        if self.pinned_t > 0.14:
            self.pinned_t = 0.0
            dash = True
            to_c = (-my_x / max((my_x * my_x + my_y * my_y) ** 0.5, 1e-6),
                    -my_y / max((my_x * my_x + my_y * my_y) ** 0.5, 1e-6))
            dodge_dir = unit((-u[1], u[0]))
            opts = [dodge_dir, (-dodge_dir[0], -dodge_dir[1]), to_c]
            def land(dd):
                fx, fy = my_x + dd[0] * 3.7, my_y + dd[1] * 3.7
                near_en = ((fx - en_x) ** 2 + (fy - en_y) ** 2) ** 0.5 < 1.2 and en["cd_mg"] < 0.8
                return not segment_blocked(my_x, my_y, fx, fy, v["walls"], [], 0.55) and \
                    (v["t"] <= 10 or (abs(fx) < v["zone"][0] - 0.3 and abs(fy) < v["zone"][1] - 0.3)) and not near_en
            # prefer the landing FARTHEST from them: a prisoner facing the farmer must exit the
            # unblockable band through it, not hug its rim (dashing past is bullet-safe)
            opts.sort(key=lambda dd: -((my_x + dd[0] * 3.7 - en_x) ** 2 + (my_y + dd[1] * 3.7 - en_y) ** 2))
            dodge_dir = next((dd for dd in opts if land(dd)), to_c)
        if dash and dodge_dir is not None:
            # must be facing that way already (ability uses previous-frame move dir) + safe landing
            align = self.last_move[0] * dodge_dir[0] + self.last_move[1] * dodge_dir[1]
            if align < 0.55:
                # pre-steer now so the dash becomes available next decision instead of cancelling
                if dodge_dir in ((-u[0], -u[1]), (u[0], u[1])):
                    mv_pre = (float(dodge_dir[0]), float(dodge_dir[1]))
                    if self.last_move[0] * mv_pre[0] + self.last_move[1] * mv_pre[1] < 0.55:
                        self._presteer = mv_pre
                dash = False
            else:
                fx, fy = my_x + dodge_dir[0] * 3.7, my_y + dodge_dir[1] * 3.7
                if segment_blocked(my_x, my_y, fx, fy, v["walls"], [], 0.55):
                    dash = False
                elif ((fx - en_x) ** 2 + (fy - en_y) ** 2) ** 0.5 < 1.2 and en["cd_mg"] < 0.8:
                    dash = False  # never land inside hull-overlap; 1.2+ is exit-safe at dash speed
                elif v["t"] > 10 and (abs(fx) > v["zone"][0] - 0.3 or abs(fy) > v["zone"][1] - 0.3):
                    dash = False

        # zone-bully stance: hp lead late -> pin them at the zone edge with shield spam
        bully = hp_diff > p["hp_up"] and v["t"] > 22 and dist < 3.1
        # ---------- SHIELD ----------
        shield = False
        shield_aim = u
        enemy_gun_soon = en["cd_mg"] < 0.55 or n_burst > 0
        enemy_points_at_me = (en["ax"] * -u[0] + en["ay"] * -u[1]) > 0.99
        # lead-aim tolerance: a shooter leading our 0.44 s flight points 20+ degrees off our
        # current bearing; dot>0.99 never arms the pre-burst fence - dot>0.85 covers all lead
        # angles inside 10u while still refusing when they face away
        enemy_faces_us = (en["ax"] * -u[0] + en["ay"] * -u[1]) > 0.85
        i_have_los = not segment_blocked(en_x, en_y, my_x, my_y, v["walls"], [], 0.2)
        if me["cd_sh"] <= 1e-6 and (dist < 11.5 or min_b_cpa < 1.0):
            if (n_burst >= 3 or (n_burst >= 1 and dist < 4.5)) and min_b_cpa < 1.0:
                # any-range fan reaction: MachineGun fires a 10-bullet FAN - at long range the
                # spokes are too dense for a jink cycle, block it and close through the reload.
                # At 15 Hz only 1-2 fan spokes are airborne per decision at point blank, so any
                # in-flight bullet inside 4.5 with cpa<1.0 is a fan signature.
                shield = True
                # anchor the fence on the LIVE bullet corridor: a lead-aimed fan converges on our
                # future position, offset from our bore line by up to several units - a u-aimed
                # fence guards the wrong plane. Use the threatening bullets' own paths.
                if n_burst >= 1 and dist > 3.0:
                    pts = []
                    for b, own in zip(v["bullets"], v["bullet_owner"]):
                        if own != 1:
                            continue
                        rx, ry = b[0] - my_x, b[1] - my_y
                        d0 = (rx * rx + ry * ry) ** 0.5
                        if d0 > 16.0:
                            continue
                        app = -(rx * b[2] + ry * b[3]) / max(d0, 1e-6)
                        if app > 3.0:
                            t2 = max((d0 - 2.0) / app, 0.0)
                            pts.append((b[0] + b[2] * t2 - my_x, b[1] + b[3] * t2 - my_y))
                    if pts:
                        axq = sum(pp[0] for pp in pts) / len(pts)
                        ayq = sum(pp[1] for pp in pts) / len(pts)
                        if axq * axq + ayq * ayq > 1e-6:
                            shield_aim = unit((axq, ayq))
            elif inc_missile and inc_missile[1] < 2.3 and inc_missile[0] < 2.3:
                # the missile GUIDES toward the shooter's live aim (0.04 rad/frame): a fence laid
                # along its snapshot velocity gets curved around. Lay it across the LIVE LOS to
                # the missile instead - any homing approach must then cross the plane.
                shield = True
                mpos = None
                for m_i, own in zip(v["missiles"], v["missile_owner"]):
                    if own == 1:
                        dpx, dpy = m_i[0] - my_x, m_i[1] - my_y
                        if dpx * dpx + dpy * dpy < 400.0:
                            mpos = (dpx, dpy)
                            break
                shield_aim = unit(mpos) if mpos is not None else inc_missile[2]
            elif enemy_gun_soon and enemy_faces_us and i_have_los and dist < 10:
                # class-blind: a 10-bullet FAN at range is near-hitscan (600 in one volley was
                # observed crossing 7.5u); a dashing assassin labels "dancer", a picket-rusher
                # labels "turtle" - the fence must fire on the gun cadence, not the label
                shield = True
            elif en["cd_mg"] <= 1e-6 and enemy_faces_us and i_have_los and \
                    10.0 <= dist < 16.0 and self.enemy["closing"] > 4.0:
                # pre-burst long-range fence: a mutual-approach crossing dist 14 fires their fan
                # within ~0.1s of trigger; the fan converges on our constant-velocity point - the
                # fence must stand BEFORE the press, not race it. Only mutual-closers burn the
                # cd: a holder/kite never trips this branch
                shield = True
            elif hp_diff > p["hp_up"] and v["t"] > 22 and enemy_points_at_me and i_have_los and dist < 12:
                # Brewenn doctrine: heading in life -> temporise on mid, stack pickets while they
                # approach; their dash-in meets the fence, then perpendicular dash-out + burst
                shield = True
            elif bully and me["cd_sh"] <= 1e-6 and not segment_blocked(my_x, my_y, en_x, en_y, v["walls"], [], 0.2):
                shield = True

        # ---------- AIM ----------
        en_speed = (en["vx"] ** 2 + en["vy"] ** 2) ** 0.5
        # dash tracking: punish the exit (velocity restores to pre-dash dir at dash end, they are
        # vulnerable and cannot steer for the remaining frames)
        if en_speed > 14:
            self._en_dash_t = 0.0
        else:
            self._en_dash_t = self._en_dash_t + 0.0667
        en_dashing = en_speed > 14
        just_landed = 0.0 <= self._en_dash_t < 0.20
        # confidence in velocity extrapolation (jinkers flip velocity): measure lateral flip via aim vs vel
        tgt = np.array([en_x, en_y])
        t_hit = dist / 17.0
        if en_speed > 0.8 and dist > 6.0:
            for _ in range(2):
                L = ((tgt[0] - my_x) ** 2 + (tgt[1] - my_y) ** 2) ** 0.5
                t_hit = L / BULLET_SPEED
                tgt = np.array([en_x + en["vx"] * t_hit, en_y + en["vy"] * t_hit])
        else:
            # close range: their velocity matters less than their next juke; aim at body
            tgt = np.array([en_x + en["vx"] * min(0.12, dist / 17.0), en_y + en["vy"] * min(0.12, dist / 17.0)])
        if en_dashing and dist < 9.5:
            ev = (en["vx"] / max(en_speed, 1e-6), en["vy"] / max(en_speed, 1e-6))
            tgt = np.array([en_x + ev[0] * 1.8, en_y + ev[1] * 1.8])  # dash-exit point lead
        elif just_landed and dist < 7.0:
            tgt = np.array([en_x + en["vx"] * 0.12, en_y + en["vy"] * 0.12])
        aim = unit((tgt[0] - my_x, tgt[1] - my_y))
        if aim == (0.0, 0.0):
            aim = u
        # firing geometry: bullet spawns 0.7 out ALONG aim and flies straight. A direction 'alt'
        # still hits the body iff 0.7*sin(angle to enemy dir) < body channel (~0.47).
        def fire_ray_clear(dirv):
            mx0, my0 = my_x + dirv[0] * 0.7, my_y + dirv[1] * 0.7
            return not segment_blocked(mx0, my0, mx0 + dirv[0] * (dist + 0.4), my0 + dirv[1] * (dist + 0.4),
                                       v["walls"], v["shields"], 0.12)
        front_clear = fire_ray_clear(u)
        aim_clear = fire_ray_clear(aim)
        self._blocked_t = 0.0 if aim_clear else self._blocked_t + 0.0667
        if not aim_clear and dist < 9.0:
            for deg in (12, -12, 22, -22, 32, -32, 40, -40, 45, -45):
                if 0.7 * abs(np.sin(np.deg2rad(deg))) > 0.47:
                    continue
                off = np.deg2rad(deg)
                c_, s_ = np.cos(off), np.sin(off)
                alt = (aim[0] * c_ - aim[1] * s_, aim[0] * s_ + aim[1] * c_)
                if fire_ray_clear(alt):
                    aim = alt
                    aim_clear = True
                    break

        # ---------- GUN ----------
        gun = False
        # picket-kill window: the instant a missile detonates one of their pickets the count
        # drops; burst through the gap immediately, before the next shield (2 s cd) re-stacks
        en_sh_now = sum(1 for o in v["shield_owner"] if o == 1)
        if en_sh_now < self.prev_en_sh or (self.ms_fire_age <= 6 and front_clear):
            self.gun_open_t = 10
        self.prev_en_sh = en_sh_now
        self.gun_open_t = max(0, self.gun_open_t - 1)
        # shield-phase firing: a burst takes ~0.55s; starting it right before their fresh shield
        # pops means every bullet dies mid-flight. Fire only when the burst completes before the
        # next spawn (cd_sh > 0.35), or point blank where their shield spawns past us.
        shield_phase_open = en["cd_sh"] > 0.35 or dist < 2.3
        if me["cd_mg"] <= 1e-6 and dist < p["gun_range"]:
            straight_enemy = abs(en["vx"] * u[1] - en["vy"] * u[0]) < 2.2  # low lateral speed
            lethal_poke = en["hp"] <= 620 and hp_diff > 0
            if (aim_clear or dist < 2.3) and (dist < p["gun_range"] - p["poke_extra"] or straight_enemy):
                gun = True
            elif lethal_poke:
                gun = True
        if gun and not shield_phase_open and not lethal_poke and self.gun_open_t == 0 and dist >= 2.5:
            # the picket-kill window gates bursts at RANGE (fire only through gaps in their
            # lattice); in knife range a suppressed gun loses the 60-per-decision chip race
            gun = False
        import os as _os
        if _os.environ.get("KEST_DEBUG") and 1.0 < v["t"] < 9.0:
            print(f"DBG t={v['t']:.2f} cd_mg={me['cd_mg']:.3f} aim_clear={aim_clear} dist={dist:.2f} "
                  f"sh_pen_on_own={sum(1 for r,o in zip(v['shields'],v['shield_owner']) if o==0)} "
                  f"en_sh={sum(1 for r,o in zip(v['shields'],v['shield_owner']) if o==1)} gun={gun}", flush=True)

        # ---------- MISSILE ----------
        missile = False
        self.ms_fire_age += 1
        if me["cd_ms"] <= 1e-6 and en_dashing_now and en_speed2 > 14 and 1.9 < dist < 5.5 \
                and (en["vx"] * -dx + en["vy"] * -dy) > 0:
            # detonation point, physics-true: their dash is fixed at onset; if the line crosses our
            # hull they STOP on it (dash collides with Tank) and the missile detonates there ->
            # area damage is FLAT 400 within AOE 1.0 + our hull = ~1.42 of the blast, no falloff.
            evn = (en["vx"] / en_speed2, en["vy"] / en_speed2)
            relx, rely = my_x - en_x, my_y - en_y
            tfoot = relx * evn[0] + rely * evn[1]
            perp_d = abs(relx * evn[1] - rely * evn[0])
            head_on = 0.0 < tfoot < 3.75 and perp_d < 1.0
            if head_on:
                px, py = en_x + evn[0] * tfoot, en_y + evn[1] * tfoot
            else:
                px, py = en_x + evn[0] * 3.75, en_y + evn[1] * 3.75
            Pd = ((px - my_x) ** 2 + (py - my_y) ** 2) ** 0.5
            # head-on denial trades -400 (us) for -600 direct (them) + picket clear: take it when
            # the HP ledger survives, when it kills, or when a validated dash removes us from the
            # blast (they land on our vacated hull ~3.7 from our new spot)
            dash_esc = dash and dodge_dir is not None and \
                (self.last_move[0] * dodge_dir[0] + self.last_move[1] * dodge_dir[1] >= 0.55)
            if Pd > 1.6 or (head_on and (me["hp"] > 460 or en["hp"] <= 620)) or dash_esc:
                missile = True
                self.ms_fire_age = 0
        # corridor test on the CURRENT aim (may be flank-offset): the ray must converge on their
        # body channel 0.7*sin(angle) <= ~0.5 for any hit chance; replaces the old axis gate that
        # deadlocked missiles whenever the flank search rotated the aim past ~8 degrees
        aim_corr = 0.7 * abs(aim[0] * u[1] - aim[1] * u[0])
        aim_facing = (aim[0] * u[0] + aim[1] * u[1]) > 0.8
        if me["cd_ms"] <= 1e-6 and not missile and aim_clear and aim_facing and aim_corr <= 0.5 \
                and p["missile_min"] <= dist <= p["missile_max"]:
            if t_hit < 1.1 and en_speed < 6.5:
                missile = True
                self.ms_fire_age = 0
        elif me["cd_ms"] <= 1e-6 and not missile and aim_clear and aim_facing and aim_corr <= 0.5 \
                and 4.2 <= dist <= 9.0 and (min(zx, zy) < 6.0 or hp_diff < -100):
            # jailed-enemy missiles: zone half-extent compressed (real confinement, ~t>16) or
            # behind on HP -> higher hit value (this gate previously fired from t=0: 7.7 < 8.0)
            if t_hit < 1.1 and en_speed < 6.5:
                missile = True
                self.ms_fire_age = 0
        if me["cd_ms"] <= 1e-6 and not missile and not front_clear and dist <= 9.5:
            # shield-buster: gate on the FRONT line (u), not the flank-fixed aim; fire at the
            # blocking enemy picket (arms before impact, blast kills it outright)
            en_sh = [r for r, o in zip(v["shields"], v["shield_owner"]) if o == 1]
            best_sh, best_d = None, 1e9
            for r in en_sh:
                rx, ry = r[0] - my_x, r[1] - my_y
                dn = (rx * aim[0] + ry * aim[1])
                dd = (rx * rx + ry * ry) ** 0.5
                perp = abs(rx * aim[1] - ry * aim[0])
                # dn > 1.05: arming distance only; close pickets are valid buster targets
                if dn > 1.05 and dd > 1.9 and dd < 9.5 and perp < 1.6 and dd < best_d:
                    best_sh, best_d = (rx / dd, ry / dd), dd
            if best_sh is not None:
                aim = best_sh
                gun = False
                missile = True
                self.ms_fire_age = 0
        if self.ms_fire_age < 14 and en is not None:
            # commitment: keep aiming at enemy so guidance keeps steering at them
            aim = u

        # ---------- MOVEMENT ----------
        zx, zy = v["zone"]
        zone_active = v["t"] > 9.5
        d_band = p["d_band"]
        lethal = en["hp"] <= 620 and hp_diff > 0
        if lethal:
            d_band -= 1.8  # kill-conversion: one clean trade wins, stop selling space
        if mode == "rush":
            d_band += 0.8
        recede_far = p["recede_close"]
        if mode == "turtle":
            # their own fence blocks their own frontal fire: close in and chew the stack while
            # it self-mutes, accept range ~4-4.6 only while the newest picket is < 0.8 s old.
            # A CAMPING RUSHER also classifies as turtle: only dive when their dash is spent,
            # else the "camp" is a burst ambusher dash-arming at queue distance
            if en["cd_da"] > 0.25:
                d_band = min(d_band, 4.6)
                recede_far = 2.2
            else:
                d_band = min(d_band, 6.8)
        if mode == "kite":
            d_band -= 0.8
        if hp_diff > p["hp_up"]:
            if bully:
                d_band = 2.45
            else:
                d_band += 2.0
                if v["t"] > 30:
                    d_band += 1.5
        elif hp_diff < p["hp_down"] or (v["t"] > 34 and hp_diff < 0):
            d_band -= 2.2
        max_band_zone = min(zx, zy) - p["zone_margin"] if zone_active else 99
        d_band = float(np.clip(d_band, 3.4, max(min(9.8, max_band_zone), 3.4)))

        en_muz = (en_x + en["ax"] * 0.7, en_y + en["ay"] * 0.7)
        en_dir = (en["ax"], en["ay"])
        H = p["H"]
        wall_obs = list(v["walls"])
        # virtual borders (inner faces +/- 13.70 / 7.70) as big static walls
        B = 400.0
        wall_obs = wall_obs + [(13.70 + B, 0.0, B, 13.70 + B, 0.0), (-13.70 - B, 0.0, B, 13.70 + B, 0.0),
                               (0.0, 7.70 + B, 13.70 + B, B, 0.0), (0.0, -7.70 - B, 13.70 + B, B, 0.0)]
        best, best_s = None, -1e18
        for c in CAND_DIRS:
            fx, fy = my_x + c[0] * SHIP_SPEED * H, my_y + c[1] * SHIP_SPEED * H
            s = 0.0
            for b, own in zip(v["bullets"], v["bullet_owner"]):
                if own != 1:
                    continue
                for t in (0.0, 0.15, 0.3, 0.45):
                    bx, by = b[0] + b[2] * t, b[1] + b[3] * t
                    ddx = (my_x + c[0] * SHIP_SPEED * t) - bx
                    ddy = (my_y + c[1] * SHIP_SPEED * t) - by
                    dd2 = ddx * ddx + ddy * ddy
                    if dd2 < 0.55 ** 2:
                        s -= (1.0 - dd2 / 0.3025) * 300
            for m_i, own in zip(v["missiles"], v["missile_owner"]):
                if own != 1:
                    continue
                for t in (0.0, 0.2, 0.4, 0.6):
                    mx, my2 = m_i[0] + m_i[2] * t, m_i[1] + m_i[3] * t
                    ddx = (my_x + c[0] * SHIP_SPEED * t) - mx
                    ddy = (my_y + c[1] * SHIP_SPEED * t) - my2
                    dd2 = ddx * ddx + ddy * ddy
                    if dd2 < 1.1 ** 2:
                        s -= (1.0 - dd2 / 1.21) * 220
            fd = ((fx - en_x) ** 2 + (fy - en_y) ** 2) ** 0.5
            s -= abs(fd - d_band) * 55
            if dist > d_band + 1.0:
                # approach drive when far outside the band: without it the flat band penalty is a
                # local max at any parked pixel and jink alternation can freeze us at range
                s += (dist - fd) * 90
            if fd < recede_far and hp_diff > p["hp_down"]:
                s -= (recede_far - fd) * 90
            for r in v["shields"]:
                c_, s_ = np.cos(-r[4]), np.sin(-r[4])
                qx = max(abs(c_ * (fx - r[0]) - s_ * (fy - r[1])) - r[2] - SHIP_R - 0.1, 0.0)
                qy = max(abs(s_ * (fx - r[0]) + c_ * (fy - r[1])) - r[3] - SHIP_R - 0.1, 0.0)
                dsh = (qx * qx + qy * qy) ** 0.5
                if dsh < 0.35:
                    s -= (0.35 - dsh) * 700
            for r in wall_obs:
                c_, s_ = np.cos(-r[4]), np.sin(-r[4])
                lxx = c_ * (fx - r[0]) - s_ * (fy - r[1])
                lyy = s_ * (fx - r[0]) + c_ * (fy - r[1])
                qx = max(abs(lxx) - r[2] - SHIP_R, 0.0)
                qy = max(abs(lyy) - r[3] - SHIP_R, 0.0)
                dw = (qx * qx + qy * qy) ** 0.5
                if dw < 0.55:
                    s -= (0.55 - dw) * p["corner_pen"]
                elif dw < 1.8:
                    s -= (1.8 - dw) * 120
            if en is not None:
                de = ((fx - en_x) ** 2 + (fy - en_y) ** 2) ** 0.5
                if de < 1.05:
                    s -= (1.05 - de) * 500
                # their point-blank unblockable band (muzzle spawns into our hull): never park in
                # 0.9-1.5 while their gun is live, push candidates out of the band
                if de < 1.6 and (en["cd_mg"] < 0.55 or n_burst > 0):
                    s -= (1.6 - de) * 260
            if zone_active:
                mx_out = abs(fx) - (zx - p["zone_margin"])
                my_out = abs(fy) - (zy - p["zone_margin"])
                if mx_out > 0:
                    s -= mx_out * 700
                if my_out > 0:
                    s -= my_out * 700
            # enemy firing-line avoidance
            pdx, pdy = fx - en_muz[0], fy - en_muz[1]
            front = pdx * en_dir[0] + pdy * en_dir[1]
            perpd = abs(pdx * en_dir[1] - pdy * en_dir[0])
            in_flight = n_burst > 0 or en["cd_mg"] < 1.2
            fut_los_en = front > 0 and not segment_blocked(en_muz[0], en_muz[1], fx, fy, v["walls"], [], 0.2)
            if in_flight and dist < 7.0 and fut_los_en and perpd < 2.6:
                # bullets airborne up close: tangential escape DOMINATES recede (running straight along
                # the fire line is the #1 close-range death cause)
                s += 165 * min(1.0, (2.6 - perpd) / 2.6)
            if fut_los_en:
                if perpd < p["strafe_tol"]:
                    s -= (p["strafe_tol"] - perpd) * (130 if n_burst > 0 else 55) * (0.4 if in_flight else 1.0) * (1.0 if front < 13 else 0.3)
            else:
                if v["t"] < 34:
                    s += p["los_keep"]
                else:
                    s += p["los_keep"] * 2 if hp_diff > 0 else -p["los_keep"]
            # stand in the shadow of THEIR shields (blocks their own bullets and ours equally, but denies them)
            for r, own in zip(v["shields"], v["shield_owner"]):
                if own != 1:
                    continue
                dm = seg_hitted(en_muz[0], en_muz[1], fx, fy, r[0], r[1], 0.95)
                if dm < 0.95 and seg_hitted(en_muz[0], en_muz[1], fx, fy, r[0], r[1], 0.95) < 0.95:
                    s += p["shadow_bonus"] * (1 - dm / 0.95)
            # regain firing line if blocked
            if not aim_clear:
                cc, ss_ = np.cos(-0.0), np.sin(-0.0)
                clear_now = not segment_blocked(fx, fy, tgt[0], tgt[1], v["walls"], v["shields"], 0.12)
                if clear_now:
                    s += p["flank_bonus"] * (3.0 if dist < 6 else 1.0)
            # anti-shield-line orbit: when enemy closes at mid range, prefer tangential escape over radial retreat
            if self.enemy["closing"] > 2.5 and dist < 6.5:
                tang = -(c[0] * u[0] + c[1] * u[1])
                s += abs(tang) * 190
            if dist < 9.0 and self.enemy["closing"] > 2.0:
                # don't let retreat drag us into corners: pull toward open space while they close
                # (scales with closing pressure - the knife-bounce drift to the border is lethal)
                s -= (abs(fx) + abs(fy)) * (34 + 46 * min(1.0, max(0.0, (self.enemy["closing"] - 2.0) / 2.0)))
            if dist < 7.0 and self.enemy["closing"] > 0.0:
                # escape-coverage: a wall pocket is neutral shelter while they are far and a coffin
                # once they seal it (dash lanes all wall-blocked). Price the DASH FREEDOM of each
                # candidate position so we always hold a lane to vacate the muzzle band
                esc_bad = 0
                for e8 in ESC8:
                    pxe, pye = fx + e8[0] * 3.0, fy + e8[1] * 3.0
                    if segment_blocked(fx, fy, pxe, pye, v["walls"], [], 0.5):
                        esc_bad += 1
                s -= esc_bad * 55
            if dist < 9.0:
                if self.jink_mode == "r":
                    s += -(c[0] * u[0] + c[1] * u[1]) * self.jink * 42
                else:
                    tang2 = -(c[0] * en_dir[1]) + (c[1] * en_dir[0])
                    s += tang2 * self.jink * 42
            # their NEXT shield spawns en + aim*2: never idle near that point
            nsx, nsy = en_x + en_dir[0] * 2.0, en_y + en_dir[1] * 2.0
            dn2 = ((fx - nsx) ** 2 + (fy - nsy) ** 2) ** 0.5
            if en["cd_sh"] < 0.6 and dn2 < 1.4:
                s -= (1.4 - dn2) * 240 * (2.5 if dist < 4.0 else 1.0)
            # gentle center gravity as zone closes
            if zone_active:
                s -= (abs(fx) + abs(fy)) * 26
            # push mode (Brewenn): enemy yielding space -> advance on them and reclaim the middle,
            # forward while dodging; their dash-in still trips the perpendicular counter-dash
            if zone_active and self.enemy["closing"] < -1.5 and dist > 4.0 and v["t"] > 18:
                s += (c[0] * u[0] + c[1] * u[1]) * 90
            # spiral approach: a head-on closing pair lets the enemy fan converge DEAD-ON on our
            # constant-velocity point (they fired at dist 14, we ate 600). Lateral curl beyond 8u
            # moves the convergence point ~2 hull-widths off our path: the fan misses clean, no
            # fence needed, and their 2s reload is our free window
            if dist > 8.0 and self.enemy["closing"] > 0:
                s += -(c[0] * u[1] - c[1] * u[0]) * self.strafe_sign * 110
            # strafe persistence
            if c[0] * self.last_move[0] + c[1] * self.last_move[1] > 0.85:
                s += 18
            if c[0] == 0.0 and c[1] == 0.0:
                s -= 350
            if best_s < s:
                best_s, best = s, c

        move = best if best is not None else (0.0, 0.0)
        mv = (float(move[0]), float(move[1]))
        self.last_move = np.array(mv)

        if dash and dodge_dir is not None:
            mv = (float(dodge_dir[0]), float(dodge_dir[1]))
            self.last_move = np.array(mv)
        elif self._presteer is not None:
            mv = self._presteer
            self.last_move = np.array(mv)
            self._presteer = None

        final_aim = shield_aim if (shield and n_burst >= 3) or (shield and inc_missile is not None and me["cd_sh"] <= 1e-6 and not gun) else aim
        return act(mv, final_aim, 1 if gun else 0, 1 if missile else 0, 1 if shield else 0, 1 if dash else 0)


# =====================================================================
# Vulture (aggressive restart, C-backed policy) — appended, Kestrel frozen
# =====================================================================
try:
    from vulture_lab import Vulture  # noqa: F401,E402
except Exception as _e:  # pragma: no cover
    Vulture = None

try:
    from vulture_lab_old import Vulture as VultureOld  # noqa: F401,E402
except Exception as _e:  # pragma: no cover
    VultureOld = None


# =====================================================================
# Elite opponents (original smart strategies, not archetypes) — vulture stress
# =====================================================================


def missile_threat(me, v, rad=2.4):
    """Their warhead on a convergent course (cpa < rad): returns the
    missile row or None.  Owner-filtered to the opposing team."""
    for mb, mo in zip(v["missiles"], v["missile_owner"]):
        if mo != 1:
            continue
        rx, ry = me["x"] - mb[0], me["y"] - mb[1]
        sp = (mb[2] ** 2 + mb[3] ** 2) ** 0.5
        if sp < 1e-6:
            continue
        along = rx * mb[2] + ry * mb[3]
        if along <= 0:
            continue
        t_hit = along / (sp * sp)
        cx, cy = rx - mb[2] * t_hit * sp, ry - mb[3] * t_hit * sp
        if (cx * cx + cy * cy) ** 0.5 < rad:
            return mb
    return None


def missile_fence_block(me, v, rad=2.4):
    """Shield wedge: fence the warhead on a convergent course.  Returns
    None or an aim vector for the fence plane."""
    mb = missile_threat(me, v, rad)
    if mb is None or me["cd_sh"] > 1e-6:
        return None
    return (mb[0] + mb[2] * 0.25 - me["x"], mb[1] + mb[3] * 0.25 - me["y"])


def missile_fence_late(me, v, rad=2.4, tau_max=0.38):
    """LATE fence wedge (traced stonewall vs rush 463270971: the whole-path
    CPA trigger casts the plane ~1 s before impact and the GUIDED warhead
    re-steers around the static plane - 400 through a standing fence).
    A fence cast inside the last tau_max seconds cannot be out-flown: the
    missile has no room to curve.  Returns None or the fence aim."""
    for mb, mo in zip(v["missiles"], v["missile_owner"]):
        if mo != 1:
            continue
        rx, ry = me["x"] - mb[0], me["y"] - mb[1]
        sp = (mb[2] ** 2 + mb[3] ** 2) ** 0.5
        if sp < 1e-6:
            continue
        along = rx * mb[2] + ry * mb[3]
        if along <= 0:
            continue
        tau = along / (sp * sp)
        cx, cy = rx - mb[2] * tau * sp, ry - mb[3] * tau * sp
        if (cx * cx + cy * cy) ** 0.5 < rad and tau <= tau_max \
                and me["cd_sh"] <= 1e-6:
            return (mb[0] + mb[2] * 0.25 - me["x"],
                    mb[1] + mb[3] * 0.25 - me["y"])
    return None


def missile_dash_block(me, v, me_cd_da, rad=1.8):
    """Dash wedge: cross the warhead (dash ignores missiles); side away
    from the CPA point.  Returns None or a move dir."""
    if me_cd_da > 1e-6:
        return None
    mb = missile_threat(me, v, rad)
    if mb is None:
        return None
    p1 = (-mb[3], mb[2])
    n1 = (p1[0] ** 2 + p1[1] ** 2) ** 0.5 or 1.0
    p1 = (p1[0] / n1, p1[1] / n1)
    side = p1[0] * (me["x"] - mb[0]) + p1[1] * (me["y"] - mb[1])
    return p1 if side >= 0 else (-p1[0], -p1[1])


class JokerBot:
    """Bait-punisher. Holds the 8.5-10.5 ring, goads a burst, then dash-dodges
    THROUGH the fan (dash ignores Bullet, ~9f immunity) and punishes our
    2.0 s MG reload: closes hard, fan+missile while our gun is down.
    Anti-dash: when our speed spikes (dash-in telegraph) it dash-backs,
    fences, and fans our landing spot."""
    def _reset(self):
        self.orb = 1.0
        self.swap_t = 5.0
        self.fire_t = -9.0
        self.bite_t = 0.0

    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        if v["frame"] == 0:
            self._reset()
        t = v["t"]
        if t > self.swap_t:
            self.orb *= -1.0
            self.swap_t = t + 0.5 + (t * 7.31 % 0.7)
        dx, dy = en["x"] - me["x"], en["y"] - me["y"]
        d = max((dx * dx + dy * dy) ** 0.5, 1e-6)
        u = (dx / d, dy / d)
        perp = (-u[1] * self.orb, u[0] * self.orb)
        espeed = (en["vx"] ** 2 + en["vy"] ** 2) ** 0.5
        if espeed > 20.0:
            self.bite_t = t          # the mark dashed: the show has an audience
        our_fan = any((en["x"] - b[0] - b[2] * min((d / BULLET_SPEED), 0.9)) ** 2 +
                      (en["y"] - b[1] - b[3] * min((d / BULLET_SPEED), 0.9)) ** 2 < 2.6
                      for b in v["bullets"]) if len(v["bullets"]) else False
        fan_n = sum(1 for b in v["bullets"]) if our_fan else 0
        # threat: >=3 of their bullets CPA-me
        n_threat = 0
        for b in v["bullets"]:
            rel = (me["x"] - b[0]) * -b[2] + (me["y"] - b[1]) * -b[3]
            if rel > 0 and rel < (BULLET_SPEED * 0.8) ** 2:
                cpa2 = (b[0] - me["x"] + b[2] * 0.3) ** 2 + (b[1] - me["y"] + b[3] * 0.3) ** 2
                if cpa2 < 2.9:
                    n_threat += 1
        reload = en["cd_mg"] > 1.0           # their gun is down == free window
        my_reload = me["cd_mg"] > 0.2
        dash, mv, aim = 0, perp, (u[0], u[1])
        gun = ms = shld = 0
        lead_t = min(d / BULLET_SPEED, 0.9)
        if fan_n >= 3 and me["cd_da"] <= 1e-6:
            # dash THROUGH/dodge the incoming fan, tangentially inbound
            dash = 1
            mv = unit((perp[0] * 0.55 - u[0] * 0.45, perp[1] * 0.55 - u[1] * 0.45))
        elif espeed > 20 and d < 6.5 and me["cd_da"] <= 1e-6:
            dash = 1                          # punish their dash-in landing
            mv = unit((-u[0] * 0.7 + perp[0] * 0.3, -u[1] * 0.7 + perp[1] * 0.3))
            shld = me["cd_sh"] <= 1e-6
        # punish only a dash-free target: a closing burst into someone
        # whose counter-dash is up is how jokers get bounced and traded
        if reload and d > 4.0 and en["cd_da"] > 0.35:
            mv = unit((u[0] * 0.6 + perp[0] * 0.4, u[1] * 0.6 + perp[1] * 0.4))
            if d > 5.5 and me["cd_ms"] <= 1e-6 and en["cd_mg"] < 1.85:
                ms = 1
            if d < 6.0 and me["cd_mg"] <= 1e-6:
                gun = 1
        elif d < 4.5 and me["cd_mg"] <= 1e-6 and en["cd_da"] > 0.35:
            gun = 1                           # band burst on closing window
        # BOREDOM PLINK (traced vs turtle 977332392: both gun branches are
        # gated on the mark being dash-spent - a turtle never dashes, so
        # the joker dealt 0 damage over 2054 frames and was chipped dead).
        # The bait show needs an audience: a mark that has not dashed in
        # 8 s never bites, so the punish tempo is dead weight and the joker
        # plinks on the civilian clock and sieges the fort with warheads.
        bored = (t - self.bite_t) > 8.0
        if bored and me["cd_mg"] <= 1e-6 and d < 16.0:
            gun = 1
        if bored and me["cd_ms"] <= 1e-6 and d > 5.0:
            ms = 1
        if gun:
            self.fire_t = t
        # bracket the jink: alternate lead depths so the fan covers a
        # TIME-spread, not a single point prediction
        lt_b = min(d / BULLET_SPEED, 0.9) * (0.3 + 0.45 * (int(v["frame"] // 7) % 3))
        aim = unit((en["x"] + en["vx"] * lt_b - me["x"],
                    en["y"] + en["vy"] * lt_b - me["y"]))
        # post-fire fence: the punish committed, fence the reply window
        if 0.1 < t - self.fire_t < 0.9 and me["cd_sh"] <= 1e-6 and d < 8.0:
            shld = 1
            aim = unit((me["x"] - en["x"], me["y"] - en["y"]))
        if n_threat >= 3 and me["cd_sh"] <= 1e-6 and me["cd_da"] > 0.1:
            shld = 1
            aim = unit((me["x"] - en["x"], me["y"] - en["y"]))
        if abs(me["x"]) > v["zone"][0] - 1.0 or abs(me["y"]) > v["zone"][1] - 1.0:
            mv = unit((-me["x"] * 0.3, -me["y"] * 0.3))   # stay in the zone
        mb_a = missile_fence_block(me, v, 2.4)
        if mb_a is not None:
            shld = 1
            aim = unit(mb_a)
        return act(mv, aim, gun, ms, shld, dash)


class TumblerBot:
    """Dash-spam knife fighter: closes weaving, dashes CONTINUOUSLY (25 u/s
    defeats their espeed<24 burst veto; 9f immunity + 41/s bleed math makes
    it nearly free even in the zone), bursts only point-blank or on their
    dash-in landing (they are locked for 0.15 s on arrival and its gun is
    up exactly because they just spent the edge).
    v2: dash budget for the fire edge — a straight-line tumble dashes INTO
    fans and dies to the bounce; now when their gun is hot inside 4, hold
    the dash and CROSS the fan (dash ignores bullets), rotated 25 deg so
    the crossing lane drifts."""
    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        dx, dy = en["x"] - me["x"], en["y"] - me["y"]
        d = max((dx * dx + dy * dy) ** 0.5, 1e-6)
        u = (dx / d, dy / d)
        perp = (-u[1], u[0])
        espeed = (en["vx"] ** 2 + en["vy"] ** 2) ** 0.5
        dash, mv, aim, gun, ms = 0, perp, u, 0, 0
        fan_hot = en["cd_mg"] < 0.55
        fan_air = en["cd_mg"] > 1.85 and d < 4.0
        cross = fan_air and me["cd_da"] <= 1e-6       # cross THE fan
        rot_s = (1.0 if (int(v["frame"] / 20) % 2) else -1.0)
        if cross:
            cosr, sinr = np.cos(0.44 * rot_s), np.sin(0.44 * rot_s)
            dash = 1
            mv = unit((perp[0] * cosr - perp[1] * sinr,
                       perp[0] * sinr + perp[1] * cosr))
        elif me["cd_da"] <= 1e-6 and not (fan_hot and d < 4.0):
            dash = 1
            sgn = 1.0 if (int(v["frame"] / 30) % 2) else -1.0
            if d < 2.0:
                mv = unit((u[0] * 0.65 + perp[0] * sgn * 0.35,      # orbit THEM
                           u[1] * 0.65 + perp[1] * sgn * 0.35))
            elif d > 5.0:
                mv = unit((u[0] * 0.8 + perp[0] * sgn * 0.2,        # close
                           u[1] * 0.8 + perp[1] * sgn * 0.2))
            else:
                mv = unit((perp[0] * sgn, perp[1] * sgn))
        else:
            sgn = 1.0 if (int(v["frame"] / 30) % 2) else -1.0
            mv = unit((u[0] * (0.9 if d > 3.0 else -0.4) + perp[0] * sgn * 0.4,
                       u[1] * (0.9 if d > 3.0 else -0.4) + perp[1] * sgn * 0.4))
        if me["cd_mg"] <= 1e-6 and d < 2.6:
            gun = 1                     # point-blank or their dash-in landing
        if espeed > 20 and d < 5.0 and me["cd_mg"] <= 1e-6:
            gun = 1
        if me["cd_ms"] <= 1e-6 and d > 4.5:
            ms = 1
        lead_t = min(d / BULLET_SPEED, 0.9) * (0.55 + 0.35 * (int(v["frame"] // 9) % 2))
        aim = unit((en["x"] + en["vx"] * lead_t - me["x"],
                    en["y"] + en["vy"] * lead_t - me["y"]))
        if abs(me["x"]) > v["zone"][0] - 0.8 or abs(me["y"]) > v["zone"][1] - 0.8:
            mv = unit((-me["x"] * 0.35 + (mv[0] or 0) * 0.2,
                       -me["y"] * 0.35 + (mv[1] or 0) * 0.2))
        md_a = missile_dash_block(me, v, me["cd_da"], 1.8)
        if md_a is not None:
            rs = 1 if int(v["frame"] / 20) % 2 else -1
            cr, sr = np.cos(0.3 * rs), np.sin(0.3 * rs)
            return act(unit((md_a[0] * cr - md_a[1] * sr,
                             md_a[0] * sr + md_a[1] * cr)), aim, gun, 0, 0, 1)
        return act(mv, aim, gun, ms, 0, dash)


class WardenBot:
    """Zone-race specialist: NEVER outside the zone-inset, orbits us at 5-7,
    fences+fans our advances, punishes dash-ins onto our forced landing,
    holds dead center from t=25.  You must beat a defender inside the
    shrinking zone — outside-bleed accounting does not apply."""
    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        t = v["t"]
        dx, dy = en["x"] - me["x"], en["y"] - me["y"]
        d = max((dx * dx + dy * dy) ** 0.5, 1e-6)
        u = (dx / d, dy / d)
        perp = (-u[1], u[0])
        espeed = (en["vx"] ** 2 + en["vy"] ** 2) ** 0.5
        sgn = 1.0 if (int(v["frame"] / 42) % 2) else -1.0
        mv = unit((perp[0] * sgn, perp[1] * sgn))
        if d < 5.0:
            mv = unit((-u[0] * 0.7 + perp[0] * sgn * 0.3,
                       -u[1] * 0.7 + perp[1] * sgn * 0.3))
        elif d > 7.0 and t < 25.0:
            mv = unit((u[0] * 0.6 + perp[0] * sgn * 0.4,
                       u[1] * 0.6 + perp[1] * sgn * 0.4))
        if t >= 25.0:
            mv = unit(((-me["x"] * 0.5 + (-u[0] if d < 4 else perp[0] * sgn * 0.5)),
                       (-me["y"] * 0.5 + (-u[1] if d < 4 else perp[1] * sgn * 0.5))))
        zx, zy = v["zone"]
        if abs(me["x"]) > zx - 1.2 or abs(me["y"]) > zy - 1.2:
            mv = unit((-me["x"], -me["y"]))
        dash = gun = ms = shld = 0
        if espeed > 20 and d < 6.0:        # their dash-in: fence + punish landing
            shld = me["cd_sh"] <= 1e-6
            dash = me["cd_da"] <= 1e-6
            mv = unit((-u[0] * 0.8 + perp[0] * 0.2, -u[1] * 0.8 + perp[1] * 0.2))
            lx, ly = en["x"] + en["vx"] * 0.22, en["y"] + en["vy"] * 0.22
            aim = unit((lx - me["x"], ly - me["y"]))
            if me["cd_mg"] <= 1e-6:
                gun = 1
            return act(mv, aim, gun, 0, shld, dash)
        if d < 8.5 and me["cd_sh"] <= 1e-6 and me["cd_mg"] < 0.5:
            shld = 1
            # OBLIQUE picket: a fence square on the bore also mutes the
            # owner.  Angled ~35 deg the plane still cuts the enemy's
            # fan wave while our own muzzle lane slips past the edge —
            # the picket costs nothing and covers a half-strafe
            side = 1.0 if (int(v["frame"] / 40) % 2) else -1.0
            rot = 0.62 * side
            aim = unit((u[0] * np.cos(rot) - u[1] * np.sin(rot),
                        u[0] * np.sin(rot) + u[1] * np.cos(rot)))
            return act(mv, aim, 0, 0, 1, 0)
        if me["cd_mg"] <= 1e-6 and d < 13.0 and espeed < 18.0:
            lead_t = min(d / BULLET_SPEED, 0.9)
            aim = unit((en["x"] + en["vx"] * lead_t - me["x"],
                        en["y"] + en["vy"] * lead_t - me["y"]))
            gun = 1
            if me["cd_ms"] <= 1e-6 and 5.0 < d < 11.0:
                ms = 1
            return act(mv, aim, gun, ms, 0, 0)
        lead_t = min(d / BULLET_SPEED, 0.9)
        aim = unit((en["x"] + en["vx"] * lead_t - me["x"],
                    en["y"] + en["vy"] * lead_t - me["y"]))
        mb_a = missile_fence_block(me, v, 2.6)
        if mb_a is not None:
            aim = unit(mb_a)
            return act(mv, aim, 0, 0, 1, 0)
        return act(mv, aim, 0, 0, 0, 0)


class CrossBot:
    """Crossfire duelist: kites 10-13 with LCG jitter (breaks velocity-lead
    prediction), launches a missile then fans OUR dodge lane 0.45 s later
    (exactly the missile-forces-move/burst-covers-lane pattern), shields at
    45 deg against fan waves, dash-backs on dash-in attempts."""
    def _reset(self):
        self.ms_t = -9.0
        self.orb = 1.0
        self.next_swap = 4.0

    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        if v["frame"] == 0:
            self._reset()
        t = v["t"]
        if t > self.next_swap:
            self.orb *= -1.0
            self.next_swap = t + 0.35 + (t * 5.13 % 0.5)
        dx, dy = en["x"] - me["x"], en["y"] - me["y"]
        d = max((dx * dx + dy * dy) ** 0.5, 1e-6)
        u = (dx / d, dy / d)
        perp = (-u[1] * self.orb, u[0] * self.orb)
        espeed = (en["vx"] ** 2 + en["vy"] ** 2) ** 0.5
        mv = perp
        if d < 9.5:
            mv = unit((-u[0] * 0.75 + perp[0] * 0.35, -u[1] * 0.75 + perp[1] * 0.35))
        elif d > 12.5:
            mv = unit((u[0] * 0.7 + perp[0] * 0.3, u[1] * 0.7 + perp[1] * 0.3))
        lead_t = min(d / BULLET_SPEED, 0.9)
        aim = unit((en["x"] + en["vx"] * lead_t - me["x"],
                    en["y"] + en["vy"] * lead_t - me["y"]))
        gun = ms = shld = dash = 0
        # crossfire: missile out, fan the dodge lane shortly after
        if me["cd_ms"] <= 1e-6 and 9.0 <= d <= 13.0 and me["cd_mg"] < 1.2:
            ms = 1
            self.ms_t = t
        elif me["cd_mg"] <= 1e-6 and 0.2 <= t - self.ms_t <= 1.0:
            evx, evy = en["vx"], en["vy"]
            if espeed < 1.0:
                evx, evy = perp[0] * 7.0, perp[1] * 7.0
            fx, fy = en["x"] + evx * 0.7, en["y"] + evy * 0.7 + self.orb * 1.2
            aim = unit((fx - me["x"], fy - me["y"]))
            gun = 1
        elif me["cd_mg"] <= 1e-6 and d < 13.0 and espeed < 16.0:
            gun = 1
        n_threat = 0
        for b in v["bullets"]:
            rel = (me["x"] - b[0]) * -b[2] + (me["y"] - b[1]) * -b[3]
            if rel > 0 and rel < (BULLET_SPEED * 0.8) ** 2:
                cpa2 = (b[0] + b[2] * 0.3 - me["x"]) ** 2 + (b[1] + b[3] * 0.3 - me["y"]) ** 2
                if cpa2 < 2.6:
                    n_threat += 1
        if n_threat >= 3 and me["cd_sh"] <= 1e-6:
            shld = 1
            # fix: the old 45-deg expression collapsed into a mirrored
            # rotate (sign error in the brackets) — clean oblique so the
            # picket actually cuts the fan wave and the crossfire lane
            # through the edge stays open
            ca, sa = np.cos(0.72 * self.orb), np.sin(0.72 * self.orb)
            aim = unit((u[0] * ca - u[1] * sa, u[0] * sa + u[1] * ca))
        if espeed > 20 and d < 8.0 and me["cd_da"] <= 1e-6:
            dash = 1
            mv = unit((-u[0] * 0.8 + perp[0] * 0.2, -u[1] * 0.8 + perp[1] * 0.2))
        zx, zy = v["zone"]
        if abs(me["x"]) > zx - 1.0 or abs(me["y"]) > zy - 1.0:
            mv = unit((-me["x"] * 0.4, -me["y"] * 0.4))
        mb_a = missile_fence_block(me, v, 2.2)
        if mb_a is not None and shld == 0:
            shld = 1
            aim = unit(mb_a)
        return act(mv, aim, gun, ms, shld, dash)


ALL_BASELINES.update({"joker": JokerBot, "tumbler": TumblerBot,
                      "warden": WardenBot, "cross": CrossBot})
if Vulture is not None:
    ALL_BASELINES.update({"mirror": Vulture})
if VultureOld is not None:
    ALL_BASELINES.update({"vultureold": VultureOld})


# =====================================================================
# Generalist suite: same proven heuristics, different global approaches,
# shifted hyperparameters, some heuristics deliberately dropped.
# =====================================================================

class SentinelBot:
    """Tempo trader: the ONLY gate for aggression is the enemy's reload
    window (engage iff their gun down), holds band K, dash-back after every
    fire.  No crossfire, no zoning, no baiting — pure tempo."""
    K = dict(band=6.5, gap=1.5)
    def _reset(self):
        self.fire_t = -9.0
        self.en_fire_t = -9.0
    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        if v["frame"] == 0:
            self._reset()
        if len(v["bullets"]):
            self.en_fire_t = v["t"]
        K = self.K
        d = max(((en["x"] - me["x"]) ** 2 + (en["y"] - me["y"]) ** 2) ** 0.5, 1e-6)
        u = ((en["x"] - me["x"]) / d, (en["y"] - me["y"]) / d)
        perp = (-u[1], u[0])
        sgn = 1.0 if (int(v["frame"] / 36) % 2) else -1.0
        # a PASSIVE enemy is permanently inside its reload window: cd_mg
        # pinned at 0 with no shot for 3.5 s means the tempo gate must not
        # read "their gun is coming" forever (traced stonewall 592149359:
        # we orbited at band 8.0 outside the shrinking zone for 31 s and
        # died 0/1000 without firing once - the camper never reloads, so
        # 'their_ready' never opened the d<14 fire branch)
        their_ready = (en["cd_mg"] < 1.0 and
                       v["t"] - self.en_fire_t < 3.5)
        if their_ready:
            tb = K["band"] + K["gap"]
            mv = unit((-u[0] * 0.9 + perp[0] * sgn * 0.3,
                       -u[1] * 0.9 + perp[1] * sgn * 0.3)) if d < tb else perp
        else:
            tb = K["band"]
            mv = unit((u[0] * 0.8 + perp[0] * sgn * 0.45,
                       u[1] * 0.8 + perp[1] * sgn * 0.45)) if d > tb else \
                 unit((perp[0] * sgn, perp[1] * sgn))
        gun = 1 if (me["cd_mg"] <= 1e-6 and d < 14.0 and
                    (not their_ready or d < 3.0)) else 0
        if gun and me["cd_da"] <= 1e-6 and d > 3.0:
            pass  # reserved: post-fan dash-in slot (see dash branch below)
        dash = 1 if (0.1 < v["t"] - self.fire_t < 0.5 and me["cd_da"] <= 1e-6 and d < 5.0) else 0
        if dash:
            mv = unit((-u[0] * 0.85 + perp[0] * 0.2, -u[1] * 0.85 + perp[1] * 0.2))
        if gun:
            self.fire_t = v["t"]
        shld = 0
        # tempo signature: the trade is banked, now fence the reply lane
        # (oblique — a bore-square picket would mute the NEXT fan)
        if 0.0 < v["t"] - self.fire_t < 1.1 and me["cd_sh"] <= 1e-6 and \
                3.5 < d < 9.0:
            shld = 1
            rot = 0.58 * (1.0 if (int(v["frame"] / 35) % 2) else -1.0)
            aim = unit((u[0] * np.cos(rot) - u[1] * np.sin(rot),
                        u[0] * np.sin(rot) + u[1] * np.cos(rot)))
            gun = 0
        n_th = 0
        for b in v["bullets"]:
            rel = (me["x"] - b[0]) * -b[2] + (me["y"] - b[1]) * -b[3]
            if rel > 0 and rel < (BULLET_SPEED * 0.8) ** 2:
                if (b[0] + b[2] * 0.3 - me["x"]) ** 2 + (b[1] + b[3] * 0.3 - me["y"]) ** 2 < 2.6:
                    n_th += 1
        if n_th >= 3 and me["cd_sh"] <= 1e-6:
            shld = 1
        if abs(me["x"]) > v["zone"][0] - 1.0 or abs(me["y"]) > v["zone"][1] - 1.0:
            mv = unit((-me["x"] * 0.4, -me["y"] * 0.4))
        lt = min(d / BULLET_SPEED, 0.9)
        aim = unit((en["x"] + en["vx"] * lt - me["x"], en["y"] + en["vy"] * lt - me["y"]))
        mb_a = missile_fence_block(me, v, 1.8)
        if mb_a is not None:
            shld = 1
            aim = unit(mb_a)
            gun = 0
        return act(mv, aim, gun, 0, shld, dash)


class StrikerBot:
    """Pressure fighter: always inside 5, fans whenever its corridor test
    passes (wider, guest), missile+fan sync, dash-in when our reload is
    deep.  Zone gravity is hard center — trades the bleed math on purpose."""
    K = dict(align=0.72, dash_gap=0.9)
    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        K = self.K
        d = max(((en["x"] - me["x"]) ** 2 + (en["y"] - me["y"]) ** 2) ** 0.5, 1e-6)
        u = ((en["x"] - me["x"]) / d, (en["y"] - me["y"]) / d)
        perp = (-u[1], u[0])
        sgn = 1.0 if (int(v["frame"] / 26) % 2) else -1.0
        mv = unit((u[0] * 0.85 + perp[0] * sgn * 0.5,
                   u[1] * 0.85 + perp[1] * sgn * 0.5)) if d > 4.0 else perp
        lt = min(d / BULLET_SPEED, 0.9)
        tgt = (en["x"] + en["vx"] * lt, en["y"] + en["vy"] * lt)
        aim = unit((tgt[0] - me["x"], tgt[1] - me["y"]))
        gun = ms = shld = dash = 0
        corr = abs(aim[0] * u[1] - aim[1] * u[0]) < 0.25
        blocked = segment_blocked(me["x"] + aim[0] * 0.7, me["y"] + aim[1] * 0.7,
                                  tgt[0], tgt[1], v["walls"], v["shields"],
                                  0.30 + 0.06 * d)
        if me["cd_mg"] <= 1e-6 and d < 14.0 and corr and not blocked:
            gun = 1
        if me["cd_ms"] <= 1e-6 and 4.0 < d < 12.0 and blocked:
            ms = 1
        if en["cd_mg"] > K["dash_gap"] and 2.5 < d < 6.0 and me["cd_da"] <= 1e-6:
            dash = 1
            mv = u
            lt2 = min(d / BULLET_SPEED, 0.6)
            aim = unit((en["x"] + en["vx"] * lt2 - me["x"],
                        en["y"] + en["vy"] * lt2 - me["y"]))
            gun = 1 if me["cd_mg"] <= 1e-6 else 0
        n_th = 0
        for b in v["bullets"]:
            rel = (me["x"] - b[0]) * -b[2] + (me["y"] - b[1]) * -b[3]
            if rel > 0 and rel < (BULLET_SPEED * 0.8) ** 2:
                if (b[0] + b[2] * 0.3 - me["x"]) ** 2 + (b[1] + b[3] * 0.3 - me["y"]) ** 2 < 2.6:
                    n_th += 1
        if n_th >= 3 and me["cd_sh"] <= 1e-6:
            shld = 1
            aim = unit((me["x"] - en["x"], me["y"] - en["y"]))
        if v["t"] > 22.0:
            mv = unit((mv[0] - me["x"] * 0.25, mv[1] - me["y"] * 0.25))
        if abs(me["x"]) > v["zone"][0] - 0.8 or abs(me["y"]) > v["zone"][1] - 0.8:
            mv = unit((-me["x"], -me["y"]))
        gun_gated = me["cd_mg"] <= 1e-6 and d < 14.0 and corr and not blocked
        mb_a = missile_fence_block(me, v, 2.2)
        if mb_a is not None:
            shld = 1
            aim = unit(mb_a)
            gun = 0
        return act(mv, aim, 1 if gun_gated else 0, ms, shld, dash)


class StonewallBot:
    """Defense-in-depth: cycles pickets toward us at alternating 45 deg
    offsets, chips ONLY via crossfire through the fence gaps, never leaves
    the zone, never dashes (on purpose — no mobility heuristic).

    Round-3 floor-lift (traced joker 862777806, 24/120 floor): the garrison
    died two ways, both general.  (1) STATIC SILHOUETTE: converged to the
    anchor and froze there 18 s — a fixed target any committer pre-aims.
    (2) BREACH DEATH: once the enemy crossed inside the picket plane
    (d<2.0) their fire spawns unblockable point-blank while our lane
    discipline keeps single shots; at 220/32 the gun was cold and the
    wall irrelevant.  Fixes are fortress-native, no mobility heuristic
    added: the ramparts PATROL (slow 2.45 u/s walk, never a dash), the
    garrison gives the BROADSIDE at the breach (fan at knife range beats
    single-lane trades), and while the broadside reloads the line RETIRES
    behind the wall (open distance past the 2.0 plane so the picket eats
    their fans again)."""
    def _reset(self):
        self.tick = 0
        self.picket_t = -9.0
    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        if v["frame"] == 0:
            self._reset()
        self.tick += 1
        d = max(((en["x"] - me["x"]) ** 2 + (en["y"] - me["y"]) ** 2) ** 0.5, 1e-6)
        u = ((en["x"] - me["x"]) / d, (en["y"] - me["y"]) / d)
        mv = (0.0, 0.0)
        if abs(me["x"]) > 2.0 or abs(me["y"]) > 1.5:
            mv = unit((-me["x"] * 0.3, -me["y"] * 0.3))
        else:
            # RAMPART PATROL: a frozen garrison is a pre-aimed target
            # (traced joker 862777806: 18 s on (-1.63,-0.16)).  Slow walk
            # on a lissajous beat, ~2.45 u/s — patrol, never a dash.
            ph = v["t"] * 1.26
            mv = (0.35 * np.cos(ph), 0.35 * np.sin(ph * 0.8))
        shld = ms = gun = 0
        # ANTI-AIR FIRST (traced vs rush 463270971: the t=0 picket burned
        # the shield cooldown and the picket branch early-returned BEFORE
        # the missile-fence check ever ran - the opening warhead hit the
        # bare hull for 400 at t=1.7).  Steel in the air outranks the wall:
        # when a warhead converges, the fence goes across its rail.
        mb_early = missile_fence_late(me, v, 2.4)
        if mb_early is not None and me["cd_sh"] <= 1e-6:
            return act(mv, unit(mb_early), 0, 0, 1, 0)
        # PICKET ON THE PRESS (d<6): the garrison holds its ram until the
        # siege engine is sighted or the enemy truly commits.  Traced rush
        # 463270971: at spawn d~10.5 < 11 the picket cast on the FIRST
        # decision, the cooldown burned, and the opening warhead hit the
        # bare hull at t=1.7 - the late AA fence (above) can only preempt
        # if the ram is still holstered.  Volley cover from beyond 6 stays
        # with the THREAT FENCE below (n_th>=3, any range) - that is what
        # catches striker's fans (regression 1028649391 was the sidestep,
        # since retired, not the picket range).
        if d < 6.0 and me["cd_sh"] <= 1e-6 and \
                v["t"] - self.picket_t > 9.5:
            shld = 1
            self.picket_t = v["t"]
            if me["cd_ms"] <= 1e-6 and 5.0 < d < 10.0:
                ms = 1
                rot = 0.7 if (self.tick % 2) else -0.7
                ax_, ay_ = u
                aim = unit((ax_ * 0.77 - ay_ * 0.64 * rot / 0.7,
                            ay_ * 0.77 + ax_ * 0.64 * rot / 0.7))
                return act(mv, aim, 0, 1, 1, 0)
            aim = u
            # the enemy INSIDE our own picket plane is the crossfire gap:
            # with them between us and the plane the fan hits their hull
            # before it can reach the picket (muzzle 0.7, plane 2.0, hull
            # 0.419 -> true out to d<2.5), so the mute rule does not apply
            g = 1 if (me["cd_mg"] <= 1e-6 and d < 2.5) else 0
            # BROADSIDE AT THE BREACH + RETIRE WHILE RELOADING: inside the
            # plane their fire is unblockable, so the knife trade must be
            # a fan, and while it reloads the line gives ground so their
            # next fan crosses the picket plane again.
            if d < 3.4:
                if me["cd_mg"] <= 1e-6:
                    g = 1
                else:
                    mv = unit((-u[0] - me["x"] * 0.4,
                               -u[1] - me["y"] * 0.4))
            return act(mv, aim, g, 0, 1, 0)
        lt = min(d / BULLET_SPEED, 0.9)
        aim = unit((en["x"] + en["vx"] * lt - me["x"],
                    en["y"] + en["vy"] * lt - me["y"]))
        # lane discipline is the BLOCKED check (crossfire through the
        # gaps); the old corr bore-window on top of it vetoed every
        # ballistic lead shot at a strafing kiter (traced harasser
        # 1027106298: enemy kiting at d 11.8-19.5, lead aim 30+ deg off
        # bore by design, corr failed every tick, zero shots, 0/1000)
        blocked = segment_blocked(me["x"] + aim[0] * 0.7, me["y"] + aim[1] * 0.7,
                                  en["x"], en["y"], v["walls"], v["shields"], 0.15)
        # sky noise: how much of their steel is actually inbound right now
        n_th_sky = 0
        for b in v["bullets"]:
            rel = (me["x"] - b[0]) * -b[2] + (me["y"] - b[1]) * -b[3]
            if rel > 0 and rel < (BULLET_SPEED * 0.8) ** 2:
                if (b[0] + b[2] * 0.3 - me["x"]) ** 2 + \
                        (b[1] + b[3] * 0.3 - me["y"]) ** 2 < 2.6:
                    n_th_sky += 1
        # FIGHT FROM THE GAP - RETIRED (traced iterations vs rush
        # 463270971 / striker 1028649391 / joker 45992022: every sidestep
        # gate that opens the lane off the picket trades a win elsewhere -
        # the picket line IS the firing solution for this bot; the lane
        # mute is only fatal when the enemy can out-wait the fence, and
        # the late AA fence + widened crossfire gap carry that case).
        if me["cd_mg"] <= 1e-6 and not blocked and d < 14.0:
            gun = 1
        # main-flow breach clause: same broadside/retire contract as the
        # picket branch — at knife range the fan is the wall's voice, and
        # a reloading line yields ground back behind the picket plane.
        if d < 3.4:
            if me["cd_mg"] <= 1e-6:
                gun = 1
            else:
                mv = unit((-u[0] - me["x"] * 0.4, -u[1] - me["y"] * 0.4))
        ZX = v["zone"]
        if abs(me["x"]) > ZX[0] - 1.2 or abs(me["y"]) > ZX[1] - 1.2:
            mv = unit((-me["x"], -me["y"]))
        mb_a = missile_fence_block(me, v, 2.4)
        if mb_a is not None:
            aim = unit(mb_a)
            return act(mv, aim, 0, 0, 1, 0)
        # THREAT FENCE: the picket branch only covered d<11 - a kiter
        # volleying from outside picket range landed whole fans on an
        # undefended hull (traced harasser 1027106298: enemy at d 12-19.5
        # for the whole match, zero pickets, 0/1000).  Incoming steel is
        # the defense trigger, not the enemy's position.
        n_th = 0
        for b in v["bullets"]:
            rel = (me["x"] - b[0]) * -b[2] + (me["y"] - b[1]) * -b[3]
            if rel > 0 and rel < (BULLET_SPEED * 0.8) ** 2:
                if (b[0] + b[2] * 0.3 - me["x"]) ** 2 + \
                        (b[1] + b[3] * 0.3 - me["y"]) ** 2 < 2.6:
                    n_th += 1
        if n_th >= 3 and me["cd_sh"] <= 1e-6 and \
                v["t"] - self.picket_t > 9.5:
            shld = 1
            self.picket_t = v["t"]
        return act(mv, aim, gun, ms, shld, 0)


class HarasserBot:
    """Chip & disengage: fires ONLY inside our reload window, then dash-out
    the same edge.  Never shields, never closes past 8 unless we bleed.
    Gun timing is everything — tests our reply-window discipline."""
    def _reset(self):
        self.fire_t = -9.0
    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        if v["frame"] == 0:
            self._reset()
        d = max(((en["x"] - me["x"]) ** 2 + (en["y"] - me["y"]) ** 2) ** 0.5, 1e-6)
        u = ((en["x"] - me["x"]) / d, (en["y"] - me["y"]) / d)
        perp = (-u[1], u[0])
        sgn = 1.0 if (int(v["frame"] / 33) % 2) else -1.0
        window = en["cd_mg"] > 1.2
        if window and d > 7.5:
            mv = unit((u[0] * 0.9 + perp[0] * sgn * 0.2, u[1] * 0.9 + perp[1] * sgn * 0.2))
        elif d < 5.5:
            mv = unit((-u[0] * 0.85 + perp[0] * sgn * 0.3, -u[1] * 0.85 + perp[1] * sgn * 0.3))
        else:
            mv = unit((perp[0] * sgn, perp[1] * sgn))
        gun = 1 if (window and me["cd_mg"] <= 1e-6 and d < 13.0) else 0
        dash = 1 if (gun or (0.0 < v["t"] - self.fire_t < 0.45)) and \
            me["cd_da"] <= 1e-6 and d < 6.0 else 0
        if dash:
            mv = unit((-u[0] * 0.75 + perp[0] * sgn * 0.35, -u[1] * 0.75 + perp[1] * sgn * 0.35))
        if gun:
            self.fire_t = v["t"]
        # landing-punish crossfire ( Harasser-style: the enemy's jump-out
        # after ITS burst is a schedule ): when their gun just spent AND
        # speed spiked (dash telegraph), the fan goes at the LANDING,
        # arriving well past the 9 immunity frames
        if en["cd_mg"] > 1.85 and (en["vx"] * en["vx"] + en["vy"] * en["vy"]) > 380.0 \
                and me["cd_mg"] <= 1e-6 and d < 12.0:
            lx, ly = en["x"] + en["vx"] * 0.26, en["y"] + en["vy"] * 0.26
            aim = unit((lx - me["x"], ly - me["y"]))
            gun = 1
            self.fire_t = v["t"]
        if me["cd_ms"] <= 1e-6 and 7.0 < d < 12.0:
            lt = min(d / BULLET_SPEED, 0.9)
            aim = unit((en["x"] + en["vx"] * lt - me["x"], en["y"] + en["vy"] * lt - me["y"]))
            return act(mv, aim, gun, 1, 0, dash)
        lt = min(d / BULLET_SPEED, 0.9)
        aim = unit((en["x"] + en["vx"] * lt - me["x"], en["y"] + en["vy"] * lt - me["y"]))
        if abs(me["x"]) > v["zone"][0] - 1.0 or abs(me["y"]) > v["zone"][1] - 1.0:
            mv = unit((-me["x"] * 0.5, -me["y"] * 0.5))
        md_a = missile_dash_block(me, v, me["cd_da"], 1.8)
        if md_a is not None:
            return act(md_a, aim, gun, 0, 0, 1)
        return act(mv, aim, gun, 0, 0, dash)


class EdgeRunnerBot:
    """Edge-hugger: fights along the long wall line, fans down its x-line,
    missile crossfire from the wall, dashes ALONG the wall (never away).
    ZONE-EDGE EDITION: the wall we run is the SAFE RECTANGLE's edge, not
    the arena's - the rect shrinks linearly to zero scale at t=40
    (GameRules.cs), so an arena-edge run is a 30 s bleed sentence (traced
    vs sentinel 299071158: pinned at y=-7.3 from t=8, 50 hp/s from t=12,
    dead by geometry while the enemy camped the interior).  Running the
    rect's edge keeps the identity - wall-line fans, along-wall dashes,
    reaction-wedge shrink - and the shrink spirals us toward the fort
    for free."""
    def _reset(self):
        self.orb = 1.0
    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        if v["frame"] == 0:
            self.orb = 1.0
        zx, zy = v["zone"]
        sgn = 1.0 if (int(v["frame"] / 48) % 2) else -1.0
        # run the rect's long side, one margin INSIDE the zone edge: chase
        # the line, don't blast past it (the old y-component only pushed
        # further out once beyond the line - the runner died pinned to the
        # arena wall bleeding 50/s)
        y_line = (zy - 1.6) * (1.0 if me["y"] >= 0 else -1.0)
        mv_y = max(-0.8, min(0.8, (y_line - me["y"]) * 0.8))
        mv = (sgn, mv_y)
        d = max(((en["x"] - me["x"]) ** 2 + (en["y"] - me["y"]) ** 2) ** 0.5, 1e-6)
        if d < 5.0:
            mv = (mv[0] * 0.9 + (1 if me["y"] > 0 else -1) * -0.6,
                  (1 if me["y"] > 0 else -1) * 0.85 + mv_y)
        gun = 1 if (me["cd_mg"] <= 1e-6 and d < 15.0 and
                    abs(en["x"] - me["x"]) < 2.2) else 0
        ms = 1 if (me["cd_ms"] <= 1e-6 and 6.0 < d < 13.0) else 0
        dash = 1 if (me["cd_da"] <= 1e-6 and d < 6.0) else 0
        # rect x-clamp: never run past the shrinking x-edge - reverse AND
        # bias inward (a pure sgn flip oscillates on the boundary line)
        if abs(me["x"]) > zx - 1.5:
            mv = (-0.6 if me["x"] > 0 else 0.6, mv[1])
        lt = min(d / BULLET_SPEED, 0.9)
        aim = unit((en["x"] + en["vx"] * lt - me["x"], en["y"] + en["vy"] * lt - me["y"]))
        md_a = missile_dash_block(me, v, me["cd_da"], 1.8)
        if md_a is not None:
            return act(md_a, aim, 0, 0, 0, 1)
        return act(mv, aim, gun, ms, 0, dash)


class FeinterBot:
    """Feint rusher: closes like a rusher to 3.5, then peels off at a wide
    angle for ~0.8 s, repeating — punishes dash-in with the peel because our
    pre-band commitments whiff.  Commits a REAL dash-in only when our dash
    is down (we cannot counter-dash), then bands us."""
    def _reset(self):
        self.mode_t = 0.0
        self.mode_in = True
    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        if v["frame"] == 0:
            self._reset()
        t, fr = v["t"], v["frame"]
        if t - self.mode_t > 0.8:
            self.mode_in = not self.mode_in
            self.mode_t = t
        d = max(((en["x"] - me["x"]) ** 2 + (en["y"] - me["y"]) ** 2) ** 0.5, 1e-6)
        u = ((en["x"] - me["x"]) / d, (en["y"] - me["y"]) / d)
        perp = (-u[1], u[0])
        sgn = 1.0 if (int(fr / 37) % 2) else -1.0
        commit = en["cd_da"] > 0.55 and d < 4.6
        dash = 0
        if commit:
            mv = u
            if d < 3.6 and me["cd_da"] <= 1e-6:
                dash = 1
        elif not self.mode_in and d < 4.5:
            mv = unit((-u[0] * 0.55 + perp[0] * sgn * 0.75,
                       -u[1] * 0.55 + perp[1] * sgn * 0.75))
        else:
            mv = unit((u[0] * 0.8 + perp[0] * sgn * 0.55,
                       u[1] * 0.8 + perp[1] * sgn * 0.55))
        # pressure identity: peel-frames are not pass-frames — fan at
        # pressure range too, and the peel dash-out fires the instant the
        # point-blank burst spends (never stand in the reply band)
        if commit and d < 2.6 and me["cd_da"] <= 1e-6:
            dash = 1
            mv = unit((-u[0] * 0.8 + perp[0] * 0.2, -u[1] * 0.8 + perp[1] * 0.2))
        gun = 1 if (me["cd_mg"] <= 1e-6 and (d < 2.6 or (commit and d < 4.0)
                                             or d < 10.0)) else 0
        ms = 1 if (me["cd_ms"] <= 1e-6 and 4.5 < d < 10.0 and not commit) else 0
        lt = min(d / BULLET_SPEED, 0.9)
        aim = unit((en["x"] + en["vx"] * lt - me["x"], en["y"] + en["vy"] * lt - me["y"]))
        if abs(me["x"]) > v["zone"][0] - 1.0 or abs(me["y"]) > v["zone"][1] - 1.0:
            mv = unit((-me["x"] * 0.4, -me["y"] * 0.4))
        md_a = missile_dash_block(me, v, me["cd_da"], 1.8)
        if md_a is not None:
            return act(md_a, aim, 0, 0, 0, 1)
        return act(mv, aim, gun, ms, 0, dash)


def v_t_side():
    return True


class ViceBot:
    """Landing hunter: never approaches (holds 6-9), NEVER shoots before the
    enemy's reload opens EXCEPT at a dash.  The whole kit is the telegraph:
    a dash commits 3.75 u over 0.15 s — the landing spot is public the
    instant speed spikes.  Vice fires the fan at the LANDING (arriving
    ~0.2 s later, past the 9 immunity frames), fences nothing else, and
    closes only onto a dash-spent target.  Different axis from Vulture:
    pure reaction punish, no forecast, no crossfire."""
    def _reset(self):
        self.last_land_t = -9.0

    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        if v["frame"] == 0:
            self._reset()
        t = v["t"]
        dx, dy = en["x"] - me["x"], en["y"] - me["y"]
        d = max((dx * dx + dy * dy) ** 0.5, 1e-6)
        u = (dx / d, dy / d)
        perp = (-u[1], u[0])
        espeed = (en["vx"] ** 2 + en["vy"] ** 2) ** 0.5
        sgn = 1.0 if (int(v["frame"] / 41) % 2) else -1.0
        e_spent = en["cd_da"] > 0.2
        # hold the ring; steal one step when their dash is down
        if e_spent and d > 3.2:
            mv = unit((u[0] * 0.85 + perp[0] * sgn * 0.3,
                       u[1] * 0.85 + perp[1] * sgn * 0.3))
        elif d < 5.5:
            mv = unit((-u[0] * 0.9 + perp[0] * sgn * 0.25,
                       -u[1] * 0.9 + perp[1] * sgn * 0.25))
        else:
            mv = unit((perp[0] * sgn, perp[1] * sgn))
        gun = 0
        # THE punish: fan the landing.  Speed spike == dash in flight;
        # the landing is en + v*0.15 (25 u/s x 0.15 s), bullets arrive
        # 0.55-0.75 s after the spike — immunity long over
        if espeed > 20.0 and me["cd_mg"] <= 1e-6 and d < 12.0:
            lx, ly = en["x"] + en["vx"] * 0.17, en["y"] + en["vy"] * 0.17
            aim = unit((lx - me["x"], ly - me["y"]))
            gun = 1
            self.last_land_t = t
            return act(mv, aim, 1, 0, 0, 0)
        # civilian fire only in their reload window (tempo discipline)
        if me["cd_mg"] <= 1e-6 and en["cd_mg"] > 1.2 and d < 13.0:
            lt = min(d / BULLET_SPEED, 0.9) * (0.4 + 0.35 * (int(v["frame"] // 9) % 2))
            aim = unit((en["x"] + en["vx"] * lt - me["x"],
                        en["y"] + en["vy"] * lt - me["y"]))
            gun = 1
            if 0.1 < t - self.last_land_t < 0.6 and me["cd_da"] <= 1e-6:
                mv = unit((-u[0] * 0.8 + perp[0] * 0.2, -u[1] * 0.8 + perp[1] * 0.2))
                return act(mv, aim, 0, 0, 0, 1)
            return act(mv, aim, 1, 0, 0, 0)
        # fence only against the enemy's committed burst (never on cd hunger)
        n_thres = 0
        for b in v["bullets"]:
            rel = (me["x"] - b[0]) * -b[2] + (me["y"] - b[1]) * -b[3]
            if rel > 0 and rel < (BULLET_SPEED * 0.8) ** 2:
                cpa2 = (b[0] + b[2] * 0.3 - me["x"]) ** 2 + \
                       (b[1] + b[3] * 0.3 - me["y"]) ** 2
                if cpa2 < 2.6:
                    n_thres += 1
        if n_thres >= 3 and me["cd_sh"] <= 1e-6:
            aim = unit((en["x"] - me["x"], en["y"] - me["y"]))
            return act(mv, aim, 0, 0, 1, 0)
        lt = min(d / BULLET_SPEED, 0.9)
        aim = unit((en["x"] + en["vx"] * lt - me["x"],
                    en["y"] + en["vy"] * lt - me["y"]))
        if abs(me["x"]) > v["zone"][0] - 1.0 or abs(me["y"]) > v["zone"][1] - 1.0:
            mv = unit((-me["x"] * 0.4, -me["y"] * 0.4))
        mb_a = missile_fence_block(me, v, 2.6)
        if mb_a is not None:
            aim = unit(mb_a)
            return act(mv, aim, 0, 0, 1, 0)
        return act(mv, aim, 0, 0, 0, 0)


ALL_BASELINES.update({"sentinel": SentinelBot, "striker": StrikerBot,
                      "stonewall": StonewallBot, "harasser": HarasserBot,
                      "edgerunner": EdgeRunnerBot, "feinter": FeinterBot,
                      "vice": ViceBot})


# =====================================================================
# Middle - the synthesis (population round 5)
# One frame built from the proven doctrines of the whole loop:
#   ledger + zone clock (Vulture), reload-window fire rhythm (harasser),
#   fan-arrival picket (turtle), dash economy (ghost), warhead doctrine
#   (fence-cracker + wall-pin).  Identity: the mid-range duelist - holds
#   4.2-6.2, fires when THEIR gun spends, shields when their fan arrives,
#   dashes out of its own burst, never takes a negative long-term trade.
# =====================================================================

class MiddleLiteBot:
    def _reset(self):
        self.en_cd_prev = 2.0
        self.en_csh_prev = 10.0
        self.en_sh = 0
        self.orbit = 1.0
        self.lcg = 987654321
        self.my_fire_t = -9.0
        self.my_fire_d = 99.0

    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            return STOP
        if v["frame"] == 0:
            self._reset()
        t = v["t"]
        dx, dy = en["x"] - me["x"], en["y"] - me["y"]
        d = max((dx * dx + dy * dy) ** 0.5, 1e-6)
        u = (dx / d, dy / d)
        perp = (-u[1], u[0])
        lead = me["hp"] - en["hp"]
        zone_phase = t > 10.0
        post40 = t > 40.0
        desperate = (lead < -300.0 and zone_phase) or post40 and lead < 0
        contain = lead > 250.0 and zone_phase and not post40
        zx, zy = v["zone"]

        # ---- perception bookkeeping (harasser/turtle lessons) ----
        en_fan_fresh = self.en_cd_prev < 1.9 and en["cd_mg"] > 1.9
        if en_fan_fresh:
            self.lcg = (self.lcg * 1103515245 + 12345) & 0x7fffffff
            if self.lcg % 100 < 45:
                self.orbit = -self.orbit
        if self.en_csh_prev < 1.8 and en["cd_sh"] > 1.8:
            self.en_sh += 1
        self.en_cd_prev = en["cd_mg"]
        self.en_csh_prev = en["cd_sh"]
        their_spend = en["cd_mg"] > 1.0       # their reload window = ours
        our_spend = me["cd_mg"] > 1.0

        # ---- lead aim (3 iterations) ----
        tgt = np.array([en["x"], en["y"]])
        for _ in range(3):
            L = ((tgt[0] - me["x"]) ** 2 + (tgt[1] - me["y"]) ** 2) ** 0.5
            tt = L / BULLET_SPEED
            tgt = np.array([en["x"] + en["vx"] * tt, en["y"] + en["vy"] * tt])
        aim = unit((tgt[0] - me["x"], tgt[1] - me["y"]))

        # their shield state (global guard: fans into an up shield are
        # 600 HP of ammo burned for zero - the 1500 HP fence eats them)
        _shl = v.get("shields")
        their_sh_up = bool(_shl is not None and len(_shl) > 0 and
                           any(s[6] == 1 for s in _shl if len(s) > 6))

        # ---- warhead defense (rush's javelin check, weaponized) ----
        inbound = None
        for m, own in zip(v["missiles"], v["missile_owner"]):
            if own != 1:
                continue
            sp = max((m[2] ** 2 + m[3] ** 2) ** 0.5, 1e-6)
            mux, muy = m[2] / sp, m[3] / sp
            rel = (me["x"] - m[0]) * mux + (me["y"] - m[1]) * muy
            if rel <= 0:
                continue
            lat = abs((me["x"] - m[0]) * muy - (me["y"] - m[1]) * mux)
            cpa_d = lat
            cpa_t = rel / sp
            if cpa_d < 2.6 and 0.0 < cpa_t < 0.9 and \
                    (inbound is None or cpa_t < inbound[1]):
                inbound = ((m[0], m[1], mux, muy), cpa_t, cpa_d)
        our_ms = any(o == 0 for o in v["missile_owner"])

        dash = 0
        mg = 0
        ms = 0
        sh = 0
        m = u  # default: close

        if inbound is not None and not desperate:
            (mx0, my0, mux, muy), cpa_t, cpa_d = inbound
            # fan it down if the bore is close and the gun is up
            to_m = unit((mx0 - me["x"], my0 - me["y"]))
            bore = to_m[0] * aim[0] + to_m[1] * aim[1]
            dm = ((mx0 - me["x"]) ** 2 + (my0 - me["y"]) ** 2) ** 0.5
            if me["cd_mg"] <= 1e-6 and dm < 9.0 and bore > 0.93:
                mg = 1
                aim = to_m
            elif me["cd_da"] <= 1e-6 and ((cpa_d < 1.8 and cpa_t < 0.6)
                                          or (cpa_d < 3.2 and cpa_t < 0.35)):
                # side-step ACROSS the rail (9 i-frames at impact)
                sgn = 1.0 if (me["x"] * muy - me["y"] * mux) > 0 else -1.0
                m = (-mux * sgn, -muy * sgn)
                dash = 1
            elif me["cd_sh"] <= 1e-6 and cpa_d < 2.2 and d > 2.0:
                # dash spent: the picket tanks one full warhead (doctrine)
                sh = 1
                aim = unit((mx0 - me["x"], my0 - me["y"]))
        if desperate:
            m = u
        elif contain:
            # hold the outer band; the zone clock is our weapon.
            # If THEY are the one bleeding (outside the zone), the free
            # win is distance: hold max range, spend nothing
            # (missilespam 771445219: we hovered at 6 u eating warheads
            # for 10 s with a 274 lead while the zone did our job)
            if abs(en["x"]) > zx or abs(en["y"]) > zy:
                rad = 0.0 if d > 8.5 else 1.0
            else:
                rad = 0.0 if d > 6.4 else (1.0 if d < 5.2 else 0.35)
            m = (u[0] * rad + perp[0] * 0.8 * self.orbit,
                 u[1] * rad + perp[1] * 0.8 * self.orbit)
        elif post40 and lead > 0:
            # bleed race won by distance: keep them at max fan range
            m = u if d > 7.0 else (perp[0] * self.orbit, perp[1] * self.orbit)
        else:
            rad = 0.0
            if d > 6.2:
                rad = 1.0
            elif d < 4.2:
                rad = -1.0
            if their_spend and me["cd_mg"] <= 0.4 and d > 4.6:
                rad = max(rad, 0.7)          # window push
            if our_spend and en["cd_mg"] < 1.0 and d < 9.5:
                # tariff: exit (kite 771445219: the 6.5 brake walked us
                # into every volley - approach only inside our window)
                rad = min(rad, -0.5) if rad >= 0 else rad - 0.5
            m = (u[0] * rad + perp[0] * 0.75 * self.orbit,
                 u[1] * rad + perp[1] * 0.75 * self.orbit)

        # ---- zone guard (ghost round-4 fix, generalized) ----
        if zone_phase and (abs(me["x"]) > zx - 2 or abs(me["y"]) > zy - 2):
            ox, oy = abs(me["x"]) > zx - 2, abs(me["y"]) > zy - 2
            ix = -1.0 if me["x"] > 0 else 1.0
            iy = -1.0 if me["y"] > 0 else 1.0
            if ox and oy:
                m = (ix, iy)
            elif oy:
                m = (perp[0] * 0.6 * self.orbit, iy)
            else:
                m = (ix, perp[1] * 0.6 * self.orbit)
            m = unit(m)
            if me["cd_da"] <= 1e-6 and (abs(me["x"]) > zx + 1.0
                                        or abs(me["y"]) > zy + 1.0):
                dash = 1

        # ---- fan-arrival picket (turtle): shield when their fan lands ----
        # yield to a killing window: our own shield blocks our own bullets,
        # so picketing the instant our killing fan is ready blanks the win.
        # Fire first; the shield re-arms in 2.0 s for the reply.
        # ALSO defer while a warhead is inbound (missilespam bait-punish):
        # a fan landing during inbound steel is the bait - the shield is
        # warhead insurance (1500 HP tanks a full 600+400) and must be
        # there when the warhead arrives, not spent 1.8 s early on a fan.
        if (me["cd_sh"] <= 1e-6 and en["cd_mg"] < 0.35 and 2.0 < d < 6.5
                and not desperate and inbound is None
                and not (me["cd_mg"] <= 0.3 and en["hp"] <= 630.0
                         and not their_sh_up)):
            sh = 1

        # ---- fire discipline (harasser window rhythm) ----
        if me["cd_mg"] <= 1e-6 and d < 10.5 and inbound is None:
            espeed = (en["vx"] ** 2 + en["vy"] ** 2) ** 0.5
            clear = not segment_blocked(me["x"] + aim[0] * 0.7,
                                        me["y"] + aim[1] * 0.7,
                                        tgt[0], tgt[1], v["walls"],
                                        v["shields"], 0.12)
            mutual = me["cd_mg"] <= 1e-6 and en["cd_mg"] <= 1e-6 and d < 2.6
            # burst-race arithmetic (dancer forensics): a landed fan KILLS
            # at 600 HP - no posture or fire rhythm may veto a winning shot
            # NOTE (license A/B, 3 variants): blanket kill-shot / knife
            # fire overrides cost ~6 wins pool-wide (striker, rush, vice)
            # and only paid against the dancer - kept OFF as a matter of
            # doctrine: window discipline IS the merger trait here.
            ok = (clear and not their_sh_up and
                  (their_spend or d > 7.0 or desperate or mutual
                   or (d < 2.3 and en["cd_mg"] > 0.35)))
            if ok:
                mg = 1
                self.my_fire_t = t
                self.my_fire_d = d

        # ---- missile ladder (Vulture doctrine) ----
        # strict gate (Vulture _ms_gate): ANY enemy steel airborne owns
        # the lane - a trade war with a spammer is a negative trade
        lane_occupied = (inbound is not None or our_ms or
                         any(o == 1 for o in v["missile_owner"]))
        if me["cd_ms"] <= 1e-6 and not lane_occupied and not desperate:
            slow = (en["vx"] ** 2 + en["vy"] ** 2) ** 0.5 < 1.0
            near_border = abs(en["x"]) > 11.5 or abs(en["y"]) > 6.6
            fire_ms = None
            if self.en_sh >= 2 and 3.0 <= d <= 6.8:
                fire_ms = "fence"      # warhead through the picket
            elif near_border and slow and d > 2.2:
                fire_ms = "pin"        # wall-pin: detonate at projection
            elif slow and zone_phase and d >= 1.9:
                fire_ms = "camped"
            elif their_spend and 3.5 <= d <= 7.5 and not their_sh_up:
                fire_ms = "window"     # they cannot answer a fan mid-flight
            elif lead > 150.0 and zone_phase and 3.0 <= d <= 7.0:
                fire_ms = "ledger"     # fence-cracker's ahead-cousin
            elif en["hp"] < 640.0 and d < 9.0:
                fire_ms = "kill"
            if fire_ms:
                ms = 1
                if fire_ms == "pin":
                    px = max(-13.5, min(13.5, en["x"]))
                    py = max(-7.1, min(7.1, en["y"]))
                    aim = unit((px - me["x"], py - me["y"]))

        # ---- dash economy (ghost: legs after the burst, in for the kill) --
        if (dash == 0 and me["cd_da"] <= 1e-6 and
                0.0 < t - self.my_fire_t < 0.55 and self.my_fire_d < 5.2 and
                not desperate and not contain):
            # post-fan disengage, jittered (landing-punisher lesson)
            jr = (0.22 + 0.11 * (self.lcg % 3)) * \
                (1.0 if self.lcg % 100 < 50 else -1.0)
            px, py = -perp[0] * self.orbit, -perp[1] * self.orbit
            ca, sa = math.cos(jr), math.sin(jr)
            px, py = px * ca - py * sa, px * sa + py * ca
            m = unit((px, py))
            lx, ly = me["x"] + px * 3.75, me["y"] + py * 3.75
            if abs(lx) < 12.4 and abs(ly) < 6.9:
                dash = 1
        if (dash == 0 and me["cd_da"] <= 1e-6 and me["cd_mg"] <= 0.4 and
                3.2 < d < 5.2 and en["cd_mg"] > 0.5 and
                en["hp"] < 400 and not inbound):
            # ghost kill-dash, corrected (striker 771445219: the old gate
            # fired on their_spend = cd>1.0 = RIGHT AFTER their fan - we
            # dashed into the next one, mg=0 stole our trigger, -420).
            # Land and unload only when their reply is not imminent.
            m = u
            lx, ly = me["x"] + u[0] * 3.75, me["y"] + u[1] * 3.75
            if abs(lx) < 12.4 and abs(ly) < 6.9:
                dash = 1

        if dash == 1:
            mg = 0      # disjoint edge: the dash steals the trigger
        mx, my = unit(m)
        # wall-slide (dancer 771445219: Middle parked 1 s against the
        # (-1.6,3.7) lintel with a perfect approach command - the engine
        # blocked it and it ate a fan standing still): if the lane ahead
        # is walled, rotate onto whichever tangent is clear
        if segment_blocked(me["x"], me["y"],
                           me["x"] + mx * 1.4, me["y"] + my * 1.4,
                           v["walls"], v["shields"], 0.30):
            for rot in (1.05, -1.05, 1.8, -1.8):
                ca, sa = math.cos(rot), math.sin(rot)
                rx, ry = mx * ca - my * sa, mx * sa + my * ca
                if not segment_blocked(me["x"], me["y"],
                                       me["x"] + rx * 1.4, me["y"] + ry * 1.4,
                                       v["walls"], v["shields"], 0.30):
                    mx, my = rx, ry
                    break
        if abs(me["x"]) > 11.6 and mx * (1.0 if me["x"] > 0 else -1.0) > 0:
            mx = 0.0    # (feinter 771445219: died frozen ON y=7.31 twice)
        if abs(me["y"]) > 6.7 and my * (1.0 if me["y"] > 0 else -1.0) > 0:
            my = 0.0
        return act(unit((mx, my)), aim, mg, ms, sh, dash)



# =====================================================================
# Middle: the synthesis flagship (round 5 rebuild)
# =====================================================================
# The merge directive, done honestly. Audit result: Vulture's machinery
# already supersets every pool trait in trace-hardened form (fan corridors
# refuse up-shield fans, tube-empty hold defers the fence for warheads,
# self-mute awareness, knife/bleed-race gates). A Python re-distillation
# scored 92/126 - a strict subset. So Middle v2 = Vulture's full stack
# (C scorer, overlays, ladders, forecast) + the structural edge Vulture
# leaves unused: the FM forward-model planner always ON, dash pricing
# included. General capability, not opponent tuning. The Python
# distillation survives as "middlelite" for population diversity.
class MiddleBot(Vulture):
    def __init__(self):
        super().__init__(fm=True, fm_dash_base=True)

ALL_BASELINES.update({"middle": MiddleBot, "middlelite": MiddleLiteBot})


# External opponent reference: mva_2 v14, stored verbatim in opponents/
# (never edited, never tuned). Registered for benchmarking only.
try:
    from mva2_bot import Mva2Bot  # noqa: E402
    ALL_BASELINES.update({"mva2": Mva2Bot})
except Exception as _mva2_err:  # pragma: no cover
    import sys as _sys
    print(f"[bots] mva2 adapter unavailable: {_mva2_err}", file=_sys.stderr)

# Best: mva2 v14 core + grafted vulture/middle algorithms (shoot-down stream
# + FM forward-model planner). Synthesis bot, not a tuning exercise.
try:
    from best_bot import BestBot  # noqa: E402
    ALL_BASELINES.update({"best": BestBot})
except Exception as _best_err:  # pragma: no cover
    import sys as _sys2
    print(f"[bots] best adapter unavailable: {_best_err}", file=_sys2.stderr)
