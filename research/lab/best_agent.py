"""mva_2 v14 (21 nov. 2026) : v13 + recherche locale. Un seul fichier, Python pur.

Recherche locale (roulage sur micro-simulateur fidele au moteur, verifie a 1e-14 sur 16 frames) :
  active seulement quaand ca chauffe (missile adverse en vol, rafale en cours ou imminente, contact) ~30 %
  des decisions ; budget garanti : garde-fou horloge a 2,8 ms, p99 mesure 3,6 ms < 5 ms.
  A chaque decision chaude : le cap propose par v13 est re-evalue par roulage de 12 frames (3 blocs de
  4, decision reelle toutes les 4 frames) contre un modele d'adversaire pas cher ; le meilleur des 5 caps
  voisins (angles +-22,5 et +-45 degres) + variantes bouclier/dash seul remplace la proposition v13
  seulement s'il bat l'ancrage d'au moins 4 PV.
Reglages figes (v13) : {"esq_fuite": 1, "esq_raf_dist": 6.5, "esquive_rafale": 0, "esq_immediat": 1, "marge_zone": 1.8,
  "dash_bouclier": 1, "predateur": 1, "punir": 0, "pr_charge": 2.6, "tir_fin_dash": 1, "sortie_dash": 1, "tir_contact": 1,
  "charge_cd": 1, "tout_pour_tout": 1, "missile_saut": 1, "deblocage": 1, "fuite_couvert": 1, "missile_eclat": 1,
  "bouclier_avance": 1, "garde_missile": 1}
Regle du jeu utile : une capacite declenchee part dans la direction de la decision PRECEDENTE.

NOTE: BEST core = the v14 reference policy with the warhead shoot-down
graft ON (BEST graft 1, kill switch VULTURE_BEST_SD), plus three targeted
grafts shipped OFF after honest ablation (60 games/arm, fresh process,
clean harness; baseline v14+shootdown = 34/60 vs mva2, 56/60 vs middle):

  graft 2 dash-landing interception (VULTURE_BEST_DLI): aim the live burst
    at the enemy dash LANDING point (dash = 3.75 u along the previous
    decision, 25 u/s, 9 i-frames) instead of velocity-lead.  Measured
    33/60 vs mva2, 58/60 vs middle - neutral-to-marginal, inside
    cross-process noise (+-5).  Promising vs dash-heavy archetypes.
  graft 3 unarmed-dud hug (VULTURE_BEST_DUD): an unarmed round that touches
    the hull fizzles for zero damage, so a point-blank launch should be
    hugged, not outrun.  Measured 24/60 (gate 1.72) and 26/60 (tightened
    1.3) vs mva2 - the hold eats raw 600s when the round arms a frame
    early.  Dead on this gate family.
  graft 4 dodge-window warhead hold (VULTURE_BEST_MHOLD, lab adapter):
    hold our warhead until their dash cannot meet the impact.  Measured
    23/60 vs mva2.  Forensics (round 8, per-event telemetry): REAL ISSUE,
    module logic broken for the dominant case - with the enemy dash READY
    (ecd_da=0) the hold condition is always true, so it burns the 14-frame
    cap (~93 hold-frames/game traced) and then fires into a ready dash
    anyway.  Pure tempo loss.

  Round-8 forensics on grafts 2 and 3 (trace replay, 9 games/arm):
    - graft 3 mechanism VERIFIED: 10 activations, 8 fizzles, zero warhead
      damage taken; the arm's -8..-10 wins are behavioral divergence, not
      event failure.  v2 hardening (VULTURE_BEST_DUDV2: anchor movement
      TOWARD the round - the band logic still retreats during the hold,
      curving the homing round past its arming point - and full dash
      suppression) recovers 24-26 -> 32/60, i.e. back to baseline, no gain.
    - graft 2 mechanism directionally POSITIVE but starved: landing-aim
      windows deal 55.6 dmg/frame vs 48.3 idle (+15%), yet coverage is ~4
      windows per 9 games (rafale overlaps only 23% of enemy dashes).
      Single-shot extension (VULTURE_BEST_DLI2) flat (32/60).
    - Structural lesson: on a deterministic engine any behavior change
      re-rolls every close game, so rare-event grafts (about 1 activation
      per game) carry a variance tax their expected value rarely clears.
      The shoot-down graft ships because it fires many times per game.

The FM forward-model overlay lives in agent.py (also default OFF). The
docstring above is the reference author's.

ROUND 9 - deterministic test mode and causal re-verdicts:

  Instrument (VULTURE_TEST_DET=1): the 2.8 ms clock guard in _recherche is
  the ONLY source of cross-process nondeterminism (CPU contention from
  orphaned Headless servers throttled wall-clock decisions differently
  every run, sigma ~3-5 wins/60).  With the guard disabled for BOTH bots
  (lab mva2_bot monkey-patches the verbatim opponent module), the same
  config reproduces EXACTLY: BASE twice = 28/60, identical dealt/taken
  totals and identical per-seed outcomes.  Every A/B at n=60 is now a
  causal answer (~3 min/arm).

  Causal verdicts (60 games/arm, VULTURE_TEST_DET=1, vs mva2):
    SD0 (all grafts off)  32/60
    BASE (shoot-down on)   28/60  -> the shoot-down graft is a REAL -4;
        it re-rolls 30/60 individual games (behavior perturbation, small
        negative drift).  Prior "57%" was noise.  Ships OFF (graft 1
        default flipped to 0; VULTURE_BEST_SD=1 re-enables for research).
    WHARD (death-save)    28/60, dealt/taken IDENTICAL to BASE -> zero
        activations confirmed causally.  Root cause: the gate requires
        best_mi > 0 (sim_missile predicting a direct hit), but the traced
        killing warheads arrive via WALL AOE detonation, which sim_missile
        never predicts - the gate is unreachable on the dominant death
        pattern.  Inert as designed; the honest fix is pricing wall-AOE
        in the cap scan, not widening the gate.
    DUDV2 (dud hug v2)    11/60  -> catastrophic; the round-8 "recovers to
        baseline 32/60" was pure cross-process noise.
    vs middle (BASE)      54/60 (90%)

  Death ledger (24 traced games, per-decision S/HIT/MATCH telemetry):
    zone-class deaths 7/12 losses (4 of them alive-loss at HP<=55 inside a
    collapsed zone), warhead 3, burst 2; 3 of 5 warhead hits taken with
    dash READY (cd_da=0) - v14's dodge ladder rejects every cap under its
    f >= 3.0 clearance filter.

ROUND 10 - fresh-view posture experiments (all causal, det, vs mva2,
baseline clean 32/60, all shipped OFF):

  graft 6 PUNISH (VULTURE_BEST_PUNISH): fire the warhead the instant the
    enemy dash is burned past impact time (ecd_da > d/9*60 + 6) - a
    geometrically unoutplayable window.  24/60 (-8): the warhead is worth
    more as a threat held over the enemy's positioning than spent on
    cooldown parity; v14's own licensing already prices this correctly.
  graft 7 MATADOR (VULTURE_BEST_MATADOR): present a still target at
    6.2-7.4 u while their warhead is loaded and gun is down, to pull the
    launch on their tempo and punish the 1.5 s reload.  10/60 (-22):
    a still target at burst range is a free fan; v14 never takes the
    bait - its fire licensing IS the anti-matador.
  MUR (VULTURE_BEST_MUR, lab adapter param): v14's built-in wall-bank
    warhead pathing (detour blind-side shots), shipped disabled by the
    reference author.  29/60 (-3): bank shots concede the tempo the
    straight round already threatens with.
  PUNISH+MATADOR 6/60 - the two postures compound destructively.

  Round-10 lesson: every flashy commitment loses to the reference bot's
  discipline.  The exploitable surface is not posture or tempo - it is
  sim fidelity (wall-AOE pricing) and the zone race.
"""

import json
import math
import os
import random
from pathlib import Path
from time import perf_counter

from bridge.datatypes import AIAction, FixedVector2

_DET = os.environ.get("VULTURE_TEST_DET", "0") == "1"

PARAMS_DEFAUT = dict(murs=True, dash_recul=True, esquives=True, eventail=False, guidage=True,
                     sans_bouclier_recharge=True, fin_de_partie=True,
                     couvert=False, missile_mur=False, fenetre=True, deux_missiles=True,
                     fuite_avance=True, esquive_rafale=False, tir_utile=False,
                     premier_sang=True, bouclier_fuite=True,
                     dash_ultime=True, missile_propre=True, large_missile=True,
                     zigzag=True, spray_anticipe=True, contre_rafale=True,
                     bouclier_missile=True, bouclier_apres_missile=False,
                     punir=False, bouclier_toujours=False, missile_sans_bouclier=True, recul_recharge=True,
                     bouclier_contre=False, bouclier_terrain=False, bouclier_recharge=True, esq_fuite=True,
                     predateur=True, esq_immediat=True, dash_bouclier=True,
                     tir_fin_dash=True, sortie_dash=True, bouclier_rythme=False, ascendant=False,
                     tir_contact=True, charge_cd=True, zone_recharge=False, tout_pour_tout=True, sans_peur=False,
                     missile_saut=True, deblocage=True, fuite_couvert=True, mur_missile=False, missile_eclat=True, missile_timing=False,
                     charge_prudente=False, sortie_couvert=False, bouclier_avance=True,
                     garde_missile=True)
REGLAGES = dict(bande_bas=4.5, bande_haut=7.0, strafe=0.8, inversion=25, centre=0.6, mg_max=3.6, dist_spray=4.0,
                sigma_spray=0.6, missile_min=2.9, missile_max=20.0, recul_dist=3.6,
                w_couvert=0.6, fen_bas=2.6, fen_haut=4.6, fen_cd=45.0, mur_max=16.0, mur_dist=6.0, portee_courte=4.2, attente_max=9.0,
                fuite_seuil=150.0, fuite_bas=7.5, fuite_haut=11.0,
                w_large=0.7, large_dist=1.7, zig_dist=4.0, zig_n=2.0, sigma_anticipe=0.1,
                contre_dist=6.5, contre_attente=9999.0,
                pun_cd=30.0, pun_bas=2.4, pun_haut=3.2, pun_dash=9.0, esq_raf_dist=6.5, bt_min=2.6, bt_max=7.0, bt_cdmi=0.0, k_lead=0.4, rr_bas=5.5, rr_haut=8.0, rr_cd=25.0,
                bc_cdmi=45.0, bc_min=3.0, bc_max=6.5, bg_max=5.0, bg_marge=1.2, bg_pin=1.0, br_dist=4.0,
                pr_bas=1.5, pr_haut=2.3, pr_tir=2.6, pr_tir_cd=3.4, pr_charge=2.6, marge_zone=1.8, ei_dist=4.0,
                tfd_max=31.0, bry_dist=5.0, asc_ecart=25.0, asc_dist=3.0, fuite_marge=120.0,
                tc_dist=1.9, tc_bas=1.1, tc_haut=1.7, tc_attente=20.0, cc_min=3.2, cc_max=5.2, cc_cd=16.0,
                zr_t=30.0, zr_dist=3.2, zr_bas=3.0, zr_haut=4.5,
                ms_min=2.4, db_n=10.0, db_vue=25.0, db_t=33.0, mm_dist=6.0, mm_cd=24.0,
                me_rayon=0.9, me_vol=4.5, mt_attente=14.0, db_t_vue=33.0)

R_SHIP = 0.419
LIM_X, LIM_Y = 13.28, 7.28
ARENA_X = 13.7
V_SHIP, V_BALLE = 7.0, 17.0
PAD_MUR = 0.52
TOUCHE_BALLE = 0.62
TOUCHE_MISSILE2 = 0.82 ** 2
PI, DEUX_PI = math.pi, 2.0 * math.pi
CAPS = [(math.cos(DEUX_PI * k / 16), math.sin(DEUX_PI * k / 16)) for k in range(16)]
EVENTAIL = (0.0, 1.0, -1.0, 0.5, -0.5, 1.0, -1.0, 0.0)
hypot, atan2, cos, sin = math.hypot, math.atan2, math.cos, math.sin


def rects_de(items):
    out = []
    for w in items:
        rot = float(w.Rotation)
        out.append((float(w.Position.X), float(w.Position.Y), 0.5 * float(w.Size.X), 0.5 * float(w.Size.Y),
                    cos(rot), sin(rot)))
    return out


def libre(px, py, dx, dy, L, rects, pad):
    best = L
    for (cx, cy, hx, hy, c, s) in rects:
        rx = px - cx
        ry = py - cy
        ax = rx * c + ry * s
        ay = ry * c - rx * s
        gx = abs(ax) - hx
        gy = abs(ay) - hy
        g = gx if gx > gy else gy
        if g > best + pad:
            continue
        pd = pad if g > pad + 0.03 else (g - 0.03 if g > 0.03 else 0.0)
        hxp = hx + pd
        hyp = hy + pd
        lx = dx * c + dy * s
        ly = dy * c - dx * s
        t0 = 0.0
        t1 = best
        if -1e-9 < lx < 1e-9:
            if abs(ax) > hxp:
                continue
        else:
            ta = (-hxp - ax) / lx
            tb = (hxp - ax) / lx
            if ta > tb:
                ta, tb = tb, ta
            if ta > t0:
                t0 = ta
            if tb < t1:
                t1 = tb
            if t0 > t1:
                continue
        if -1e-9 < ly < 1e-9:
            if abs(ay) > hyp:
                continue
        else:
            ta = (-hyp - ay) / ly
            tb = (hyp - ay) / ly
            if ta > t0:
                t0 = ta
            if tb < t1:
                t1 = tb
            if t0 > t1:
                continue
        best = t0
    return best


def libre_bord(px, py, dx, dy, L, bx=LIM_X, by=LIM_Y):
    t = L
    if dx > 1e-9:
        t = min(t, (bx - px) / dx)
    elif dx < -1e-9:
        t = min(t, (-bx - px) / dx)
    if dy > 1e-9:
        t = min(t, (by - py) / dy)
    elif dy < -1e-9:
        t = min(t, (-by - py) / dy)
    return t if t > 0.0 else 0.0


def ecart(x, y, rects):
    best = 9.0
    for (cx, cy, hx, hy, c, s) in rects:
        rx, ry = x - cx, y - cy
        gx = abs(rx * c + ry * s) - hx
        gy = abs(ry * c - rx * s) - hy
        g = gx if gx > gy else gy
        if g < best:
            best = g
    return best


def en_vue(ax, ay, bx, by, rects, pad):
    dx, dy = bx - ax, by - ay
    d = hypot(dx, dy)
    if d < 1e-6:
        return True
    return libre(ax, ay, dx / d, dy / d, d, rects, pad) >= d - 1e-6


def balles_touchees(px, py, hx, hy, f, balles, t_debut=0.0):
    n = 0
    premier = 9.0
    vx, vy = hx * V_SHIP, hy * V_SHIP
    t_stop = f / V_SHIP
    for (bx, by, bvx, bvy, T) in balles:
        t1 = T if T < t_stop else t_stop
        touche = False
        th = 9.0
        if t1 > t_debut:
            r0x = px - bx + (vx - bvx) * t_debut
            r0y = py - by + (vy - bvy) * t_debut
            wx, wy = vx - bvx, vy - bvy
            ww = wx * wx + wy * wy
            ts = -(r0x * wx + r0y * wy) / ww if ww > 1e-9 else 0.0
            dt = t1 - t_debut
            ts = 0.0 if ts < 0.0 else (dt if ts > dt else ts)
            if hypot(r0x + wx * ts, r0y + wy * ts) < TOUCHE_BALLE:
                touche = True
                th = t_debut + ts
        if not touche and T > t_stop:
            ta = t_stop if t_stop > t_debut else t_debut
            sx, sy = px + hx * f, py + hy * f
            r0x = sx - bx - bvx * ta
            r0y = sy - by - bvy * ta
            ts = (r0x * bvx + r0y * bvy) / (bvx * bvx + bvy * bvy)
            dt = T - ta
            ts = 0.0 if ts < 0.0 else (dt if ts > dt else ts)
            if hypot(r0x - bvx * ts, r0y - bvy * ts) < TOUCHE_BALLE:
                touche = True
                th = ta + ts
        if touche:
            n += 1
            if th < premier:
                premier = th
    return n, premier


def sim_missile(px, py, hx, hy, f, mx, my, cap, n=12):
    d2 = 99.0
    for i in range(1, n + 1):
        trav = i * 0.23333
        if trav > f:
            trav = f
        sx = px + hx * trav
        sy = py + hy * trav
        delta = (atan2(sy - my, sx - mx) - cap + PI) % DEUX_PI - PI
        cap += 0.08 if delta > 0.08 else (-0.08 if delta < -0.08 else delta)
        mx += cos(cap) * 0.3
        my += sin(cap) * 0.3
        d2 = (sx - mx) ** 2 + (sy - my) ** 2
        if d2 < TOUCHE_MISSILE2:
            return 2 * i, 0.0
    return 0, math.sqrt(d2)


def coins_de(r, pad):
    cx, cy, hx, hy, c, s = r
    out = []
    for sx in (-1.0, 1.0):
        for sy in (-1.0, 1.0):
            lx, ly = sx * (hx + pad), sy * (hy + pad)
            out.append((cx + lx * c - ly * s, cy + lx * s + ly * c))
    return out


def detour(ax, ay, bx, by, murs, pad=0.45, pad_coin=0.95):
    best = None
    for r in murs:
        if abs(r[0] - ax) > 14.0:
            continue
        for (qx, qy) in coins_de(r, pad_coin):
            if abs(qx) > 13.2 or abs(qy) > 7.2:
                continue
            L = hypot(qx - ax, qy - ay) + hypot(bx - qx, by - qy)
            if best is not None and L >= best[2]:
                continue
            if en_vue(ax, ay, qx, qy, murs, pad) and en_vue(qx, qy, bx, by, murs, pad):
                best = (qx, qy, L)
    return best


class ParticipantAgent:
    def __init__(self, params=None):
        self.p = dict(PARAMS_DEFAUT)
        self.g = dict(REGLAGES)
        try:
            fichier = Path(__file__).parent / "params.json"
            if fichier.exists():
                self._maj(json.loads(fichier.read_text()))
        except Exception:
            pass
        if params:
            self._maj(params)
        self.rng = random.Random(2026)
        self._trace_f = None
        _tp = os.environ.get("VULTURE_BEST_TRACE")
        if _tp:
            self._trace_f = open(f"{_tp}.{os.getpid()}.jsonl", "a")
        self._dud_mark = None
        self._reset()

    def _trace(self, kind, frame, **kw):
        if self._trace_f is not None:
            self._trace_f.write(json.dumps(dict(k=kind, f=frame, **kw)) + "\n")
            self._trace_f.flush()

    def _maj(self, d):
        for k, v in d.items():
            if k in self.p:
                self.p[k] = bool(v)
            elif k in self.g:
                self.g[k] = float(v)

    def _reset(self):
        self.n = 0
        self.cote = 1.0
        self.k_prec = -1
        self.mv_prec = (0.0, 0.0)
        self.frame_prec = -1
        self._en_spd_prev = 0.0
        self._hp_prev = None
        if self._trace_f is not None:
            self._trace("MATCH", 0)
        self.sig_murs = None
        self.murs = []
        self.hist = []
        self.portee = None
        self.suivi = None
        self.long_n = 0
        self.long_dmg = 0.0
        self.attente = 0
        self.patience = 0
        self.bloque = 0
        self.sans_vue = 0
        self.att_mi = 0
        self.tir_recent = 0
        self.tir_dir = (0.0, 0.0)

    def get_action(self, state):
        obs = None
        try:
            obs = _obs_depuis_state(state)
        except Exception:
            obs = None
        try:
            a = self._agir(state)
        except Exception:
            a = self._secours(state)
        a = tuple(a)
        try:
            if obs is not None and _chaud(obs) and _recherche is not None:
                global _micro_walls
                _micro_walls = [(w["x"], w["y"], w["hw"], w["hh"], w["c"], w["s"]) for w in obs["walls"]]
                mw = _micro_depuis(obs, 0)
                r = _recherche(mw, 0, a)
                if r is not None:
                    a = r
        except Exception:
            pass
        return AIAction(MovingDirection=FixedVector2(a[0], a[1]), AimingDirection=FixedVector2(a[2], a[3]),
                        MachineGun=a[4], Missile=a[5], Shield=a[6], Dash=a[7])

    def _secours(self, state):
        try:
            me, en = state.SelfShip, state.EnemyShip
            px, py = float(me.Position.X), float(me.Position.Y)
            dx, dy = float(en.Position.X) - px, float(en.Position.Y) - py
            d = hypot(dx, dy) or 1.0
            r = hypot(px, py) or 1.0
            return (-px / r, -py / r, dx / d, dy / d, me.MachineGunCooldownFramesLeft == 0, False, False, False)
        except Exception:
            return (0.0, 0.0, 1.0, 0.0, False, False, False, False)

    def _eclat(self, px, py, ux, uy, ex, ey, evx, evy, obst):
        G = self.g
        meilleur, d_min = None, G["me_rayon"]
        for ang in (0.0, 0.1, -0.1, 0.2, -0.2, 0.32, -0.32, 0.45, -0.45):
            ca, sa = cos(ang), sin(ang)
            hx, hy = ux * ca - uy * sa, uy * ca + ux * sa
            qx, qy = px + 1.5 * hx, py + 1.5 * hy
            if abs(qx) > ARENA_X - 0.4 or abs(qy) > 7.3 or ecart(qx, qy, obst) < 0.45:
                continue
            r = min(libre(qx, qy, hx, hy, G["me_vol"], obst, 0.3), libre_bord(qx, qy, hx, hy, G["me_vol"], ARENA_X - 0.3, 7.4))
            if r < 1.1 or r >= G["me_vol"] - 1e-6:
                continue
            ix, iy = qx + hx * r, qy + hy * r
            tv = r / 9.0
            de = hypot(ex + evx * tv * 0.5 - ix, ey + evy * tv * 0.5 - iy)
            if de < d_min and hypot(ex - ix, ey - iy) < 1.0:
                meilleur, d_min = (hx, hy), de
        return meilleur

    def _saut(self, px, py, ux, uy, ex, ey, obst):
        for ang in (0.0, 0.3, -0.3, 0.6, -0.6, 0.9, -0.9):
            ca, sa = cos(ang), sin(ang)
            hx, hy = ux * ca - uy * sa, uy * ca + ux * sa
            qx, qy = px + 1.5 * hx, py + 1.5 * hy
            if abs(qx) > LIM_X - 0.4 or abs(qy) > LIM_Y - 0.4 or ecart(qx, qy, obst) < 0.45:
                continue
            if en_vue(qx, qy, ex, ey, obst, 0.35):
                return hx, hy
        return None

    def _agir(self, state):
        me, en = state.SelfShip, state.EnemyShip
        if me is None or en is None:
            return (0.0, 0.0, 0.0, 0.0, False, False, False, False)
        P, G = self.p, self.g
        px, py = float(me.Position.X), float(me.Position.Y)
        ex, ey = float(en.Position.X), float(en.Position.Y)
        evx, evy = float(en.Velocity.X), float(en.Velocity.Y)
        hp, ehp = float(me.Health), float(en.Health)
        cd_mg, cd_mi = me.MachineGunCooldownFramesLeft, me.MissileCooldownFramesLeft
        cd_sh, cd_da = me.ShieldCooldownFramesLeft, me.DashCooldownFramesLeft
        team = me.Team
        ecd_mg, ecd_da = en.MachineGunCooldownFramesLeft, en.DashCooldownFramesLeft
        aim_px, aim_py = float(me.AimingDirection.X), float(me.AimingDirection.Y)
        zx, zy = float(state.ZoneHalfSize.X), float(state.ZoneHalfSize.Y)
        frame = int(getattr(state, "Frame", 0) or 0)

        debut = hp >= float(me.MaxHealth) and ehp >= float(en.MaxHealth) and abs(abs(px) - 10.0) < 0.2 and abs(py) < 0.2
        if (0 < frame < self.frame_prec) or (debut and self.n > 30):
            self._reset()
        self.frame_prec = frame
        ws = state.WallStates
        sig = (len(ws), float(ws[0].Position.X) if ws else 0.0)
        if sig != self.sig_murs:
            self.sig_murs = sig
            self.murs = rects_de(ws)
        murs = self.murs
        obst = murs + rects_de(state.ShieldStates) if state.ShieldStates else murs
        proches = [r for r in obst if abs(r[0] - px) < 5.2 + r[2] + r[3] and abs(r[1] - py) < 5.2 + r[2] + r[3]]
        murs_proches = [r for r in murs if abs(r[0] - px) < 5.2 + r[2] + r[3] and abs(r[1] - py) < 5.2 + r[2] + r[3]]
        self.n += 1

        dx, dy = ex - px, ey - py
        d = hypot(dx, dy)
        if d < 1e-6:
            d, dx = 1e-6, 1e-6
        ux, uy = dx / d, dy / d
        vue = libre(px, py, ux, uy, d, obst, 0.12) >= d - 1e-6
        prog = 1.0 - zx / ARENA_X
        prog = 0.0 if prog < 0.0 else (1.0 if prog > 1.0 else prog)
        t = frame / 60.0 if frame > 0 else (10.0 + 30.0 * prog if prog > 0.0 else self.n * 4 / 60.0)
        ferme = zx < 0.8
        marge_zone = min(zx - abs(px), zy - abs(py))

        balles = []
        for b in state.BulletStates:
            if b.Owner == team:
                continue
            bx, by = float(b.Position.X), float(b.Position.Y)
            rx, ry = px - bx, py - by
            if rx * rx + ry * ry > 196.0:
                continue
            bvx, bvy = float(b.Velocity.X), float(b.Velocity.Y)
            v2 = bvx * bvx + bvy * bvy
            if v2 < 1.0:
                continue
            tca = (rx * bvx + ry * bvy) / v2
            if tca < -0.03 or tca > 0.8:
                continue
            if abs(rx * bvy - ry * bvx) / math.sqrt(v2) > 0.7 + V_SHIP * tca:
                continue
            balles.append((bx, by, bvx, bvy, tca + 0.12))
        if len(balles) > 12:
            balles.sort(key=lambda b: b[4])
            balles = balles[:12]
        missile = None
        missile2 = None
        mien = None
        missile_adv = False
        for m in state.MissileStates:
            mx, my = float(m.Position.X), float(m.Position.Y)
            if m.Owner == team:
                dm = hypot(mx - ex, my - ey)
                if mien is None or dm < mien[0]:
                    mien = (dm, mx, my)
                if P["missile_propre"] and getattr(m, "Armed", False):
                    dmoi = hypot(mx - px, my - py)
                    capm = atan2(float(m.Velocity.Y), float(m.Velocity.X))
                    if dmoi < 3.2 and abs((atan2(py - my, px - mx) - capm + PI) % DEUX_PI - PI) < 0.6:
                        mm = (dmoi, mx, my, capm)
                        if missile is None or dmoi < missile[0]:
                            missile, missile2 = mm, missile
                        elif missile2 is None or dmoi < missile2[0]:
                            missile2 = mm
            else:
                dm = hypot(mx - px, my - py)
                if dm < 12.0:
                    missile_adv = True
                if dm < 6.5:
                    mm = (dm, mx, my, atan2(float(m.Velocity.Y), float(m.Velocity.X)))
                    if missile is None or dm < missile[0]:
                        missile, missile2 = mm, missile
                    elif missile2 is None or dm < missile2[0]:
                        missile2 = mm

        # ==================== BEST graft 3: unarmed-dud hug ====================
        # Engine truth (Missile.cs): a round arms only after 1.0 u travelled;
        # an UNARMED round that touches the hull FIZZLES for zero damage.  A
        # point-blank launch (md < 1.72: contact needs md - 0.719 < 1.0 u of
        # travel) detonates for NOTHING if we do not run - and every retreat
        # or dash lets it arm and chase for 600.  Hold ground, spend nothing.
        _dud = False
        _dud_on = os.environ.get("VULTURE_BEST_DUD", "0") == "1"
        _dudv2 = os.environ.get("VULTURE_BEST_DUDV2", "0") == "1"
        if _dud_on and missile is not None:
            _adm = None
            for m in state.MissileStates:
                if m.Owner == team:
                    continue
                ddm = hypot(float(m.Position.X) - px, float(m.Position.Y) - py)
                if _adm is None or ddm < _adm[0]:
                    _adm = (ddm, bool(getattr(m, "Armed", True)))
            if _adm is not None and not _adm[1] and _adm[0] < 1.3:
                _dud = True
            if _dud:
                if self._dud_mark is None:
                    self._dud_mark = (frame, hp)
                    self._trace("DUD", frame, md=round(_adm[0], 3), hp=hp,
                                dash_cd=cd_da)
            elif self._dud_mark is not None:
                f0, hp0 = self._dud_mark
                self._dud_mark = None
                drop = hp0 - hp
                self._trace("DUD_END", frame, hp0=hp0, hp=hp, drop=round(drop, 1),
                            fizzle=drop < 1.0, ate=drop > 100.0)

        # ==================== BEST graft 2: dash-landing interception ====================
        # Engine truth: a dash carries 3.75 u along the PREVIOUS decision's
        # direction at 25 u/s with 9 i-frames - the dasher is unhittable in
        # flight and exactly predictable.  Our burst's velocity-lead aim
        # (k_lead 0.4) fires down the dash lane and lands behind them; the
        # hit lives at the LANDING point.  Used only while our rafale is
        # live (bullets read current aim each emit tick); elsewhere the
        # reference fire licensing keeps command.
        _en_spd = hypot(evx, evy)
        _dl = None
        _dl_on = os.environ.get("VULTURE_BEST_DLI", "0") == "1"
        _dli2 = os.environ.get("VULTURE_BEST_DLI2", "0") == "1"
        if _en_spd > 10.0 and self._en_spd_prev <= 10.0:
            self._trace("EDASH", frame, cd_mg=cd_mg, d=round(d, 2),
                        ecd_da=ecd_da, ehp=ehp)
        if _en_spd > 10.0:
            self._trace("EDASHF", frame, ehp=round(ehp, 1), cd_mg=cd_mg,
                        dl=int(_dl_on))
        if _dl_on and _en_spd > 10.0:
            uxv, uyv = evx / _en_spd, evy / _en_spd
            trav = 0.417 if self._en_spd_prev <= 10.0 else 1.875
            lx = min(max(ex + uxv * (3.75 - trav), -LIM_X), LIM_X)
            ly = min(max(ey + uyv * (3.75 - trav), -LIM_Y), LIM_Y)
            axl, ayl = lx - px, ly - py
            nal = hypot(axl, ayl)
            if nal > 1e-6:
                _dl = (axl / nal, ayl / nal)
        self._en_spd_prev = _en_spd

        bas, haut = G["bande_bas"], G["bande_haut"]
        avance = hp - ehp
        mode = 0
        if P["fin_de_partie"] and t > 25.0:
            if avance > 50.0 and not P["sans_peur"]:
                mode, bas, haut = 1, 6.0, 9.0
            elif avance < -50.0:
                mode, bas, haut = -1, 2.6, 4.6
        fenetre = P["fenetre"] and mode == 0 and G["fen_cd"] < ecd_mg <= 90 and cd_mg < 30 and not ferme
        if fenetre:
            bas, haut = G["fen_bas"], G["fen_haut"]
        punir = P["punir"] and G["pun_cd"] < ecd_mg <= 92 and cd_mg < 16 and vue
        if punir:
            bas, haut = G["pun_bas"], G["pun_haut"]
        _mat_on = os.environ.get("VULTURE_BEST_MATADOR", "0") == "1"
        if _mat_on and mode == 0 and not ferme and vue and cd_mg > 12 and cd_mi < 45 \
                and ecd_mi == 0 and ecd_mg > 40 and 5.2 < d < 7.6:
            bas, haut = 6.2, 7.4
            self._trace("MATADOR", frame, d=round(d, 2), ecd_mi=ecd_mi, ecd_mg=ecd_mg,
                        cd_mi=cd_mi, hp=hp, ehp=ehp)
        pred = P["predateur"] and cd_mg <= 12 and mode != 1
        if pred:
            bas, haut = G["pr_bas"], G["pr_haut"]
            if P["tir_contact"]:
                bas, haut = G["tc_bas"], G["tc_haut"]
        if P["recul_recharge"] and mode != -1 and not ferme and cd_mg > G["rr_cd"] and ecd_mg < 20 and not punir:
            bas, haut = max(bas, G["rr_bas"]), max(haut, G["rr_haut"])
        libre_zone = False
        if P["zone_recharge"] and prog > 0.0 and not ferme and t > G["zr_t"] and cd_mg > G["rr_cd"] and ecd_mg < 20 \
                and d < G["zr_dist"] and mode != -1:
            bas, haut, libre_zone = max(bas, G["zr_bas"]), max(haut, G["zr_haut"]), True
        if P["fuite_avance"]:
            if ferme:
                libre_zone = True
                if avance > 20.0:
                    mode, bas, haut = 1, 8.0, 12.0
                elif avance < -20.0:
                    mode, bas, haut = -1, 1.5, 3.0
                    if P["tout_pour_tout"]:
                        bas, haut = 0.9, 1.6
            elif t > 26.0 and avance > 50.0 * (40.0 - t) + G["fuite_marge"]:
                mode, bas, haut, libre_zone = 1, 7.0, 10.5, True
        fuite = mode == 1 and libre_zone
        if P["premier_sang"] and not P["sans_peur"] and mode == 0 and avance >= G["fuite_seuil"]:
            mode, bas, haut, fuite = 1, G["fuite_bas"], G["fuite_haut"], True
        radial = min(max(d - haut, 0.0), 1.0) - min(max(bas - d, 0.0), 1.0)
        if not vue and radial == 0.0:
            radial = 0.4
        if P["zigzag"] and vue and d < G["zig_dist"] and (ecd_mg > 90 or ecd_mg < 10):
            if self.n % int(G["zig_n"]) == 0:
                self.cote = -self.cote
        elif self.n % int(G["inversion"]) == 0:
            self.cote = -self.cote
        qx, qy = -uy * self.cote, ux * self.cote
        if min(libre(px, py, qx, qy, 1.3, proches, PAD_MUR), libre_bord(px, py, qx, qy, 1.3)) < 1.2:
            self.cote = -self.cote
            qx, qy = -qx, -qy
        Dx = radial * ux + G["strafe"] * qx
        Dy = radial * uy + G["strafe"] * qy
        rc = hypot(px, py)
        if rc > 0.5 and not libre_zone:
            w = G["centre"] * (0.3 + 0.7 * prog) * min(rc / 5.0, 1.0)
            Dx -= w * px / rc
            Dy -= w * py / rc
        marge_voulue = 1.8 if mode == 1 else G["marge_zone"]
        if prog > 0.0 and not ferme and not libre_zone:
            if zx - abs(px) < marge_voulue:
                Dx -= 1.5 * (marge_voulue - (zx - abs(px))) * (1.0 if px > 0 else -1.0)
            if zy - abs(py) < marge_voulue:
                Dy -= 1.5 * (marge_voulue - (zy - abs(py))) * (1.0 if py > 0 else -1.0)
        if ferme and rc > 1.5 and not libre_zone:
            Dx, Dy = Dx - 2.0 * px / rc, Dy - 2.0 * py / rc
        if P["mur_missile"] and not vue and not fuite and cd_mi <= G["mm_cd"] and G["ms_min"] + 0.4 < d < G["mm_dist"]:
            h = libre(px, py, ux, uy, d, obst, 0.12)
            if h < d - 1.2 and en_vue(px + ux * (h + 1.1), py + uy * (h + 1.1), ex, ey, obst, 0.35):
                Dx, Dy = ux + 0.2 * Dx, uy + 0.2 * Dy

        esq = P["esquives"]
        dash_dir = None
        if not esq:
            mvx = mvy = 0.0
            menace = False
            if missile is not None and missile[0] < 2.8:
                mvx, mvy, menace = cos(missile[3]), sin(missile[3]), True
                rx, ry = px - missile[1], py - missile[2]
            else:
                for (bx, by, bvx, bvy, T) in balles:
                    rx, ry = px - bx, py - by
                    if T < 0.45 and abs(rx * bvy - ry * bvx) / V_BALLE < TOUCHE_BALLE:
                        mvx, mvy, menace = bvx / V_BALLE, bvy / V_BALLE, True
                        break
            if menace:
                sx, sy = -mvy, mvx
                cote = sx * rx + sy * ry
                if abs(cote) < 0.2:
                    cote = -(sx * px + sy * py)
                if cote < 0:
                    sx, sy = -sx, -sy
                Dx, Dy = sx, sy
                if cd_da == 0 and (missile is None or missile[0] <= 2.0 or not (missile[0] < 2.8)):
                    dash_dir = (sx, sy)
        elif balles:
            Dx -= 0.3 * ux
            Dy -= 0.3 * uy

        if dash_dir is None and cd_da == 0 and vue and not ferme and (
                (P["dash_recul"] and d < G["recul_dist"] and mode != -1 and -(evx * ux + evy * uy) > 3.0)
                or (P["esq_fuite"] and ecd_mg >= 100 and d < G["esq_raf_dist"])
                or (P["sortie_dash"] and 60 < cd_mg <= 90 and ecd_mg < 25 and d < 3.5)):
            meilleur, sc_max = None, 0.0
            for k in range(16):
                hx, hy = CAPS[k]
                c = -(hx * ux + hy * uy)
                if c < 0.55:
                    continue
                f = min(libre(px, py, hx, hy, 3.9, murs_proches, PAD_MUR), libre_bord(px, py, hx, hy, 3.9))
                if f < 3.3:
                    continue
                fx, fy = px + hx * 3.75, py + hy * 3.75
                if prog > 0.0 and min(zx - abs(fx), zy - abs(fy)) < 0.4:
                    continue
                sc = 1.0 - abs(c - 0.75) + 0.3 * (hx * self.mv_prec[0] + hy * self.mv_prec[1]) \
                    + 0.05 * min(LIM_X - abs(fx), LIM_Y - abs(fy), 3.0)
                if P["sortie_couvert"] and not en_vue(fx, fy, ex, ey, murs, 0.05):
                    sc += 0.5                      # v11 : on sort derriere un mur
                if sc > sc_max:
                    meilleur, sc_max = (hx, hy), sc
            if meilleur is not None:
                dash_dir = meilleur
                Dx, Dy = meilleur

        if punir and dash_dir is None and cd_da == 0 and d > haut + G["pun_dash"] and not balles:
            kk = max(range(16), key=lambda k: CAPS[k][0] * ux + CAPS[k][1] * uy)
            if min(libre(px, py, CAPS[kk][0], CAPS[kk][1], 3.9, proches, PAD_MUR), libre_bord(px, py, CAPS[kk][0], CAPS[kk][1], 3.9)) > 3.3:
                dash_dir = CAPS[kk]
                Dx, Dy = dash_dir
        if P["predateur"] and dash_dir is None and cd_da == 0 and cd_mg >= 100 and 1.8 < d < G["pr_charge"] + 1.0 and vue \
                and (ecd_mg > 15 or (ecd_da > 8 and not P["charge_prudente"])):
            kk = max(range(16), key=lambda k: CAPS[k][0] * ux + CAPS[k][1] * uy)
            dash_dir = CAPS[kk]
            Dx, Dy = dash_dir
        if P["charge_cd"] and pred and dash_dir is None and cd_da == 0 and cd_mg <= 4 and vue and ecd_da > G["cc_cd"] \
                and (ecd_mg > 15 or not P["charge_prudente"]) \
                and G["cc_min"] < d < G["cc_max"]:
            cxx, cyy = ex + evx * 0.15 - px, ey + evy * 0.15 - py
            kk = max(range(16), key=lambda k: CAPS[k][0] * cxx + CAPS[k][1] * cyy)
            if min(libre(px, py, CAPS[kk][0], CAPS[kk][1], 3.9, murs_proches, PAD_MUR), libre_bord(px, py, CAPS[kk][0], CAPS[kk][1], 3.9)) > d - 1.4:
                dash_dir = CAPS[kk]
                Dx, Dy = dash_dir
        if P["ascendant"] and pred and dash_dir is None and cd_da == 0 and vue and not balles and d > G["asc_dist"] \
                and ecd_mg > cd_mg + G["asc_ecart"]:
            kk = max(range(16), key=lambda k: CAPS[k][0] * ux + CAPS[k][1] * uy)
            if min(libre(px, py, CAPS[kk][0], CAPS[kk][1], 3.9, murs_proches, PAD_MUR), libre_bord(px, py, CAPS[kk][0], CAPS[kk][1], 3.9)) > d - 1.6:
                dash_dir = CAPS[kk]
                Dx, Dy = dash_dir
        self.sans_vue = 0 if vue else self.sans_vue + 1
        if self.bloque > 0:
            self.bloque -= 1
        db_ok = P["deblocage"] and t > G["db_t"] and not (mode == 1 and libre_zone)
        if not db_ok:
            self.bloque = 0
        if db_ok and t > G["db_t_vue"] and self.sans_vue >= G["db_vue"] and d < 4.5 and self.bloque == 0:
            self.bloque = int(G["db_n"])
        if P["deblocage"] and dash_dir is None and cd_da == 0 and self.bloque > 0 and not balles:
            meilleur, sc_max = None, -9.0
            for k in range(16):
                hx, hy = CAPS[k]
                c = hx * ux + hy * uy
                if c < -0.5:
                    continue
                f = min(libre(px, py, hx, hy, 3.9, murs_proches, PAD_MUR), libre_bord(px, py, hx, hy, 3.9))
                if f < 2.0:
                    continue
                L = f if f < 3.75 else 3.75
                fx, fy = px + hx * L, py + hy * L
                if ecart(fx, fy, obst) < 0.5:
                    continue
                voit = en_vue(fx, fy, ex, ey, obst, 0.12)
                sc = 0.1 * L + (1.0 if voit else 0.0)
                df = hypot(ex - fx, ey - fy)
                if cd_mg <= 12:
                    sc += 0.4 * c + (0.5 if 0.9 < df < 2.6 else 0.0)
                else:
                    sc += -0.4 * abs(c) + (0.3 if df > 2.5 else 0.0)
                if df < 0.9:
                    sc -= 1.0
                sc += 0.3 * (hx * self.mv_prec[0] + hy * self.mv_prec[1])
                if sc > sc_max:
                    meilleur, sc_max = (hx, hy), sc
            if meilleur is not None:
                dash_dir = meilleur
                Dx, Dy = meilleur
        if P["dash_bouclier"] and dash_dir is None and cd_da == 0 and state.ShieldStates:
            nD0 = hypot(Dx, Dy) or 1.0
            kk = max(range(16), key=lambda k: CAPS[k][0] * Dx + CAPS[k][1] * Dy)
            hx, hy = CAPS[kk]
            if libre(px, py, hx, hy, 1.2, proches, PAD_MUR) < 0.9 and libre(px, py, hx, hy, 1.2, murs_proches, PAD_MUR) >= 1.2 \
                    and min(libre(px, py, hx, hy, 3.9, murs_proches, PAD_MUR), libre_bord(px, py, hx, hy, 3.9)) > 3.3:
                dash_dir = (hx, hy)

        nD = hypot(Dx, Dy)
        if nD < 0.15:
            Dx, Dy, nD = qx, qy, 1.0
        Dx, Dy = Dx / nD, Dy / nD

        murs_on = P["murs"]
        sim_m = esq and missile is not None and missile[0] < 5.6 and not _dud
        sim_m2 = sim_m and P["deux_missiles"] and missile2 is not None and missile2[0] < 5.6
        w_large = G["w_large"] if (P["large_missile"] and missile_adv) else 0.0
        large_dist = G["large_dist"]
        w_cov = G["w_couvert"] if (P["couvert"] and cd_mg > 24 and ecd_mg < 60 and mode != -1 and not ferme and d > 3.0) else 0.0
        if P["fuite_couvert"] and fuite and d > 2.0:
            w_cov = 1.0
        if _dud and _dudv2 and missile is not None:
            # v2 hardening (forensics round 8): the dud events themselves were
            # clean (8/10 fizzles, zero warhead damage) yet the arm lost ~8
            # wins - the band logic still RETREATS during the hold, curving
            # the homing round past its 1.0 u arming point.  Anchor the cap
            # scan TOWARD the round instead: head-on contact shortens its
            # path, and closing faster widens the fizzle window (contact
            # travel < 1.0 u up to md 2.86 at full closure).
            Dx, Dy = (missile[1] - px) / missile[0], (missile[2] - py) / missile[0]

        best_k, best_s, best_hits, best_th, best_mi = -1, -1e9, 0, 9.0, 0
        libres = [0.0] * 16
        for k in range(16):
            hx, hy = CAPS[k]
            a = hx * Dx + hy * Dy
            if a < -0.75 and not (balles or sim_m):
                continue
            f = min(libre(px, py, hx, hy, 4.0, proches, PAD_MUR), libre_bord(px, py, hx, hy, 4.0))
            libres[k] = f
            s = a
            if f < 1.6:
                s -= 2.5 * (1.0 - f / 1.6)
            if murs_on:
                av = f if f < 1.5 else 1.5
                cxm, cym = LIM_X - abs(px + hx * av), LIM_Y - abs(py + hy * av)
                c = cxm if cxm < cym else cym
                if c < 2.2:
                    s -= 0.5 * (2.2 - c)
                    if cxm < 3.0 and cym < 3.0:
                        s -= 0.35 * (3.0 - (cxm if cxm > cym else cym))
                s += 0.25 * f / 4.0
            if prog > 0.0 and not ferme and not libre_zone:
                mz = min(zx - 0.14 - abs(px + hx), zy - 0.08 - abs(py + hy))
                if mz < 0.0:
                    s -= (1.2 - 2.0 * mz) if marge_zone > 0.0 else -1.5 * mz
                elif mz < 0.6:
                    s -= 0.6 - mz
            hits, th, mi = 0, 9.0, 0
            if esq:
                if balles:
                    hits, th = balles_touchees(px, py, hx, hy, f, balles)
                    s -= 2.5 * hits
                if sim_m:
                    mi, dfin = sim_missile(px, py, hx, hy, f, missile[1], missile[2], missile[3])
                    s += -6.0 + 0.1 * mi if mi else 0.5 * min(dfin, 3.0) / 3.0
                    if sim_m2:
                        mi2, _ = sim_missile(px, py, hx, hy, f, missile2[1], missile2[2], missile2[3])
                        if mi2:
                            s -= 5.0
                            if not mi:
                                mi = mi2
            if w_large > 0.0:
                av = f if f < 1.4 else 1.4
                qx2, qy2 = px + hx * av, py + hy * av
                for (cx, cy, hx2, hy2, c, s2) in proches:
                    rx, ry = qx2 - cx, qy2 - cy
                    gx = abs(rx * c + ry * s2) - hx2
                    gy = abs(ry * c - rx * s2) - hy2
                    g = gx if gx > gy else gy
                    if g < large_dist:
                        s -= w_large * (large_dist - g) / large_dist
                        break
            if w_cov > 0.0:
                av = f if f < 1.4 else 1.4
                if not en_vue(px + hx * av, py + hy * av, ex, ey, murs, 0.05):
                    s += w_cov
            if k == self.k_prec:
                s += 0.15
            if s > best_s:
                best_k, best_s, best_hits, best_th, best_mi = k, s, hits, th, mi
        mvx, mvy = CAPS[best_k]
        f_best = libres[best_k]

        self.hist.append((px, py))
        if len(self.hist) > 18:
            ox, oy = self.hist.pop(0)
            if hypot(px - ox, py - oy) < 0.5:
                self.cote = -self.cote
                self.hist = []
                if P["deblocage"]:
                    self.bloque = int(G["db_n"])

        lmx, lmy = self.mv_prec
        dash = False
        danger_missile = False
        if missile is not None:
            dm = missile[0]
            err = abs((atan2(py - missile[2], px - missile[1]) - missile[3] + PI) % DEUX_PI - PI)
            danger_missile = (0 < best_mi <= 16) or (dm < 2.3 and err < 0.7)
        if _dud:
            danger_missile = False
        if esq and danger_missile and cd_da == 0:
            tx, ty = (missile[1] - px) / missile[0], (missile[2] - py) / missile[0]
            cand, sc_max = None, -9.0
            for k in range(16):
                hx, hy = CAPS[k]
                c = hx * tx + hy * ty
                if c < -0.2 or c > 0.85:
                    continue
                f = min(libre(px, py, hx, hy, 3.9, murs_proches, PAD_MUR), libre_bord(px, py, hx, hy, 3.9))
                if f < 3.0:
                    continue
                fx, fy = px + hx * 3.75, py + hy * 3.75
                sc = -abs(c - 0.5) + 0.8 * (hx * lmx + hy * lmy)
                if prog > 0.0 and min(zx - abs(fx), zy - abs(fy)) < 0.0:
                    sc -= 1.0
                if sc > sc_max:
                    cand, sc_max = (hx, hy), sc
            if cand is not None:
                dash_dir = cand
        if dash_dir is not None:
            mvx, mvy = dash_dir
            dash = cd_da == 0 and lmx * mvx + lmy * mvy > 0.92
        elif esq and cd_da == 0 and best_hits >= 2 and best_th < 0.3 and (lmx or lmy):
            f = min(libre(px, py, lmx, lmy, 3.9, murs_proches, PAD_MUR), libre_bord(px, py, lmx, lmy, 3.9))
            if f > 3.0:
                fx, fy = px + lmx * 3.75, py + lmy * 3.75
                apres, _ = balles_touchees(fx - lmx * 1.05, fy - lmy * 1.05, lmx, lmy, 9.0, balles, 0.15)
                if apres < best_hits and (prog == 0.0 or min(zx - abs(fx), zy - abs(fy)) > 0.0 or marge_zone < 0.0):
                    dash = True
        if not dash and P["esquive_rafale"] and cd_da == 0 and dash_dir is None and vue and d < G["esq_raf_dist"] and ecd_mg >= 108 \
                and (lmx or lmy):
            if min(libre(px, py, lmx, lmy, 3.9, murs_proches, PAD_MUR), libre_bord(px, py, lmx, lmy, 3.9)) > 3.0:
                fx, fy = px + lmx * 3.75, py + lmy * 3.75
                if libre_zone or prog == 0.0 or min(zx - abs(fx), zy - abs(fy)) > 0.0:
                    dash = True
        if not dash and P["esq_immediat"] and cd_da == 0 and vue and d < G["ei_dist"] and ecd_mg >= 104 and cd_mg <= 90 \
                and (lmx or lmy) and lmx * ux + lmy * uy < 0.4 \
                and min(libre(px, py, lmx, lmy, 3.9, murs_proches, PAD_MUR), libre_bord(px, py, lmx, lmy, 3.9)) > 2.5:
            dash = True
        if not dash and P["dash_ultime"] and esq and cd_da == 0 and missile is not None and (
                0 < best_mi <= 8 or (missile[0] < 1.5 and danger_missile)):
            dash = True
        if not dash and cd_da == 0 and dash_dir is None and (lmx or lmy):
            dehors = prog > 0.0 and marge_zone < 0.0 and not ferme
            if ferme or (dehors and -(lmx * px + lmy * py) > 0.3 * rc):
                if min(libre(px, py, lmx, lmy, 3.9, murs_proches, PAD_MUR), libre_bord(px, py, lmx, lmy, 3.9)) > 2.0 \
                        and lmx * mvx + lmy * mvy > 0.5:
                    dash = True

        tx, ty = ex, ey
        for _ in range(2):
            tv = hypot(tx - px, ty - py) / V_BALLE
            tx, ty = ex + evx * tv * G["k_lead"], ey + evy * tv * G["k_lead"]
        tx = min(max(tx, -LIM_X), LIM_X)
        ty = min(max(ty, -LIM_Y), LIM_Y)
        ax, ay = tx - px, ty - py
        rafale = cd_mg > 90
        if self.portee is None:
            self.portee = G["mg_max"]
        mg = cd_mg == 0 and vue and d < self.portee
        contre_bouclier = False
        if P["predateur"]:
            mg = cd_mg == 0 and vue and (d < G["pr_tir"] or (d < G["pr_tir_cd"] and (ecd_da > 8 or ecd_mg > 90))
                                         or (d < G["pr_charge"] and cd_da == 0 and (ecd_mg > 15 or ecd_da > 8)))
            if P["tir_fin_dash"]:
                if ecd_da > G["tfd_max"]:
                    mg = False
                elif cd_mg == 0 and vue and 8 < ecd_da and d < G["pr_charge"] + 0.8:
                    mg = True
            if P["tir_contact"] and mode != -1:
                if mg and d >= G["tc_dist"] and ecd_da <= 8 and ecd_sh <= 8 and self.attente < G["tc_attente"]:
                    mg = False
                    self.attente += 1
                elif mg:
                    self.attente = 0
            if P["tout_pour_tout"] and ferme and avance < -20.0 and cd_mg == 0 and vue and d < G["pr_tir_cd"]:
                mg = True
            contre_bouclier = ecd_mg > 90 and cd_mg > 0
        elif P["contre_rafale"] and vue and d < G["contre_dist"] and mode != -1:
            if ecd_mg > 90:
                if mg:
                    mg = False
                contre_bouclier = True
            elif mg and ecd_mg < 12 and self.patience < G["contre_attente"]:
                mg = False
                self.patience += 1
            elif mg:
                self.patience = 0
        if P["tir_utile"]:
            if self.suivi is not None and self.n - self.suivi[0] >= 16:
                perte = self.suivi[1] - ehp
                if perte < 390.0:
                    self.long_n += 1
                    self.long_dmg += perte
                    if self.long_n >= 2 and self.long_dmg / self.long_n < 70.0:
                        self.portee = G["portee_courte"]
                self.suivi = None
            if mg and 2.2 < d < 5.5 and ecd_da == 0 and self.attente < G["attente_max"]:
                mg = False
                self.attente += 1
            elif mg:
                self.attente = 0
                if d > 4.5 and self.suivi is None:
                    self.suivi = (self.n, ehp)
        if rafale:
            if d < G["dist_spray"]:
                if P["spray_anticipe"]:
                    na = hypot(ax, ay) or 1.0
                    off = self.rng.gauss(0.0, G["sigma_anticipe"])
                    ax, ay = ax - ay / na * off, ay + ax / na * off
                else:
                    off = self.rng.gauss(0.0, G["sigma_spray"])
                    ax, ay = dx - uy * off, dy + ux * off
            elif P["eventail"]:
                na = hypot(ax, ay) or 1.0
                off = (0.25 + 0.06 * d) * EVENTAIL[min((120 - cd_mg) // 4, 7)]
                ax, ay = ax - ay / na * off, ay + ax / na * off
            else:
                s_ = -0.5 + 2.0 * (120 - cd_mg) / 30.0
                ax, ay = dx + s_ * (tx - ex), dy + s_ * (ty - ey)
            if _dl is not None:
                ax, ay = _dl[0], _dl[1]
                self._trace("DLI", frame, hp=hp, ehp=ehp, d=round(d, 2))
        # ==================== BEST graft 1: warhead shoot-down ====================
        # Vulture-validated trait absent from v14: bullets detonate armed
        # warheads, and at md 2.2-7.0 approaching with ti <= 1.3 the burst
        # covers the whole final approach (detonation AOE ~1.4 u never
        # reaches the hull).  v14 answers rounds only with dash/shield and
        # never shoots them; its knife fire economy is untouched because
        # the anti-tank gun only licenses d < 3.6 (portee) while the
        # intercept window lives at 2.2-7.0.  Gun ready -> aim the closing
        # triangle lead and fire; burst live -> bend the remaining stream
        # onto the round's lane (bullets read the CURRENT aim at each emit
        # tick); a live intercept suppresses our own launch this tick.
        _sd = None
        _sd_on = os.environ.get("VULTURE_BEST_SD", "0") == "1"
        if _sd_on and state.MissileStates and (cd_mg == 0 or rafale) and not mien:
            for m in state.MissileStates:
                if m.Owner == team:
                    continue
                mx, my = float(m.Position.X), float(m.Position.Y)
                md = hypot(mx - px, my - py)
                if md < 2.2 or md > 7.0:
                    continue
                mvx, mvy = float(m.Velocity.X), float(m.Velocity.Y)
                vm = hypot(mvx, mvy)
                if vm < 1e-6:
                    continue
                rx, ry = px - mx, py - my
                rl = hypot(rx, ry) or 1.0
                rad = (mvx * rx + mvy * ry) / rl
                if rad < 1.0:
                    continue
                ti = md / (V_BALLE + rad)
                if ti > 1.3:
                    continue
                sc = (7.0 - md) * 100.0 + rad * 50.0
                if _sd is None or sc > _sd[0]:
                    _sd = (sc, mx + mvx * min(max(ti, 0.08), 1.2),
                           my + mvy * min(max(ti, 0.08), 1.2))
        _sd_active = False
        if _sd is not None:
            ax, ay = _sd[1] - px, _sd[2] - py
            na = hypot(ax, ay) or 1.0
            ax, ay = ax / na, ay / na
            if cd_mg == 0:
                mg = True
            _sd_active = True
        tir_missile = False
        obst_m = obst
        vue_m = vue
        if P["missile_sans_bouclier"]:
            obst_m = murs
            vue_m = libre(px, py, ux, uy, d, murs, 0.12) >= d - 1e-6 and libre(px, py, ux, uy, 2.9, obst, 0.35) >= 2.9
        if cd_mi == 0 and vue_m and G["missile_min"] < d < G["missile_max"] and not rafale \
                and en_vue(px + ux * 1.5, py + uy * 1.5, ex, ey, obst_m, 0.35) \
                and libre(px, py, ux, uy, 1.6, obst, 0.35) >= 1.6:
            if aim_px * ux + aim_py * uy > 0.985:
                tir_missile = True
            if not mg:
                ax, ay = dx, dy
        elif P["missile_eclat"] and cd_mi == 0 and not rafale and not mg and d > 2.0 \
                and self._eclat(px, py, ux, uy, ex, ey, evx, evy, obst) is not None:
            sx, sy = self._eclat(px, py, ux, uy, ex, ey, evx, evy, obst)
            ax, ay = sx, sy
            if aim_px * sx + aim_py * sy > 0.985:
                tir_missile = True
        elif P["missile_saut"] and cd_mi == 0 and not rafale and not mg and d > G["ms_min"] and self._saut(px, py, ux, uy, ex, ey, obst) is not None:
            sx, sy = self._saut(px, py, ux, uy, ex, ey, obst)
            ax, ay = sx, sy
            if aim_px * sx + aim_py * sy > 0.985:
                tir_missile = True
        elif P["guidage"] and mien is not None and not rafale and not mg:
            gx, gy = ex + evx * 0.1 - mien[1], ey + evy * 0.1 - mien[2]
            if hypot(gx, gy) > 0.8:
                if en_vue(mien[1], mien[2], ex, ey, murs, 0.35):
                    ax, ay = gx, gy
                elif P["missile_mur"]:
                    w = detour(mien[1], mien[2], ex, ey, murs)
                    if w is not None:
                        ax, ay = w[0] - mien[1], w[1] - mien[2]
        elif P["missile_mur"] and cd_mi == 0 and not vue and not rafale and d > G["missile_min"]:
            w = detour(px, py, ex, ey, murs)
            if w is not None and w[2] < G["mur_max"] and d > G["mur_dist"]:
                wx, wy = w[0] - px, w[1] - py
                nw = hypot(wx, wy)
                if nw > 3.5 and libre(px, py, wx / nw, wy / nw, 2.7, obst, 0.35) >= 2.7:
                    ax, ay = wx, wy
                    if (aim_px * wx + aim_py * wy) / nw > 0.985:
                        tir_missile = True

        if _sd_active:
            tir_missile = False       # the round is the bigger threat
        if P["missile_timing"] and tir_missile:
            # v11 : Arene et simulation, un missile touche 1 a 2 % du temps quand son dash est disponible a l'impact et
            # 3,5 a 7 % quand il recharge encore. On retient le missile (0,9 s au plus) jusqu'a ce que son dash soit parti.
            if ecd_da < (d - 1.5) / 9.0 * 60.0 + 4.0 and self.att_mi < G["mt_attente"]:
                tir_missile = False
                self.att_mi += 1
                self._trace("MHOLD", frame, d=round(d, 2), ecd_da=ecd_da,
                            hp=hp, ehp=ehp, held=self.att_mi)
            else:
                if self.att_mi > 0:
                    self._trace("MFIRE", frame, d=round(d, 2), ecd_da=ecd_da,
                                hp=hp, ehp=ehp, held=self.att_mi)
                self.att_mi = 0
        _pun_on = os.environ.get("VULTURE_BEST_PUNISH", "0") == "1"
        if _pun_on and cd_mi == 0 and not tir_missile and not mg and not rafale \
                and G["missile_min"] < d < 14.0 \
                and en_vue(px + ux * 1.5, py + uy * 1.5, obst_m, 0.35) \
                and libre(px, py, ux, uy, 1.6, obst, 0.35) >= 1.6:
            t_imp = (d / 9.0) * 60.0 + 6.0
            if ecd_da > t_imp:
                tir_missile = True
                ax, ay = dx, dy
                self._trace("PUNISH", frame, d=round(d, 2), ecd_da=ecd_da,
                            t_imp=round(t_imp, 1), hp=hp, ehp=ehp)

        bouclier = False
        if contre_bouclier and cd_sh == 0 and d > 2.6 and ecd_mg >= 104 and aim_px * ux + aim_py * uy > 0.9:
            bouclier = True
        if P["bouclier_apres_missile"] and cd_sh == 0 and cd_mi >= 82 and 2.6 < d < 9.0 and not rafale and not mg \
                and aim_px * ux + aim_py * uy > 0.9:
            bouclier = True
        if P["bouclier_toujours"] and cd_sh == 0 and G["bt_min"] < d < G["bt_max"] and not rafale and not mg \
                and cd_mi >= G["bt_cdmi"] and not tir_missile \
                and aim_px * ux + aim_py * uy > 0.9:
            bouclier = True
        if P["bouclier_contre"] and cd_sh == 0 and not bouclier and cd_mi >= G["bc_cdmi"] and G["bc_min"] < d < G["bc_max"] \
                and not rafale and not mg and not tir_missile and aim_px * ux + aim_py * uy > 0.9:
            bouclier = True
        if P["bouclier_terrain"] and cd_sh == 0 and not bouclier and not rafale and not mg and not tir_missile \
                and 2.4 < d < G["bg_max"] and aim_px * ux + aim_py * uy > 0.9:
            bsx, bsy = px + 2.0 * ux, py + 2.0 * uy
            re = hypot(ex, ey)
            emz = min(zx - abs(ex), zy - abs(ey))
            if prog > 0.0 and not ferme and emz < G["bg_marge"] and marge_zone > emz + 0.8 and re > 1.0:
                cx2, cy2 = -ex / re, -ey / re
                tt = (bsx - ex) * cx2 + (bsy - ey) * cy2
                if 0.3 < tt < re and abs((bsx - ex) * cy2 - (bsy - ey) * cx2) < 0.9:
                    bouclier = True
            if not bouclier and G["bg_pin"] > 0.0 and d < 4.2 and min(
                    libre(ex, ey, ux, uy, 2.0, murs, PAD_MUR), libre_bord(ex, ey, ux, uy, 2.0)) < 1.2:
                bouclier = True
        if P["bouclier_avance"] and cd_sh == 0 and not bouclier and mode == 1 and vue and 2.4 < d < 8.0 and not rafale \
                and not mg and not tir_missile and aim_px * ux + aim_py * uy > 0.9:
            bouclier = True                        # v11 : devant aux PV, on temporise derriere des boucliers
        if P["bouclier_recharge"] and cd_sh == 0 and not bouclier and vue and d < G["br_dist"] and cd_mg > 30 \
                and ecd_mg < 10 and not rafale and aim_px * ux + aim_py * uy > 0.9:
            bouclier = True
        if P["bouclier_rythme"] and cd_sh == 0 and not bouclier and vue and 1.5 < d < G["bry_dist"] and cd_mg > 30 \
                and not rafale and aim_px * ux + aim_py * uy > 0.9:
            bouclier = True
        if P["bouclier_missile"] and cd_sh == 0 and not bouclier and missile is not None and 2.9 < missile[0] < 5.8:
            bx, by = missile[1] - px, missile[2] - py
            if abs((atan2(-by, -bx) - missile[3] + PI) % DEUX_PI - PI) < 0.5:
                if (aim_px * bx + aim_py * by) / missile[0] > 0.95:
                    bouclier = True
                elif not rafale and not mg and missile[0] > 3.8:
                    ax, ay, tir_missile = bx, by, False
        if cd_sh == 0 and d > 2.6 and not bouclier:
            if danger_missile and (cd_da > 0 or dash_dir is None) and not dash:
                bx, by = missile[1] - px, missile[2] - py
                if missile[0] > 2.5:
                    if (aim_px * bx + aim_py * by) / missile[0] > 0.94:
                        bouclier = True
                    elif not rafale:
                        ax, ay, mg, tir_missile = bx, by, False, False
            elif cd_da > 0 and not rafale:
                n_face = 0
                for (bx, by, bvx, bvy, T) in balles:
                    if T < 0.4 and (bvx * aim_px + bvy * aim_py) < -0.85 * V_BALLE \
                            and (bx - px) ** 2 + (by - py) ** 2 > 6.0:
                        n_face += 1
                if n_face >= 2 and (not esq or best_hits >= 1):
                    bouclier = True
            if not bouclier and P["bouclier_fuite"] and fuite and vue and d < 9.0 and not rafale and cd_mg > 0 \
                    and aim_px * ux + aim_py * uy > 0.9:
                bouclier = True
            if not bouclier and not P["sans_bouclier_recharge"] and vue and d < 9.0 and 82 <= cd_mg <= 90:
                bouclier = True

        if P["garde_missile"]:
            # v13 : notre missile vole a 9 u/s, le dash a 25 u/s. Un dash vers l'avant juste apres le tir nous fait
            # depasser le missile, qui nous touche dans le dos (600 PV) : 0,22 fois par partie dans v12, 0,03 dans v8.
            if self.tir_recent > 0:
                self.tir_recent -= 1
            if dash:
                if self.tir_recent > 0 and lmx * self.tir_dir[0] + lmy * self.tir_dir[1] > 0.4:
                    dash = False
                else:
                    for m in state.MissileStates:
                        if m.Owner != team:
                            continue
                        rx, ry = float(m.Position.X) - px, float(m.Position.Y) - py
                        dm = hypot(rx, ry)
                        if dm < 3.4 and rx * lmx + ry * lmy > 0.5 * dm:
                            dash = False               # notre missile est devant nous dans le cap du dash
                            break
            if dash and tir_missile and lmx * aim_px + lmy * aim_py > 0.4:
                tir_missile = False                # on dashe vers l'avant a ce coup : le missile attend
            if tir_missile:
                self.tir_recent = 3
                self.tir_dir = (aim_px, aim_py)
        if _dud and _dudv2:
            dash = False
        # ==================== BEST graft 5: warhead death-save ====================
        # Death ledger (round 9, 24 traced games): 3 of 5 warhead hits taken
        # landed with our dash READY - the reference dodge ladder rejected
        # every cap (its f >= 3.0 clearance filter is unsatisfiable near
        # walls and collapsed zone edges).  This save activates ONLY when a
        # round threatens AND that ladder already failed: the counterfactual
        # is a 400-600 hit, so the decision cannot cost more than it saves
        # (the variance-immune class).  Relaxed clearance (f >= 1.2),
        # align-then-dash like the reference ladder, shield fallback.
        _whs_on = os.environ.get("VULTURE_BEST_WHARD", "0") == "1"
        if _whs_on and not dash and cd_da == 0 and dash_dir is None \
                and missile is not None and danger_missile and best_mi > 0 \
                and not _dud:
            txw, tyw = (missile[1] - px) / missile[0], (missile[2] - py) / missile[0]
            cand, sc_max = None, -9.0
            for k in range(16):
                hx, hy = CAPS[k]
                c = hx * txw + hy * tyw
                if c < -0.2 or c > 0.85:
                    continue
                fw = min(libre(px, py, hx, hy, 3.9, murs_proches, PAD_MUR),
                         libre_bord(px, py, hx, hy, 3.9))
                if fw < 1.2:
                    continue
                sc = fw - abs(c - 0.4)
                if sc > sc_max:
                    cand, sc_max = (hx, hy), sc
            if cand is not None:
                mvx, mvy = cand
                if lmx * cand[0] + lmy * cand[1] > 0.92:
                    dash = True
                self._trace("WHARD", frame, md=round(missile[0], 2), mi=best_mi,
                            dash=int(dash), hp=hp, ehp=ehp)
            elif cd_sh == 0 and not bouclier and missile[0] > 2.0:
                bouclier = True
                self._trace("WHARDSH", frame, md=round(missile[0], 2), hp=hp)
        if _dli2 and _dl is not None and not rafale and mg:
            ax, ay = _dl[0], _dl[1]
        self.k_prec = best_k
        self.mv_prec = (mvx, mvy)
        na = hypot(ax, ay)
        if na < 1e-6:
            ax, ay, na = ux, uy, 1.0
        if self._trace_f is not None:
            _drop = 0.0 if self._hp_prev is None else self._hp_prev - hp
            if _drop > 100.0:
                self._trace("HIT", frame, drop=round(_drop, 1), hp=round(hp, 1),
                            px=round(px, 2), py=round(py, 2), d=round(d, 2),
                            cd_da=cd_da, cd_sh=cd_sh, cd_mi=cd_mi, ecd_da=ecd_da)
            self._trace("S", frame, hp=round(hp, 1), ehp=round(ehp, 1),
                        px=round(px, 2), py=round(py, 2), zx=round(zx, 2),
                        cd_mg=cd_mg, cd_mi=cd_mi, cd_sh=cd_sh, cd_da=cd_da,
                        ecd_da=ecd_da, ecd_mg=ecd_mg)
            self._hp_prev = hp
        return (mvx, mvy, ax / na, ay / na, bool(mg), bool(tir_missile), bool(bouclier), bool(dash))


# ------------------ adaptation : etat natif -> dictionnaire obs de l'annexe ------------------
def _obs_depuis_state(state):
    me, en = state.SelfShip, state.EnemyShip
    team = me.Team

    def _nav(v):
        return dict(x=float(v.Position.X), y=float(v.Position.Y),
                    vx=float(v.Velocity.X), vy=float(v.Velocity.Y), hp=float(v.Health),
                    aim=(float(v.AimingDirection.X), float(v.AimingDirection.Y)),
                    cd_mg=int(v.MachineGunCooldownFramesLeft), cd_missile=int(v.MissileCooldownFramesLeft),
                    cd_shield=int(v.ShieldCooldownFramesLeft), cd_dash=int(v.DashCooldownFramesLeft))
    walls = []
    for w in state.WallStates:
        rot = float(w.Rotation)
        walls.append(dict(x=float(w.Position.X), y=float(w.Position.Y), hw=0.5 * float(w.Size.X),
                          hh=0.5 * float(w.Size.Y), c=cos(rot), s=sin(rot)))
    shields = []
    for sh in getattr(state, "ShieldStates", None) or []:
        shields.append(dict(x=float(sh.Position.X), y=float(sh.Position.Y), ang=float(sh.Rotation),
                            hp=float(getattr(sh, "Health", 1500.0)), mine=(getattr(sh, "Owner", None) == team)))
    bullets = []
    for b in state.BulletStates:
        bullets.append(dict(x=float(b.Position.X), y=float(b.Position.Y),
                            vx=float(b.Velocity.X), vy=float(b.Velocity.Y), mine=(b.Owner == team)))
    missiles = []
    for mm in state.MissileStates:
        missiles.append(dict(x=float(mm.Position.X), y=float(mm.Position.Y),
                             vx=float(mm.Velocity.X), vy=float(mm.Velocity.Y), mine=(mm.Owner == team),
                             armed=bool(getattr(mm, "Armed", False))))
    return dict(frame=int(getattr(state, "Frame", 0) or 0),
                zone_half=(float(state.ZoneHalfSize.X), float(state.ZoneHalfSize.Y)),
                self_ship=_nav(me), enemy_ship=_nav(en), side_is_left=True,
                bullets=bullets, missiles=missiles, shields=shields, walls=walls)

# ============================ recherche profonde (rollout depth-1) ============================
# Reconstruction de l'état complet observé -> micro-simulateur physique (miroir du moteur) ->
# évaluation de candidats (cap de déplacement + déclencheurs) sur un horizon court, avec un
# modèle d'adversaire pas cher (bande + visée anticipée + rafale/missile/bouclier déterministes).
# Deterministe, aucun tirage. Activation gatee ("chaud") pour respecter le budget 5 ms.

_ZSW6 = 0.719 ** 2                                   # (rayon vaisseau + rayon missile)^2
_MR2 = 0.419 ** 2


def _cbd2(cx, cy, r):
    x, y, hw, hh, c, s = r[:6]
    dx, dy = cx - x, cy - y
    lx = dx * c + dy * s
    ly = -dx * s + dy * c
    qx = lx if lx < hw else hw
    if qx < -hw:
        qx = -hw
    qy = ly if ly < hh else hh
    if qy < -hh:
        qy = -hh
    ddx, ddy = lx - qx, ly - qy
    return ddx * ddx + ddy * ddy


def _push_out(t, r):
    x, y, hw, hh, c, s = r[:6]
    dx, dy = t[0] - x, t[1] - y
    lx = dx * c + dy * s
    ly = -dx * s + dy * c
    qx = lx if lx < hw else hw
    if qx < -hw:
        qx = -hw
    qy = ly if ly < hh else hh
    if qy < -hh:
        qy = -hh
    ddx, ddy = lx - qx, ly - qy
    d2 = ddx * ddx + ddy * ddy
    if d2 >= _MR2:
        return
    if d2 > 1e-12:
        dd = math.sqrt(d2)
        nx, ny = ddx / dd, ddy / dd
        pen = 0.419 - dd
    else:
        if abs(lx) > abs(ly):
            nx, ny, pen = (1.0, 0.0, hw + 0.419 - abs(lx)) if lx > 0 else (-1.0, 0.0, hw + 0.419 - abs(lx))
        else:
            nx, ny, pen = (0.0, 1.0, hh + 0.419 - abs(ly)) if ly > 0 else (0.0, -1.0, hh + 0.419 - abs(ly))
    wx_ = nx * c - ny * s
    wy_ = nx * s + ny * c
    t[0] += wx_ * pen
    t[1] += wy_ * pen
    vn = t[2] * wx_ + t[3] * wy_
    if vn < 0:
        t[2] -= vn * wx_
        t[3] -= vn * wy_


def _micro_step(mw, acts):
    walls, shields, bullets, missiles = mw[0], mw[1], mw[2], mw[3]
    tanks = mw[4]
    for t in tanks:
        if not t[17]:
            continue
        for i in (9, 10, 11, 12):
            if t[i] > 0:
                t[i] -= 1
        mx, my, ax_, ay_, mg, wid, sh, dsh = acts[t[18]]
        if ax_ * ax_ + ay_ * ay_ > 0:
            l = 1.0 / math.sqrt(ax_ * ax_ + ay_ * ay_)
            t[5], t[6] = ax_ * l, ay_ * l
        if t[13] > 0:
            t[13] -= 1
            if t[13] == 0:
                t[14] = 0
                t[2], t[3] = t[19], t[20]
        elif mx or my:
            l = math.hypot(mx, my)
            if l > 1.0:
                mx, my = mx / l, my / l
            t[2], t[3] = mx * 7.0, my * 7.0
            t[7], t[8] = mx, my
        if mg and t[9] == 0:
            t[9] = 120
            t[15] = 30
            t[16] = 0
        if wid and t[10] == 0:
            t[10] = 90
            sx = t[0] + t[5] * 1.5
            sy = t[1] + t[6] * 1.5
            missiles.append([sx, sy, math.atan2(t[6], t[5]), 0.0, t[18], False, True,
                             (sx - t[0]) ** 2 + (sy - t[1]) ** 2 >= _ZSW6])
        if sh and t[11] == 0:
            t[11] = 120
            sx = t[0] + t[5] * 2.0
            sy = t[1] + t[6] * 2.0
            ang = math.atan2(t[6], t[5]) + 1.5707963267948966
            shields.append([sx, sy, 0.75, 0.1, math.cos(ang), math.sin(ang), 1500.0, t[18], True])
        if dsh and t[12] == 0:
            t[12] = 42
            dx_, dy_ = t[7], t[8]
            l = math.hypot(dx_, dy_)
            if l > 0:
                dx_, dy_ = dx_ / l, dy_ / l
            else:
                dx_, dy_ = 1.0, 0.0
            t[19], t[20] = t[2], t[3]
            t[2], t[3] = dx_ * 25.0, dy_ * 25.0
            t[13] = 9
            t[14] = 9
            t[15] = 0
        if t[15] > 0:
            t[15] -= 1
            elapsed = 30 - t[15]
            while t[16] < 10 and elapsed >= 3 * t[16]:
                bullets.append([t[0] + t[5] * 0.7, t[1] + t[6] * 0.7, t[5] * 17.0, t[6] * 17.0, t[18], True])
                t[16] += 1
    for m in missiles:
        if not m[6]:
            continue
        own = tanks[m[4]]
        if not m[7]:
            dxm = m[0] - own[0]
            dym = m[1] - own[1]
            if dxm * dxm + dym * dym >= _ZSW6:
                m[5] = True
        goal = math.atan2(own[6], own[5])
        d = goal - m[2]
        while d > math.pi:
            d -= 6.283185307179586
        while d < -math.pi:
            d += 6.283185307179586
        m[2] += -0.04 if d < -0.04 else (0.04 if d > 0.04 else d)
        m[3] += 0.15
        if not m[5] and m[3] >= 1.0:
            m[5] = True
            m[7] = True
    for b in bullets:
        if b[5] and (abs(b[0]) > 15.7 or abs(b[1]) > 9.7):
            b[5] = False
    for t in tanks:
        if t[17]:
            t[0] += t[2] * 0.016666666666666666
            t[1] += t[3] * 0.016666666666666666
    for b in bullets:
        if b[5]:
            b[0] += b[2] * 0.016666666666666666
            b[1] += b[3] * 0.016666666666666666
    for m in missiles:
        if m[6]:
            m[0] += math.cos(m[2]) * 0.15
            m[1] += math.sin(m[2]) * 0.15
    for t in tanks:
        if not t[17]:
            continue
        if t[0] < -13.281:
            t[0] = -13.281
        elif t[0] > 13.281:
            t[0] = 13.281
        if t[1] < -7.281:
            t[1] = -7.281
        elif t[1] > 7.281:
            t[1] = 7.281
        for w in walls:
            _push_out(t, w)
        for sh in shields:
            if sh[8]:
                _push_out(t, sh)
    t0, t1 = tanks
    if t0[17] and t1[17]:
        dx, dy = t1[0] - t0[0], t1[1] - t0[1]
        d2 = dx * dx + dy * dy
        if 1e-12 <= d2 < (0.838 - 1e-12) * (0.838 - 1e-12):
            dd = math.sqrt(d2)
            nx, ny = dx / dd, dy / dd
            pen = (0.838 - dd) * 0.5
            t0[0] -= nx * pen
            t0[1] -= ny * pen
            t1[0] += nx * pen
            t1[1] += ny * pen
            vn = (t1[2] - t0[2]) * nx + (t1[3] - t0[3]) * ny
            if vn < 0:
                imp = vn * 0.5
                t0[2] += imp * nx
                t0[3] += imp * ny
                t1[2] -= imp * nx
                t1[3] -= imp * ny
    hm = None
    for b in bullets:
        if not b[5]:
            continue
        hit = False
        for t in tanks:
            if not t[17] or t[18] == b[4] or t[13] > 0:
                continue
            if (b[0] - t[0]) ** 2 + (b[1] - t[1]) ** 2 < (0.419 + 0.1) ** 2:
                _degat(mw, t, 60.0)
                hit = True
        if not hit:
            for sh in shields:
                if sh[8] and _cbd2(b[0], b[1], sh) < 0.01:
                    sh[6] -= 60.0
                    if sh[6] <= 0:
                        sh[8] = False
                    hit = True
        if not hit:
            for w in walls:
                if _cbd2(b[0], b[1], w) < 0.01:
                    hit = True
                    break
        if not hit:
            for m in missiles:
                if m[6] and (b[0] - m[0]) ** 2 + (b[1] - m[1]) ** 2 < (0.3 + 0.1) ** 2:
                    hit = True
                    if m[5]:
                        hm = (b, m)
                    else:
                        m[6] = False
                    break
        if hit:
            b[5] = False
    if hm is not None:
        b, m = hm
        if m[6]:
            m[6] = False
            m[5] = True
            _explose(mw, m, None)
    for m in missiles:
        if not m[6]:
            continue
        hit = None
        for t in tanks:
            if not t[17]:
                continue
            if t[18] == m[4] and not m[7]:
                continue
            if t[13] > 0:
                continue
            if (m[0] - t[0]) ** 2 + (m[1] - t[1]) ** 2 < _ZSW6:
                hit = t
                break
        if hit is None and m[5]:
            for sh in shields:
                if sh[8] and _cbd2(m[0], m[1], sh) < 0.09:
                    hit = sh
                    break
        if hit is None:
            for w in walls:
                if _cbd2(m[0], m[1], w) < 0.09:
                    hit = w
                    break
        if hit is None and m[5]:
            for b in bullets:
                if b[5] and b[4] != m[4] and (b[0] - m[0]) ** 2 + (b[1] - m[1]) ** 2 < (0.3 + 0.1) ** 2:
                    hit = b
                    break
        if hit is not None:
            if not m[5]:
                m[6] = False
                continue
            _explose(mw, m, hit)
    mw[2] = [b for b in bullets if b[5]]
    mw[3] = [m for m in missiles if m[6]]
    mw[1] = [s for s in shields if s[8]]
    zx, zy = mw[7]
    fprev = mw[8]
    el = fprev - 600
    if el < 0:
        el = 0
    elif el > 1800:
        el = 1800
    ech = 1.0 - el / 1800.0
    zx_n, zy_n = 13.70 * ech, 7.70 * ech
    dmg = 50.0 / 60.0
    for t in tanks:
        if t[17] and t[14] == 0 and (abs(t[0]) > zx_n or abs(t[1]) > zy_n):
            t[4] -= dmg
            if t[4] <= 0:
                t[4] = 0.0
                t[17] = False
    mw[7] = (zx_n, zy_n)
    mw[8] = fprev + 1


def _degat(mw, t, montant):
    if not t[17] or t[14] > 0:
        return
    t[4] -= montant
    if t[4] <= 0:
        t[4] = 0.0
        t[17] = False


def _explose(mw, m, hit):
    m[6] = False
    if isinstance(hit, list) and len(hit) == 21:
        _degat(mw, hit, 600.0)
    elif hit is not None:
        hit[6] -= 600.0
        hit[8] = False
    for t in mw[4]:
        if t[17] and t is not hit and (t[0] - m[0]) ** 2 + (t[1] - m[1]) ** 2 < 1.0:
            _degat(mw, t, 400.0)
    for sh in mw[1]:
        if sh[8] and sh is not hit and (sh[0] - m[0]) ** 2 + (sh[1] - m[1]) ** 2 < 1.0:
            sh[8] = False


def _micro_depuis(obs, team):
    s, e = obs["self_ship"], obs["enemy_ship"]
    us = [s["x"], s["y"], s["vx"], s["vy"], s["hp"], s["aim"][0], s["aim"][1], 0.0, 0.0,
          s["cd_mg"], s["cd_missile"], s["cd_shield"], s["cd_dash"],
          (s["cd_dash"] - 33) if s["cd_dash"] > 33 else 0, 0.0, 0.0, 0, True, 0, 0.0, 0.0]
    en = [e["x"], e["y"], e["vx"], e["vy"], e["hp"], e["aim"][0], e["aim"][1], 0.0, 0.0,
          e["cd_mg"], e["cd_missile"], e["cd_shield"], e["cd_dash"],
          (e["cd_dash"] - 33) if e["cd_dash"] > 33 else 0, 0.0, 0.0, 0, True, 1, 0.0, 0.0]
    for t, sd in ((us, s), (en, e)):
        sp = math.hypot(t[2], t[3])
        if sp > 1.0:
            t[7], t[8] = t[2] / sp, t[3] / sp
        else:
            t[7], t[8] = t[5], t[6]
        if t[13] > 0:
            t[14] = float(t[13])
        if sd["cd_mg"] > 90:
            em = 120 - sd["cd_mg"]
            t[15] = 29 - em
            t[16] = min(10, 1 + (em + 1) // 3)
    walls = [tuple(w) for w in _micro_walls]
    shields = []
    for sh in obs["shields"]:
        c, s_ = math.cos(sh["ang"]), math.sin(sh["ang"])
        shields.append([sh["x"], sh["y"], 0.75, 0.1, c, s_, float(sh.get("hp", 1500.0)),
                        0 if sh.get("mine", False) else 1, True])
    bullets = [[b["x"], b["y"], b["vx"], b["vy"], 0 if b["mine"] else 1, True] for b in obs["bullets"]]
    missiles = []
    for m in obs["missiles"]:
        cap = math.atan2(m["vy"], m["vx"])
        missiles.append([m["x"], m["y"], cap, 0.0, 0 if m["mine"] else 1, bool(m.get("armed", False)), True,
                         bool(m.get("armed", False))])
    return [walls, shields, bullets, missiles, [us, en], None, None, (obs["zone_half"][0], obs["zone_half"][1]),
            obs["frame"]]

# ------------------ activation + recherche ------------------
_RECH_H = 12          # horizon (frames)
_RECH_CAND = 8        # candidats max


def _chaud(obs):
    s, e = obs["self_ship"], obs["enemy_ship"]
    px, py = s["x"], s["y"]
    ex, ey = e["x"], e["y"]
    d = math.hypot(ex - px, ey - py)
    missile_adv = False
    for m in obs["missiles"]:
        if not m["mine"] and math.hypot(m["x"] - px, m["y"] - py) < 9.0:
            missile_adv = True
            break
    return (missile_adv or s["cd_mg"] > 90 or s["cd_mg"] <= 12
            or (e["cd_mg"] < 100 and d < 7.5) or (e["cd_missile"] < 60 and d < 12.0)
            or (d < 3.2 and e["cd_mg"] < 120))


def _prev_act(mw, e, u):
    obstacles = list(mw[0])
    for sh in mw[1]:
        obstacles.append(tuple(sh[:6]))
    pe, pu = mw[4][e], mw[4][u]
    dx = pu[0] - pe[0]
    dy = pu[1] - pe[1]
    d = math.hypot(dx, dy)
    if d < 1e-6:
        d, dx = 1e-6, 1e-6
    ux, uy = dx / d, dy / d
    tv = d / 17.0
    tx = pu[0] + pu[2] * tv * 0.25 + pu[2] * 0.0
    ty = pu[1] + pu[3] * tv * 0.25 + pu[3] * 0.0
    ax_, ay_ = tx - pe[0], ty - pe[1]
    if d > 5.75:
        rad = 1.0
    elif d < 4.5:
        rad = -1.0
    else:
        rad = 0.0
    cote = 1.0 if (-uy * pe[2] + ux * pe[3]) >= 0.0 else -1.0
    mvx = rad * ux + 0.8 * cote * (-uy)
    mvy = rad * uy + 0.8 * cote * ux
    lm = math.hypot(mvx, mvy)
    if lm < 1e-6:
        mvx, mvy, lm = 0.8 * -uy * cote, 0.8 * ux * cote, 1.0
    verm = libre(pe[0], pe[1], ux, uy, d, obstacles, 0.12) >= d - 1e-6
    mg = pe[9] == 0 and verm and d < 6.5
    mi = (not mg) and pe[10] == 0 and verm and 2.9 < d < 20.0 and (pe[5] * ux + pe[6] * uy) > 0.985
    sh_ = pu[9] >= 112 and pe[11] == 0 and d < 9.0 and verm
    dsh = pu[15] >= 27 and pe[12] == 0 and d < 4.5 and verm
    if mi:
        if (pe[5] * ax_ + pe[6] * ay_) / (math.hypot(ax_, ay_) or 1.0) < 0.985:
            a = ax_, ay_ = ux, uy
    na = math.hypot(ax_, ay_)
    if na < 1e-6:
        ax_, ay_, na = ux, uy, 1.0
    return (mvx / lm, mvy / lm, ax_ / na, ay_ / na, bool(mg), bool(mi), bool(sh_), bool(dsh))


def _mon_futur(mw, i, cap, act0):
    pu, pe = mw[4][i], mw[4][1 - i]
    dx = pe[0] - pu[0]
    dy = pe[1] - pu[1]
    d = math.hypot(dx, dy)
    if d < 1e-6:
        d, dx = 1e-6, 1e-6
    ux, uy = dx / d, dy / d
    obstacles = list(mw[0])
    for sh in mw[1]:
        obstacles.append(tuple(sh[:6]))
    verm = libre(pu[0], pu[1], ux, uy, d, obstacles, 0.12) >= d - 1e-6
    tv = d / 17.0
    tx = pe[0] + pe[2] * tv * 0.4
    ty = pe[1] + pe[3] * tv * 0.4
    ax_, ay_ = tx - pu[0], ty - pu[1]
    na = math.hypot(ax_, ay_)
    if na < 1e-6:
        ax_, ay_, na = ux, uy, 1.0
    mg = bool(act0[4]) and pu[9] == 0 and verm and d < 7.0
    return (cap[0], cap[1], ax_ / na, ay_ / na, mg, False, False, False)


CAP16 = CAPS


def _score(mw, i, H):
    tanks = mw[4]
    pu, pe = tanks[i], tanks[1 - i]
    s = pu[4] - pe[4]
    if not pe[17] and pu[17]:
        s += 1200.0
    if not pu[17] and pe[17]:
        s -= 1200.0
    if not pu[17] and not pe[17]:
        s -= 700.0
    el = mw[8] - 600
    if el < 0:
        el = 0
    elif el > 1800:
        el = 1800
    ech = 1.0 - el / 1800.0
    zx, zy = 13.70 * ech, 7.70 * ech
    if abs(pu[0]) > zx or abs(pu[1]) > zy:
        s -= 35.0
    rc = math.hypot(pu[0], pu[1])
    if rc > 0.5:
        s -= 2.0 * rc / 13.7
    return s


def _cloner(mw):
    return [list(mw[0]), [list(s) for s in mw[1]], [list(b) for b in mw[2]], [list(m) for m in mw[3]],
            [list(t) for t in mw[4]], None, None, mw[7], mw[8]]


def _recherche(mw, i, anchor, H=None, kmax=8):
    if H is None:
        H = _RECH_H
    pu = mw[4][i]
    ann = 0.0
    nv = math.hypot(anchor[0], anchor[1])
    if nv > 1e-6:
        ann = math.atan2(anchor[1] / nv, anchor[0] / nv)
    ks = int(round(ann / (math.pi / 8.0))) % 16
    candidats = [(ks + o) % 16 for o in (0, 1, -1, 2, -2, 3, -3)][:kmax]
    variantes = []
    if anchor[7]:
        variantes.append((ks, False))
    if anchor[6]:
        variantes.append((ks, True))
    actions_cl = []
    infos = []
    for kk in candidats:
        cap = CAP16[kk]
        mult = 1.0
        melhor = (cap[0], cap[1], anchor[2], anchor[3], anchor[4], anchor[5], anchor[6], anchor[7])
        actions_cl.append(melhor)
        infos.append((kk, mult))
    for kk, sh_only in variantes[:max(0, kmax - len(actions_cl))]:
        cap = CAP16[kk]
        if sh_only:
            actions_cl.append((cap[0], cap[1], anchor[2], anchor[3], anchor[4], anchor[5], True, False))
        else:
            actions_cl.append((cap[0], cap[1], anchor[2], anchor[3], anchor[4], anchor[5], False, True))
        infos.append((kk, 2.0))
    meact, best_s = None, -1e18
    blocs = max(1, H // 4)
    t_deb = perf_counter()
    t_lim = t_deb + 0.0028                     # garde-fou budget : retour du meilleur candidat deja evalue
    for ci, a0 in enumerate(actions_cl):
        if not _DET and ci and perf_counter() > t_lim:
            break
        sim = _cloner(mw)
        cap_idx = infos[ci][0]
        cap = CAP16[cap_idx]
        s_tot = 0.0
        for bloc in range(blocs):
            act_moi = a0 if bloc == 0 else _mon_futur(sim, i, cap, a0)
            act_adv = _prev_act(sim, 1 - i, i)
            acts = [None, None]
            acts[i] = act_moi
            acts[1 - i] = act_adv
            for _ in range(4):
                _micro_step(sim, acts)
                if not sim[4][i][17] or not sim[4][1 - i][17]:
                    break
            if not sim[4][i][17] or not sim[4][1 - i][17]:
                break
        s_tot = _score(sim, i, H)
        if ci == 0:
            s_anchor = s_tot
            meact = a0
            best_s = s_tot
        elif s_tot > best_s + (4.0 if ci else 0.0):
            best_s = s_tot
            meact = a0
    return meact


_micro_walls = []
