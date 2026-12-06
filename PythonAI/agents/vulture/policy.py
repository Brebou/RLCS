"""
VULTURE policy — aggressive 3-phase hierarchy (HUNT / BRAWL / ZONE) with a
forecast layer inside a ~5 ms mean decision budget.

Decision pipeline (per decision, worst case ~0.5 ms with the C core):
  0. OBSERVE     pattern stats -> persistent memory keyed by behaviour fingerprint
  1. PERCEIVE    threats (bullet/missile CPA), fire corridor, phase select
  2. FORECAST    enemy run through the SAME C scorer (roles swapped):
                   en_pred     predicted enemy position ~0.35 s ahead (aim lead)
                   en_escape   their best escape direction (crossfire bisector)
                   en_cornered how few of their 24 options are still viable
                 then restrict THEM and position US: bore-line shadow penalty
                 on our candidates when their muzzle lane is live.
  3. WEAPONS     aim solver -> MG gates -> missile branches -> shield branches
  4. MOVEMENT    24-candidate argmax (C core)
  5. DASH        doctrine ladder (ordered, landing-guarded)

Phases:
  HUNT   dist > 8: close hard, chip MG on LOS, break pickets with missiles,
         shepherd their dash-ins, dash reserved for evasion/counter.
  BRAWL  dist <= 8: win the burst exchange — dash in while their gun is down,
         burst, dash out to dodge the reply, counter-dash their dash-ins.
  ZONE   t >= 30 or small zone: HP lead -> fence + out-bleed near center;
         HP behind or t >= 39 -> all-in; outside the zone -> dash-spam re-entry
         (dash invincibility voids zone bleed — verified: Health.Damage).

Pure logic over a plain dict view (adapter in agent.py).  The movement hot
path is delegated to vulture_core.c compiled at import via ctypes; an exact
pure-Python twin runs if compilation is unavailable.

View dict fields (all plain floats):
  frame, t
  me / en          dicts x,y,vx,vy,ax,ay,rot,hp,maxhp,cd_mg,cd_ms,cd_sh,cd_da
  ebullets         list [x,y,vx,vy]  enemy-owned bullets (threaten US)
  mbullets         list [x,y,vx,vy]  our bullets in flight (threaten THEM)
  emissiles        list [x,y,vx,vy]  enemy-owned missiles
  mmissiles        list [x,y,vx,vy]  our missiles in flight
  obb              list [cx,cy,hx,hy,cos,sin,type] type: 0 wall, 1 enemy shield,
                   2 own shield (from OUR perspective; swapped for the forecast)
  zhx, zhy         safe-zone half-size (full arena = 13.7 x 7.7)
Returns action tuple: (mvx, mvy, aimx, aimy, mg, missile, shield, dash).
"""


import math
import json
import os
import subprocess
import ctypes

AGENT_DIR = os.path.dirname(os.path.abspath(__file__))

# ---- engine-true constants -------------------------------------------------
ARENA_HX, ARENA_HY = 13.70, 7.70
HULL = 0.419
SPEED = 7.0
BULLET_SPEED = 17.0
MISSILE_SPEED = 9.0
DASH_SPEED = 25.0
DASH_T = 0.15                     # 9 frames FULL invincibility (Health.Damage obeys it)
DASH_CD = 0.7
DASH_DIST = DASH_SPEED * DASH_T   # ~3.75 u
ZONE_START, ZONE_END = 10.0, 40.0
ZONE_DPS = 50.0

WEAVE_PERIOD = 13                 # decisions between weave-sign flips (~0.87 s)

NDIR = 24
CANDS = [(math.cos(2 * math.pi * i / NDIR), math.sin(2 * math.pi * i / NDIR))
         for i in range(NDIR)]
CANDS_ARR = (ctypes.c_float * (NDIR * 2))(*[v for p in CANDS for v in p])
TS = (0.0, 0.12, 0.25, 0.45, 0.70)


# ---------------------------------------------------------------------------
# C core (exact parity with the python twin below)
# ---------------------------------------------------------------------------
def _build_and_load():
    so = os.path.join(AGENT_DIR, "vulture_core.so")
    if not os.path.exists(so):
        so = os.path.join(os.pathsep and "/tmp", "vulture_core_build.so")
    lib = ctypes.CDLL(so)
    lib.vc_score.argtypes = [
        ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float,
        ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float,
        ctypes.c_float, ctypes.c_float, ctypes.c_float,
        ctypes.POINTER(ctypes.c_float), ctypes.c_int,
        ctypes.POINTER(ctypes.c_float), ctypes.c_int,
        ctypes.POINTER(ctypes.c_float), ctypes.c_int,
        ctypes.c_float, ctypes.c_float, ctypes.c_int, ctypes.c_float, ctypes.c_float,
        ctypes.c_float, ctypes.c_float,
        ctypes.POINTER(ctypes.c_float), ctypes.c_int,
        ctypes.POINTER(ctypes.c_float)]
    lib.vc_score.restype = ctypes.c_int
    return lib


def _ensure_lib():
    global _LIB
    if _LIB is not None:
        return True
    if os.environ.get("VULTURE_NO_C"):
        return False
    try:
        so = os.path.join(AGENT_DIR, "vulture_core.so")
        if not os.path.exists(so):
            import tempfile
            so = os.path.join(tempfile.gettempdir(), "vulture_core_build.so")
            subprocess.run(["cc", "-O2", "-fPIC", "-shared", "-o", so,
                            os.path.join(AGENT_DIR, "vulture_core.c")],
                           check=True, timeout=20, capture_output=True)
        _LIB = _build_and_load()
        return True
    except Exception:
        _LIB = None
        return False


_LIB = None
HAVE_C = _ensure_lib()


def _farr(rows, stride):
    flat = []
    for r in rows:
        flat.extend(r[:stride])
    return (ctypes.c_float * max(1, len(flat)))(*flat)


def score(me, en, en_cmg, en_hp_frac, bullets, missiles, obb, zhx, zhy,
          zone_active, weave_sign, weave_w, approach_w, center_w):
    """Movement scores for the NDIR candidate directions."""
    mex, mey, enx, eny = me["x"], me["y"], en["x"], en["y"]
    dl = math.hypot(enx - mex, eny - mey) or 1.0
    ux, uy = (enx - mex) / dl, (eny - mey) / dl
    if HAVE_C:
        out = (ctypes.c_float * NDIR)()
        _LIB.vc_score(
            mex, mey, 0.0, 0.0, enx, eny, en_cmg, 0.0,
            float(weave_sign), float(weave_w), float(approach_w),
            _farr(bullets, 4), len(bullets),
            _farr(missiles, 4), len(missiles),
            _farr(obb, 7), len(obb),
            float(zhx), float(zhy), 1 if zone_active else 0, 150.0, float(center_w),
            float(en_hp_frac), float(me["hp"] / max(me.get("maxhp", 1000.0), 1.0)),
            CANDS_ARR, NDIR, out)
        return list(out)
    return _py_score(mex, mey, enx, eny, en_cmg, en_hp_frac, bullets, missiles,
                     obb, zhx, zhy, zone_active, weave_sign, weave_w,
                     approach_w, center_w)


def _py_obb_over(px, py, cx, cy, hx, hy, ca, sa):
    dx, dy = px - cx, py - cy
    lx = dx * ca + dy * sa
    ly = -dx * sa + dy * ca
    ox = abs(lx) - hx
    oy = abs(ly) - hy
    return ox if ox > oy else oy


def _wall_gap(x, y, o):
    """Distance from a point to a wall rect (obb row)."""
    dx, dy = x - o[0], y - o[1]
    qx = max(abs(dx * o[4] + dy * o[5]) - o[2], 0.0)
    qy = max(abs(-dx * o[5] + dy * o[4]) - o[3], 0.0)
    return math.hypot(qx, qy)


def _wall_pin(enx, eny, mex, mey, obb):
    """Wall-pin launcher: an enemy hugging a wall we can level with is
    catchable THROUGH the wall — the warhead detonates on wall contact at
    the enemy's projection, and the radius-1.0 blast (plus the picket
    kill) crosses to their side.  Returns (aim point, contact offset) or
    None.  The contact must sit > 2.0 u from us: never eat our own blast
    to pin someone."""
    best = None
    for o in obb:
        if o[6] != 0 or _wall_gap(enx, eny, o) > 0.9:
            continue
        dxw, dyw = enx - o[0], eny - o[1]
        lx = dxw * o[4] + dyw * o[5]
        ly = -dxw * o[5] + dyw * o[4]
        lx = math.copysign(min(abs(lx), o[2]), lx)
        ly = math.copysign(min(abs(ly), o[3]), ly)
        cx = lx * o[4] - ly * o[5] + o[0]
        cy = lx * o[5] + ly * o[4] + o[1]
        cd = math.hypot(cx - mex, cy - mey)
        if cd > 2.0 and (best is None or cd < best[2]):
            best = (cx, cy, cd)
    return best


def corridor_blocked(ax, ay, bx, by, obb, thick=0.30):
    # WALLS ONLY.  The last lane sample lands ~0.37-0.5 u short of the
    # enemy center at knife-mid range, inside hull+thick - counting the
    # enemy hull (type 1) as a blocker meant the fan read "blocked" by
    # the very tank it was aimed at: traced stonewall 978828453 t=27.2-
    # 37.9, gun ready, aim 0.99, lead +240, mg0 for 15 s straight (we
    # ate the whole fight with a loaded gun).  The hull is the TARGET;
    # a standing own-fence (type 2) still mutes and stays a blocker.
    for k in range(1, 9):
        t = k / 9.0
        px, py = ax + (bx - ax) * t, ay + (by - ay) * t
        for o in obb:
            if o[6] != 0.0:
                continue
            if _py_obb_over(px, py, o[0], o[1], o[2], o[3], o[4], o[5]) < thick:
                return True
    return False


# synthetic border slabs: the engine's invisible border walls (inner face
# +/-13.70 / +/-7.70, thickness 0.1, RandomMapGenerator) are NOT in the
# view's wall list, so wall-corridor analysis must add them by hand
# (traced rush 285080862: the warhead x wall bail never saw the top border
# and a 400 blast landed on a pinned tank at y=7.3, gap 0.4)
BORDER_SLABS = [
    [-13.75, 0.0, 0.05, 7.75, 1.0, 0.0, 0.0],
    [13.75, 0.0, 0.05, 7.75, 1.0, 0.0, 0.0],
    [0.0, -7.75, 13.75, 0.05, 1.0, 0.0, 0.0],
    [0.0, 7.75, 13.75, 0.05, 1.0, 0.0, 0.0],
]


def _landing_bad(lx, ly, en, my_mg_ready, dist, desperate, kill, zhx, zhy,
                 zone_active, obb, mex=0.0, mey=0.0, lead=0.0, t=99.0,
                 pinned=False):
    import os as _os5
    _dbg = bool(_os5.environ.get("DASHDBG"))
    # border rule tightened for non-desperate landings (12.8/7.30 sat exactly
    # on the C term's flat strip: a dash legally parked us at y=7.3 where the
    # corral death happened; desperate/keep keeps the old generous bounds)
    lim_x, lim_y = (12.8, 7.30) if (desperate or kill) else (12.35, 7.00)
    if abs(lx) > lim_x or abs(ly) > lim_y:
        if _dbg:
            print(f"LANDINGBAD border {lx:.1f},{ly:.1f}", flush=True)
        return True
    if zone_active and not (desperate or kill) and \
            (abs(lx) > zhx - 0.3 or abs(ly) > zhy - 0.3):
        # a landing past the margin is only a crime when it moves us
        # FARTHER outside: bounces that claw ground back toward the
        # interior (band bail-outs, bleed re-entry) must stay live — at
        # late zone sizes every dash travels ~3.75 u and the zone is
        # smaller than one dash, so the old hard veto froze the whole
        # dash ladder shut exactly when knife barrages needed it most
        # — AND when the landing exits a live unblockable band: standing
        # in their fresh fan's kill band on a cold gun is a signed 460
        # (traced farmer 285080862 t=33.2: dash ready, every landing
        # vetoed — inside 1.6 = band rule, outside zhx=2.5 = margin rule
        # — we stood and ate it).  0.7 s of outside bleed (~35) < any fan.
        c_now = max(abs(mex) / max(zhx - 0.3, 0.1), abs(mey) / max(zhy - 0.3, 0.1))
        c_land = max(abs(lx) / max(zhx - 0.3, 0.1), abs(ly) / max(zhy - 0.3, 0.1))
        d_now = math.hypot(mex - en["x"], mey - en["y"])
        # ledger gate: a band exit that leaves the zone is only a bargain
        # when we're not protecting a lead in the late funnel — there the
        # interior IS the bank (traced farmer 285080862 side L: +155 at
        # t=35, the exit re-opened the knife and the re-close donated 420;
        # holding the ring wins the post-40 race with the lead intact)
        band_exit = (en["cd_mg"] < 0.55 and d_now < 1.9 and
                     not my_mg_ready and
                     (lead <= 0.0 or t < ZONE_END - 8.0))
        # knife-bail: their fan live at knife range (d<2.6).  Here the
        # margin rule and the muzzle-band rule form a pincer that freezes
        # the whole ladder exactly at the i-frame tick: outward landings
        # trip the margin, inward landings overshoot to ld>=1.39 and trip
        # the band's ld<1.2 exemption (traced harasser 871110164 t=33.20:
        # branch=preempt chosen, da=0 - all 24 landings vetoed - we stood
        # in the band and ate 240 at t=33.40).  CRITICAL second half: the
        # bail must NOT require our gun ready - the moment we commit the
        # fan (mg=1) my_mg_ready flips and every exit closes again, so the
        # point-blank reply lands on an immobile hull (traced 871110164
        # t=33.93: fan fired at d=2.28, dash READY, all landings vetoed,
        # their answer at d=0.47 -240 at t=34.00).  A margin exit here
        # costs ~0.7 s of edge bleed (~3-10) against a 240 fan; late
        # funnel (t>=34) keeps the old hold-the-ring doctrine at MID
        # range - there an exit re-opens the knife and the re-close
        # donates (traced farmer 285080862 t=35).  At POINT-BLANK
        # (d<1.3) the funnel hold is a lie: standing is a signed
        # 120-240 per volley cycle (traced harasser 871110164 t=35.53:
        # bounce + post-fan both selected, both margin-vetoed, 540-in
        # over 0.4 s while ahead +78) while an exit at d<1.3 is a FULL
        # disengage - their re-close takes ~0.6-0.9 s against our 2.0 s
        # reload, so the window is ours.  Distance-gated, not time-gated.
        knife_bail = (not os.environ.get("VULTURE_NO_KB") and
                      en["cd_mg"] < 0.55 and
                      (d_now < 1.3 or
                       (d_now < 2.6 and t < ZONE_END - 6.0)))
        # PINNED LIFT (traced rush 853163186 R t=34.4): when the hull is
        # wedged in a slab pocket the max-ratio rule vetoes EVERY landing
        # (deep outside a tiny zone, any 3.75 u jump reads 'farther
        # out') - but the pinned hull bleeds 50/s to geometry while the
        # zone shrinks onto it.  Freeing the legs dominates zone
        # bookkeeping; border/obb/corner/band rules below stay armed.
        if c_land > c_now + 0.02 and not (band_exit or knife_bail or pinned):
            if _dbg:
                print(f"LANDINGBAD zone {lx:.1f},{ly:.1f}", flush=True)
            return True
    for o in obb:
        if _py_obb_over(lx, ly, o[0], o[1], o[2], o[3], o[4], o[5]) < 0.45:
            if _dbg:
                print(f"LANDINGBAD obb{int(o[6])} o={o[0]:.1f},{o[1]:.1f}-"
                      f"{o[2]:.1f},{o[3]:.1f} land={lx:.1f},{ly:.1f}", flush=True)
            return True
    # corner prison: a predictable landing in a border-side pocket with the
    # fight live is how vultures get fenced in (they know where the dash
    # goes: burst + fence + missiles meet us there).  Desperation lifts it:
    # nothing left to protect.
    if not desperate and not kill and dist < 6.0 and \
            (abs(lx) > 10.5 or abs(ly) > 6.8) and abs(lx) + abs(ly) > 15.0:
        if _dbg:
            print(f"LANDINGBAD corner {lx:.1f},{ly:.1f}", flush=True)
        return True
    ld = math.hypot(lx - en["x"], ly - en["y"])
    # muzzle-band rule: a dash lands 0.15 s after it telegraphs, and any
    # landing inside their unblockable band (< ~1.6) with a live fan is a
    # signed negative trade — unless our own fan fires in the same edge
    # (simultaneous burst = even trade at worst, winning when we strike
    # first).  The bounce branch (dist<1.05) uses this exception by design.
    if not desperate and en["cd_mg"] < 0.55 and ld < 1.6:
        bad = not (kill or (my_mg_ready and ld < 1.2))
        if _dbg and bad:
            print(f"LANDINGBAD band ld={ld:.1f} en_cmg={en['cd_mg']:.2f}",
                  flush=True)
        return bad
    return False


def _py_score(mex, mey, enx, eny, en_cmg, en_hp_frac, bullets, missiles,
              obb, zhx, zhy, zone_active, weave_sign, weave_w, approach_w,
              center_w):
    dl = math.hypot(enx - mex, eny - mey) or 1.0
    ux, uy = (enx - mex) / dl, (eny - mey) / dl
    out = []
    weave_w = float(weave_w)
    approach_w = float(approach_w)
    for (cx, cy) in CANDS:
        s = 0.0
        for t in TS:
            tw = 1.0 + t
            px, py = mex + cx * SPEED * t, mey + cy * SPEED * t
            for o in obb:
                ov = _py_obb_over(px, py, o[0], o[1], o[2], o[3], o[4], o[5])
                if ov < 0.45:
                    w = 800.0 if o[6] == 0 else (500.0 if o[6] == 1 else 140.0)
                    s -= w * tw * min(0.45 - ov, 2.0)
            if zone_active:
                ox = abs(px) - (zhx - 0.5)
                oy = abs(py) - (zhy - 0.5)
                if ox > 0:
                    s -= ox * 150.0 * tw
                if oy > 0:
                    s -= oy * 150.0 * tw
        fx, fy = mex + cx * SPEED * 0.7, mey + cy * SPEED * 0.7
        if abs(fx) > 12.8:
            s -= (abs(fx) - 12.8) * 600.0
        if abs(fy) > 7.30:
            s -= (abs(fy) - 7.30) * 600.0
        for b in bullets:
            rx, ry = b[0] - mex, b[1] - mey
            wx, wy = b[2] - cx * SPEED, b[3] - cy * SPEED
            w2 = wx * wx + wy * wy
            if w2 < 0.25:
                continue
            ts = -(rx * wx + ry * wy) / w2
            ts = min(max(ts, 0.0), 0.70)
            d = math.hypot(rx + wx * ts, ry + wy * ts)
            if d < 1.05:
                s -= (1.05 - d) * (1.30 - ts) * 95.0
        for b in missiles:
            rx, ry = b[0] - mex, b[1] - mey
            wx, wy = b[2] - cx * SPEED, b[3] - cy * SPEED
            w2 = wx * wx + wy * wy
            if w2 < 0.25:
                continue
            ts = -(rx * wx + ry * wy) / w2
            ts = min(max(ts, 0.0), 0.90)
            d = math.hypot(rx + wx * ts, ry + wy * ts)
            if d < 1.50:
                s -= (1.50 - d) * (1.30 - ts) * 130.0
        px, py = mex + cx * SPEED * 0.25, mey + cy * SPEED * 0.25
        dex = math.hypot(px - enx, py - eny)
        if dex < 0.90:
            s -= 600.0
        elif en_cmg < 0.55:
            if dex < 1.70:
                s -= (1.70 - dex) * 240.0
        else:
            gain = 2.20 - dex
            if gain > 0.0:
                s += gain * (80.0 + 120.0 * (1.0 - en_hp_frac))
        s += (cx * ux + cy * uy) * approach_w
        s += (cx * uy - cy * ux) * weave_sign * weave_w
        if center_w != 0.0:
            ex, ey = mex + cx * SPEED * 0.7, mey + cy * SPEED * 0.7
            s -= math.hypot(ex, ey) * center_w
        blocked_all = blocked_hard = False
        for k in range(1, 9):
            tt = k / 9.0
            qx, qy = mex + (enx - mex) * tt, mey + (eny - mey) * tt
            for o in obb:
                if o[6] > 1.5:
                    continue
                if _py_obb_over(qx, qy, o[0], o[1], o[2], o[3], o[4], o[5]) < 0.05:
                    blocked_all = True
                    if o[6] < 0.5:
                        blocked_hard = True
        if blocked_all:
            s -= 45.0
        if blocked_hard:
            s -= 30.0
        out.append(s)
    return out


# ---------------------------------------------------------------------------
# The brain
# ---------------------------------------------------------------------------

# ======================================================================
# X2: forward-model rollout overlay (vulture_fm.so)
# ---------------------------------------------------------------------
# A source-faithful float64 simulator of the engine (see vulture_fm.c,
# fidelity-gated at <0.09u over 1s horizons on 6 recorded matches).  Each
# decision, the 24 candidate directions are rolled out ~1s against an
# ensemble of open-loop enemy policies (drift / orbit x2 / retreat, all
# fanning + missiling on cooldown); the worst-case HP loss per direction
# is priced into the vc_score movement scores.  This upgrades the CPA
# heuristics with TRUE projectile simulation: guided warheads steering on
# our aim, fan interleaving, shield blocks, wall detonations, dash i-frames.
# Budget: 0.98us/frame measured -> 24 dirs x 4 policies x 60 frames ~ 5.6ms
# per call; gated to threat positions and every other decision (~1ms mean).
# Env: VULTURE_FM=0 disables; VULTURE_FM_W scales the blend weight.
# ======================================================================

# X2 verdict (evidence-gated, same doctrine as memory): the FM overlay is a
# wash on the full population - fresh-seed RR 78/80 (on) vs 79/80 (off),
# standing RR 119/120 (on, blend 0.5) vs 120/120 (off) - despite winning its
# targeted A/B panel 36/36 vs 34/36 (harasser/joker 285080862 warhead-knife
# saves).  Knife windows are tuned too tight for ensemble-mispriced
# perturbations; default OFF, knob-only (VULTURE_FM=1), until X3 (RHEA over
# the same FM) can price windows with a matched opponent model.
_FM_ON = os.environ.get("VULTURE_FM", "0") == "1"
_FM_LIB = None


class _FMTankC(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double),
                ("vx", ctypes.c_double), ("vy", ctypes.c_double),
                ("ax", ctypes.c_double), ("ay", ctypes.c_double),
                ("lmx", ctypes.c_double), ("lmy", ctypes.c_double),
                ("hp", ctypes.c_double),
                ("cd_mg", ctypes.c_int), ("cd_ms", ctypes.c_int),
                ("cd_sh", ctypes.c_int), ("cd_da", ctypes.c_int),
                ("dash_t", ctypes.c_int),
                ("pdvx", ctypes.c_double), ("pdvy", ctypes.c_double),
                ("burst_next", ctypes.c_int), ("burst_left", ctypes.c_int),
                ("burst_age", ctypes.c_int), ("dead", ctypes.c_int)]


class _FMBulletC(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double),
                ("vx", ctypes.c_double), ("vy", ctypes.c_double),
                ("owner", ctypes.c_int), ("alive", ctypes.c_int),
                ("life", ctypes.c_int), ("dying", ctypes.c_int)]


class _FMMissileC(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double),
                ("vx", ctypes.c_double), ("vy", ctypes.c_double),
                ("rot", ctypes.c_double),
                ("owner", ctypes.c_int), ("alive", ctypes.c_int),
                ("life", ctypes.c_int), ("dying", ctypes.c_int),
                ("travelled", ctypes.c_double),
                ("armed", ctypes.c_int), ("fizzled", ctypes.c_int),
                ("prev_tanks", ctypes.c_uint), ("prev_shields", ctypes.c_uint)]


class _FMShieldC(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double),
                ("rot", ctypes.c_double), ("hp", ctypes.c_double),
                ("owner", ctypes.c_int), ("alive", ctypes.c_int),
                ("life", ctypes.c_int), ("dying", ctypes.c_int)]


class _FMWallC(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double),
                ("hx", ctypes.c_double), ("hy", ctypes.c_double),
                ("c", ctypes.c_double), ("s", ctypes.c_double)]


class _FMStateC(ctypes.Structure):
    _fields_ = [("tank", _FMTankC * 2),
                ("b", _FMBulletC * 128), ("nb", ctypes.c_int),
                ("m", _FMMissileC * 32), ("nm", ctypes.c_int),
                ("sh", _FMShieldC * 16), ("nsh", ctypes.c_int),
                ("w", _FMWallC * 32), ("nw", ctypes.c_int),
                ("frame", ctypes.c_int),
                ("zx", ctypes.c_double), ("zy", ctypes.c_double),
                ("over", ctypes.c_int), ("winner", ctypes.c_int)]


def _fm_lib():
    global _FM_LIB
    if _FM_LIB is None:
        # build-from-source fallback (submission robustness): the .so is
        # platform-specific - on a machine without a matching binary (or
        # without one at all), compile vulture_fm.c once, exactly like
        # vulture_core does. Without this, a tournament host with a
        # different OS silently degrades Middle to FM-less Vulture.
        so = os.path.join(AGENT_DIR, "vulture_fm.so")
        if not os.path.exists(so) and not os.environ.get("VULTURE_NO_C"):
            try:
                import subprocess
                import tempfile
                out = so
                try:
                    with open(out, "wb") as _t:
                        pass          # probe writability of AGENT_DIR
                    os.remove(out)
                except Exception:
                    out = os.path.join(tempfile.gettempdir(),
                                       "vulture_fm_build.so")
                subprocess.run(["cc", "-O3", "-fPIC", "-shared", "-o", out,
                                os.path.join(AGENT_DIR, "vulture_fm.c")],
                               check=True, timeout=30, capture_output=True)
            except Exception:
                pass
        lib = ctypes.CDLL(so)
        lib.fm_plan.argtypes = [ctypes.POINTER(_FMStateC), ctypes.c_int,
                                ctypes.POINTER(ctypes.c_int), ctypes.c_int,
                                ctypes.c_int, ctypes.c_double, ctypes.c_double,
                                ctypes.POINTER(ctypes.c_double)]
        lib.fm_plan_dash.argtypes = lib.fm_plan.argtypes
        lib.fm_reset.argtypes = [ctypes.POINTER(_FMStateC)]
        lib.fm_set_walls.argtypes = [ctypes.POINTER(_FMStateC),
                                     ctypes.POINTER(ctypes.c_double), ctypes.c_int]
        _FM_LIB = lib
    return _FM_LIB


def _fm_fill_tank(t, s, owner, v):
    """s: ship dict -> FM tank struct (owner 0 = self, 1 = enemy)."""
    if s is None:
        t.dead = 1
        return
    t.x, t.y = s["x"], s["y"]
    t.vx, t.vy = s["vx"], s["vy"]
    ax, ay = s["ax"], s["ay"]
    n = math.hypot(ax, ay)
    if n > 1e-9:
        t.ax, t.ay = ax / n, ay / n
    else:
        t.ax, t.ay = (1.0, 0.0) if owner == 0 else (-1.0, 0.0)
    sp = math.hypot(s["vx"], s["vy"])
    if sp > 10.0:                      # dashing: LastMovingDirection ~ velocity
        t.lmx, t.lmy = s["vx"] / sp, s["vy"] / sp
    else:
        t.lmx, t.lmy = math.cos(s.get("rot", 0.0)), math.sin(s.get("rot", 0.0))
    t.hp = s["hp"]
    t.cd_mg = int(round(s["cd_mg"] * 60))
    t.cd_ms = int(round(s["cd_ms"] * 60))
    t.cd_sh = int(round(s["cd_sh"] * 60))
    t.cd_da = int(round(s["cd_da"] * 60))
    # dashing while frames_since_dash < 9; cd_da = 42 - frames_since_dash
    t.dash_t = max(0, t.cd_da - 33)
    t.pdvx, t.pdvy = t.lmx * 7.0, t.lmy * 7.0
    # MG burst reconstruction: burst lasts 30 frames, cd 120; bullet i at 3i
    if 90 < t.cd_mg < 120:
        age = 120 - t.cd_mg
        spawned = sum(1 for i in range(10) if max(1, 3 * i) <= age)
        t.burst_next, t.burst_left, t.burst_age = spawned, 10 - spawned, age
    else:
        t.burst_next, t.burst_left, t.burst_age = 0, 0, 0


def _fm_state(v, seen):
    """view -> FMState (owner 0 = self). seen: {(x,y)->first frame} for shield age."""
    lib = _fm_lib()
    st = _FMStateC()
    lib.fm_reset(ctypes.byref(st))
    me, en = v["me"], v["en"]
    _fm_fill_tank(st.tank[0], me, 0, v)
    _fm_fill_tank(st.tank[1], en, 1, v)
    frame = int(v["frame"])
    nb = 0
    for row in v.get("mbullets", ()):
        b = st.b[nb]; b.x, b.y, b.vx, b.vy = row[0], row[1], row[2], row[3]
        b.owner, b.alive, b.life = 0, 1, 600; nb += 1
    for row in v.get("ebullets", ()):
        b = st.b[nb]; b.x, b.y, b.vx, b.vy = row[0], row[1], row[2], row[3]
        b.owner, b.alive, b.life = 1, 1, 600; nb += 1
    st.nb = nb
    nm = 0
    for own, key in ((0, "mmissiles"), (1, "emissiles")):
        for row in v.get(key, ()):
            m = st.m[nm]
            m.x, m.y, m.vx, m.vy = row[0], row[1], row[2], row[3]
            m.rot = math.atan2(m.vy, m.vx) if (m.vx or m.vy) else 0.0
            m.owner, m.alive, m.life = own, 1, 300
            # armed truth (engine-read Missile.cs): a round arms only after
            # 1.0 u travelled; an UNARMED round that touches anything
            # (hull, wall, fence) FIZZLES for zero damage - every defense
            # spent on one is a spend against a dud.  Rows without the
            # flag (legacy bridges) keep the old armed assumption.
            m.armed = int(row[4]) if len(row) > 4 else 1
            m.travelled = 2.0 if m.armed else 0.0
            nm += 1
    st.nm = nm
    nsh = 0
    for row in v.get("obb", ()):
        if row[6] == 0.0:
            continue
        k = st.sh[nsh]
        k.x, k.y = row[0], row[1]
        k.rot = math.atan2(row[5], row[4])
        k.owner = 0 if row[6] == 2.0 else 1
        k.hp = 1500.0
        key = (round(k.x, 1), round(k.y, 1))
        if key not in seen:
            seen[key] = frame
        k.life = max(30, 600 - (frame - seen[key]))
        k.alive = 1
        nsh += 1
    st.nsh = nsh
    walls = [r for r in v.get("obb", ()) if r[6] == 0.0]
    flat = []
    for r in walls:
        flat.extend([r[0], r[1], r[2], r[3], math.atan2(r[5], r[4])])
    arr = (ctypes.c_double * max(1, len(flat))) (*flat) if flat else None
    if arr is not None:
        lib.fm_set_walls(ctypes.byref(st), arr, len(walls))
    st.frame = frame
    return st


_FM_KINDS = (ctypes.c_int * 4)(0, 1, 2, 3)   # drift, orbit+, orbit-, approach
_FM_KINDS_WINDOW = (ctypes.c_int * 1)(4)     # X3a: matched window-timer


def _nearest_cand(x, y):
    """Index of the 24-direction candidate closest to a unit vector."""
    if x == 0.0 and y == 0.0:
        return 0
    i = int(round(math.atan2(y, x) / (2.0 * math.pi / 24.0))) % 24
    return i


def fm_overlay(v, seen, frames=60, w_dmg=1.0, w_zone=0.0, kinds=None,
               dash0=False):
    """Worst-case HP loss per candidate direction (24), from rollouts.
    dash0=True: the candidate dashes along its own direction at frame 0
    (X3c dash pricing - compare against the same direction without dash)."""
    st = _fm_state(v, seen)
    out = (ctypes.c_double * 24)()
    fn = _fm_lib().fm_plan_dash if dash0 else _fm_lib().fm_plan
    if kinds is None:
        fn(ctypes.byref(st), 0, _FM_KINDS, 4, frames,
           w_dmg, w_zone, out)
    else:
        ka = (ctypes.c_int * len(kinds))(*kinds)
        fn(ctypes.byref(st), 0, ka, len(kinds), frames,
           w_dmg, w_zone, out)
    return list(out)


class Vulture:
    """One instance per agent process. Persistent memory in a JSON file."""

    MEM_NAME = "vulture_memory.json"

    def __init__(self, mem_path=None, fm=None, fm_dash_base=None):
        # per-instance FM switches (round 5): the module-level _FM_ON bound
        # the planner to process-global env, which contaminated any bot
        # constructed after a FM-forced one in the same worker. Vulture the
        # apex keeps the env default (OFF); Middle (the synthesis flagship)
        # constructs with fm=True - the planner is its structural edge.
        self.fm_on = (os.environ.get("VULTURE_FM", "0") == "1"
                      if fm is None else bool(fm))
        self.fm_dash_base = (os.environ.get("VULTURE_FM_DASH_BASE", "0") == "1"
                             if fm_dash_base is None else bool(fm_dash_base))
        self.mem_path = mem_path or os.environ.get(
            "VULTURE_MEM", os.path.join(AGENT_DIR, self.MEM_NAME))
        self.mem = {}
        self._load_mem()
        self.reset_match()

    # ---------------- match lifecycle ----------------
    def reset_match(self):
        self.fp_key = None                      # fixed at decision n=40
        self.pt = {
            "n": 0, "en_dashes": 0, "dash_dists": [],
            "en_mg_t": [], "en_sh": 0, "en_ms": 0,
            "my_mg_t": [], "dodge_acc": 0.0, "dodge_n": 0,
            "en_cmg_prev": 2.0, "en_csh_prev": 10.0, "en_cms_prev": 6.0,
            "closing_sum": 0.0, "d_hist": [],
            "en_mg_my_cd": [],      # X3a: our cd_mg at each of their fires
        }
        self.weave_sign = 1.0
        self.weave_age = 0
        self._lcg = 0
        self._fm_seen = {}          # shield (x,y) -> first frame seen (FM age)
        self._fm_pen = None         # X3c: cached base rollout costs (24)
        self._fm_dash = None        # X3c: cached frame-0-dash rollout costs
        self.last_mg_t = -9.0
        self.cf_until = -9.0        # crossfire window after a kill-shot missile
        self._ms_hold_until = 0.0   # death-spiral dash-hold latch
        self.mg_align = 0.90        # dynamic MG bore-alignment gate
        self._last_frame = -1       # for new-match detection
        self._en_ms_ever = False    # have we ever seen their missile tube cycle?
        self._en_ms_load_t0 = None  # loaded-tube patience cap start tick
        self._en_ready_t = None     # tick their gun first read ready
        self._ms_last_h = None      # nearest warhead heading (curvature est)
        self._pin_n = 0             # consecutive null-displacement decisions
        self._pin_dir = (1.0, 0.0)  # last commanded (blocked) direction
        self._pin_pos = None        # position at last decision
        self._pin_cmd = (0.0, 0.0)  # command whose displacement we judge
        self._msd_lock = False      # shoot-down stream lock (burst in flight)
        self._pes_dir = None        # armed pin-escape direction (arming walk done)
        self._brh_t0 = None         # bleed-race hold start tick (time cap)

    # ---------------- persistent memory ----------------
    def _load_mem(self):
        if os.environ.get("VULTURE_NO_MEM"):   # bench kill-switch
            self.mem = {}
            return
        for p in (self.mem_path, "/tmp/" + self.MEM_NAME):
            try:
                with open(p) as f:
                    self.mem = json.load(f)
                return
            except Exception:
                continue

    def _save_mem(self):
        if os.environ.get("VULTURE_NO_MEM"):
            return
        blob = json.dumps(self.mem)
        for p in (self.mem_path, "/tmp/" + self.MEM_NAME):
            try:
                with open(p, "w") as f:
                    f.write(blob)
                return
            except Exception:
                continue

    @staticmethod
    def _bucket(x, cut):
        return 0 if x < cut * 0.5 else (1 if x < cut else 2)

    def _fingerprint(self):
        p = self.pt
        n = max(p["n"], 1)
        return "%d%d%d%d" % (
            self._bucket(p["en_dashes"] / n * 15, 1.0),
            self._bucket(p["en_sh"] / n * 15, 1.5),
            self._bucket(p["en_ms"] / n * 15, 0.6),
            self._bucket(p["closing_sum"] / n, 0.4),
        )

    def observe(self, v):
        p = self.pt
        me = v["me"] if "me" in v else v["self"]
        en = v["en"] if "en" in v else v["enemy"]
        if me is None or en is None:
            return
        t = v["t"]
        n = p["n"]
        p["n"] += 1

        dx, dy = en["x"] - me["x"], en["y"] - me["y"]
        d = math.hypot(dx, dy) or 1.0
        ux, uy = dx / d, dy / d
        closing = en["vx"] * ux + en["vy"] * uy
        espeed = math.hypot(en["vx"], en["vy"])
        if espeed > 12.0 and closing > 3.0:
            p["en_dashes"] += 1
            p["dash_dists"].append(d)
        p["closing_sum"] += closing

        if p["en_cmg_prev"] < 1.9 and en["cd_mg"] > 1.9:
            p["en_mg_t"].append(t)
            # X3a archetype feature: OUR reload state at their fire moment.
            # A window-timer fans only while our gun spends (harasser/joker
            # identity); a spammer fans on cooldown regardless.
            p["en_mg_my_cd"].append(me["cd_mg"])
        if p["en_csh_prev"] < 1.8 and en["cd_sh"] > 1.8:
            # Shield COOLDOWN is 2.0 s (ShieldAbility.cs) - the old 9.5 gate
            # could never fire, so fence-cracker's en_sh stayed 0 forever.
            p["en_sh"] += 1
        if p["en_cms_prev"] < 5.5 and en["cd_ms"] > 5.5:
            p["en_ms"] += 1
        p["en_cmg_prev"] = en["cd_mg"]
        p["en_csh_prev"] = en["cd_sh"]
        p["en_cms_prev"] = en["cd_ms"]

        # dodge tracker: their lateral movement right after WE fire
        if p["my_mg_t"] and 0.0 < t - p["my_mg_t"][-1] < 0.55 and espeed > 3.0:
            cr = ux * (en["vy"] / espeed) - uy * (en["vx"] / espeed)
            p["dodge_acc"] += cr / (t - p["my_mg_t"][-1] + 0.05)
            p["dodge_n"] += 1

        if n == 40:
            fp = self._fingerprint()
            self.fp_key = fp
            if fp not in self.mem:
                self.mem[fp] = {"n": 0, "dodge_bias": 0.0, "lead_f": 1.0,
                                "burst_period": 0.0, "dash_in_dist": 0.0,
                                "wins": 0, "losses": 0}
        if v.get("outcome", "Ongoing") != "Ongoing":
            self._finalize(v["outcome"])

    def _finalize(self, outcome):
        if self.fp_key is None:
            self.fp_key = self._fingerprint()
        m = self.mem.setdefault(self.fp_key, {
            "n": 0, "dodge_bias": 0.0, "lead_f": 1.0, "burst_period": 0.0,
            "dash_in_dist": 0.0, "wins": 0, "losses": 0})
        p = self.pt
        m["n"] += 1
        if outcome == "Win":
            m["wins"] += 1
        elif outcome == "Loss":
            m["losses"] += 1
        a = 0.30
        if p["dodge_n"] >= 3:
            db = max(-1.0, min(1.0, p["dodge_acc"] / p["dodge_n"]))
            m["dodge_bias"] = (1 - a) * m["dodge_bias"] + a * db
            m["dodge_bias"] = max(-0.6, min(0.6, m["dodge_bias"]))
        if len(p["en_mg_t"]) >= 3:
            ts = sorted(p["en_mg_t"])
            gaps = sorted(b - a_ for a_, b in zip(ts, ts[1:]) if 0.3 < b - a_ < 8.0)
            if gaps:
                m["burst_period"] = (1 - a) * m["burst_period"] + a * gaps[len(gaps) // 2]
        if p["dash_dists"]:
            dd = sorted(p["dash_dists"])
            m["dash_in_dist"] = (1 - a) * m["dash_in_dist"] + a * dd[len(dd) // 2]
        self._save_mem()

    # ---------------- helpers ----------------
    @staticmethod
    def _unit(x, y):
        n = math.hypot(x, y)
        return (x / n, y / n) if n > 1e-9 else (1.0, 0.0)

    @staticmethod
    def _cpa(px, py, vx, vy, mex, mey):
        w2 = vx * vx + vy * vy
        if w2 < 1e-6:
            return (9.9, 9.9)
        rx, ry = px - mex, py - mey
        t = -(rx * vx + ry * vy) / w2
        t = min(max(t, 0.0), 1.2)
        return (t, math.hypot(rx + vx * t, ry + vy * t))

    # ---------------- main decision ----------------
    def decide(self, v):
        me = v["me"] if "me" in v else v["self"]
        en = v["en"] if "en" in v else v["enemy"]
        if me is None or en is None or v.get("done", False):
            return (0.0, 0.0, 1.0, 0.0, 0, 0, 0, 0)
        frame = int(v.get("frame", 0))
        if frame <= self._last_frame or frame <= 4:   # new match started
            self.reset_match()
        self._last_frame = frame
        # ---- null-displacement feedback (wall/hull pin detection) ----
        # A commanded move that produces no displacement means the hull is
        # pressed against something (inner slab, border, enemy push).  The
        # score terms are POSITIONAL (every forward candidate pays the same
        # wall overlap), so they cannot see that +x is impossible - traced
        # rush 853163186: 48 s grinding into the (-6.90,-1.29) slab with
        # mov_x averaging 0.0 while approach/zone terms kept winning the
        # argmax.  Feedback, not geometry, is what breaks a pin.
        _pin_pos0 = (me["x"], me["y"])
        if self._pin_pos is not None:
            _dtf = 4.0 / 60.0                       # decisions are 4 frames apart
            _dx = _pin_pos0[0] - self._pin_pos[0]
            _dy = _pin_pos0[1] - self._pin_pos[1]
            _cmag = math.hypot(self._pin_cmd[0], self._pin_cmd[1])
            # HULL-LOCK EXCLUSION (traced harasser 359231235 R): at knife
            # range the press against the ENEMY HULL also nullifies
            # displacement - that is not a wall pin, it is normal knife
            # contact, and feeding it to the detector made the anti-stick
            # refuse knife contests and the pin-escape try to dash out of
            # a band exit (every landing vetoed, dash dropped, fan taken
            # free: 300-in at t=31.4).  Nullification is only evidence of
            # a GEOMETRY pin when the nullifier cannot be the enemy body:
            # accumulate strictly beyond hull-lock range (2.2 u), decay
            # inside it.
            _ed = math.hypot(en["x"] - me["x"], en["y"] - me["y"])
            if _cmag > 0.3 and _ed > 2.2:
                # judge the PRESS component only: a wall slide (tangential
                # displacement, null press) must KEEP the pin alive, not
                # reset it - total-displacement detection reset every other
                # decision on the jitter and never sustained (v1 failure)
                _along = (_dx * self._pin_cmd[0] + _dy * self._pin_cmd[1]) / _cmag
                if os.environ.get("VULTURE_DBG"):
                    print(f"VDBG-D t={v['t']:6.2f} cmd=({self._pin_cmd[0]:+.2f},"
                          f"{self._pin_cmd[1]:+.2f}) d=({_dx:+.2f},{_dy:+.2f}) "
                          f"along={_along:.2f} thr={0.30 * SPEED * _dtf:.2f} "
                          f"ed={_ed:.1f}", flush=True)
                if _along < 0.30 * SPEED * _dtf:
                    self._pin_n = min(self._pin_n + 1, 10)
                    self._pin_dir = (self._pin_cmd[0] / _cmag,
                                     self._pin_cmd[1] / _cmag)
                else:
                    self._pin_n = max(self._pin_n - 2, 0)   # press works again
            else:
                self._pin_n = max(self._pin_n - 1, 0)       # chose to stand
        self._pin_pos = _pin_pos0
        # deterministic per-match RNG: LCG re-seeded from spawn geometry at
        # frame 0 (same map side -> bitwise-replayable; still unpredictable
        # to the opponent in real games)
        if self.pt["n"] == 0 and me is not None:
            h = (int(round(me["x"] * 97.0)) * 2923 + int(round(me["y"] * 97.0)) * 7919) & 0x7fffffff
            self._lcg = h | 1
            self.weave_sign = 1.0 if (h % 2) else -1.0
        self.observe(v)

        t = v["t"]
        zhx, zhy = v["zhx"], v["zhy"]
        zone_active = (ARENA_HX - zhx) > 0.02 or t >= ZONE_START
        zone_phase = t >= 30.0 or zhx < 6.0
        bleeds = t >= 10.0 and not (abs(me["x"]) < zhx and abs(me["y"]) < zhy)

        # ---------------- HP ledger (global, read everywhere) ----------------
        lead = me["hp"] - en["hp"]
        holding = zone_phase and lead > 100.0
        # HP-lead zone calculus: ahead, our only losing line is taking a
        # hit — one bullet costs more than a full second of zone bleed, so
        # if the lead covers our bleed until the zone closes, staying out
        # and untouchable is the winning play (they must come to us; equal
        # bleed after t=40 freezes the lead)
        contain = lead > ZONE_DPS * max(ZONE_END - t, 0.0) + 60.0
        # "inflict damage or lose": if the lead they hold covers our bleed
        # until the zone closes, the pure race is already lost — variance is
        # the only asset left, so erase every risk-averse veto.  Only fires
        # when mathematically mandatory (mirror of contain).
        desperate = (-lead) > ZONE_DPS * max(ZONE_END - t, 0.0) + 60.0
        # close-HP game: never sign a negative long-term trade — aggression
        # needs a bigger window of zugzwang before we spend hull on it
        close_game = -200.0 < lead < 120.0
        # kill window: they die to two fans — the lead no longer needs
        # protecting, only landing damage matters now (bleed, fences and
        # band-trades are priced in: one clean burst ends everything)
        kill = en["hp"] <= 130.0
        # banked lead: they can no longer reach us even winning every
        # remaining exchange — kiting hands them zero variance (traced:
        # at 880 vs 40 the kill-chase traded 300 away at band range for
        # nothing; with the bank, they must bleed into us)
        banked = lead > 500.0

        obb = v["obb"]
        bullets = v["ebullets"]
        missiles = v["emissiles"]

        mex, mey = me["x"], me["y"]
        enx, eny = en["x"], en["y"]
        ux, uy = self._unit(enx - mex, eny - mey)
        dist = math.hypot(enx - mex, eny - mey)
        espeed = math.hypot(en["vx"], en["vy"])
        closing = en["vx"] * ux + en["vy"] * uy
        en_moving_in = espeed > 12.0 and closing > 3.0 and dist < 8.0
        # ready-holder tracking (traced harasser 359231235 R t=30.87):
        # their gun read ready (cd<=0.12) but they HELD FIRE 0.53 s while
        # closing, then burst into our naked reload window AFTER the
        # preempt i-frame expired - identity behaviour: fire when OUR gun
        # is coldest, not when theirs is hot.  A ready-holder is timing
        # us; the preempt i-frame must wait for band-entry range.
        if en["cd_mg"] <= 0.12:
            if self._en_ready_t is None:
                self._en_ready_t = t
            _en_holding = (t - self._en_ready_t) > 0.30
        else:
            self._en_ready_t = None
            _en_holding = False
        # 1-s distance trend: range-holder (kite-baiter) vs committer
        # (their identity punishes a cold gun in the band - traced harasser
        # 1045897814 vs tumbler 674639803; instantaneous closing oscillates
        # for a circler, the TREND separates them)
        self.pt["d_hist"].append(dist)
        if len(self.pt["d_hist"]) > 16:
            self.pt["d_hist"].pop(0)
        d_trend = (dist - self.pt["d_hist"][0]) if len(self.pt["d_hist"]) >= 8 else 9.9

        fp = self.mem.get(self.fp_key, {}) if self.fp_key else {}
        # memory only steers AIM TIMING knobs, never range/HP gates, and only
        # after it has seen >= 3 matches of this fingerprint (poison guard)
        trusted = fp.get("n", 0) >= 3
        lead_f = fp.get("lead_f", 1.0)
        dodge_bias = fp.get("dodge_bias", 0.0) if trusted else 0.0
        burst_period = fp.get("burst_period", 0.0) if trusted else 0.0
        dash_in_dist = fp.get("dash_in_dist", 0.0) if trusted else 0.0

        # threat scan
        n_app = 0
        min_cpa = (9.9, 9.9)
        corr_x = corr_y = 0.0
        corr_n = 0
        for b in bullets:
            tt, dd = self._cpa(b[0], b[1], b[2], b[3], mex, mey)
            if tt < 9.8 and dd < 1.4:
                n_app += 1
                if (dd, tt) < min_cpa:
                    min_cpa = (dd, tt)
                corr_x += b[0] + b[2] * 0.25
                corr_y += b[1] + b[3] * 0.25
                corr_n += 1
        ms_cpa = (9.9, 9.9)
        ms_dist = 9.9
        ms_tti = 9.9
        ms_rad = 99.0
        ms_rad_d = 99.0
        ms_conv = False
        ms_spiral = False
        for mb in missiles:
            _tt, _dd = self._cpa(mb[0], mb[1], mb[2], mb[3], mex, mey)
            ms_cpa = min(ms_cpa, (_tt, _dd))
            _md = math.hypot(mb[0] - mex, mb[1] - mey)
            ms_dist = min(ms_dist, _md)
            # radial velocity for EVERY round (was gated behind _md<4.5,
            # which left far rounds' tti at init 9.9 and made 'orbiting'
            # indistinguishable from 'diving' - traced harasser 303001212
            # kill-dash dooms at msd 5.32/5.51 vs harasser 713's saving
            # dash at 4.29: only honest radial separates them)
            _rx, _ry = mex - mb[0], mey - mb[1]
            _rl = math.hypot(_rx, _ry) or 1.0
            _rad = (mb[2] * _rx + mb[3] * _ry) / _rl
            if _md / max(_rad, 0.1) < ms_tti and _rad > 2.0 and _dd < 1.5:
                ms_tti = _md / max(_rad, 0.1)
            if _md < ms_rad_d:      # radial of the NEAREST round
                ms_rad_d = _md
                ms_rad = _rad
            if _dd < 1.5:       # blast r=1.0 + hull + guidance error:
                                # inside this, the round may touch us -
                                # traced feinter 303001212 t=6.07:
                                # dd=1.29 read 'clean pass', evade
                                # stole the dash, the spiral collapsed
                                # dd 1.29->0.02, 600 direct at 6.73
                ms_conv = True
            if _md < 4.5:
                # DEATH-SPIRAL: a GUIDED round orbiting us reads a tangential
                # linear cpa of 2-4 u ("clean miss") all the way to impact -
                # rush 535455815: dd 2.0-3.7 for 0.7 s, 600 direct.  Its real
                # signature is raw proximity + near-zero radial velocity
                # (measured -1.1 u/s closing at 3.5 u out vs 13 u/s of speed).
                _rx, _ry = mex - mb[0], mey - mb[1]
                _rl = math.hypot(_rx, _ry) or 1.0
                _rad = (mb[2] * _rx + mb[3] * _ry) / _rl
                if _rad < 2.0:
                    ms_spiral = True
                elif _dd < 1.5 and _rad > 2.0:
                    # time-to-impact along the radial: a fast closer can go
                    # from '1.4 u out, linear dd 0.98' to contact INSIDE one
                    # decision (traced rush 341127804 t=8.07: 6.5 u/s radial,
                    # 600 between the 8.07 and 8.13 ticks - neither the
                    # dd<=0.15 nor the raw-proximity kill-dash saw it)
                    ms_tti = min(ms_tti, _md / _rad)
        ms_inbound = bool(missiles) and ms_cpa[1] < 1.5
        # curvature of the nearest round (traced harasser 303001212 t=27.87):
        # a GUIDED round bends up to 2.4 rad/s (ROTATION_MAX_STEP) - a
        # strongly curving approach reads linear cpa-tt 0.15 while the real
        # detonation is 0.4 s away, so the kill-dash i-frame (0.15 s)
        # expired before the blast.  Near-straight rounds (curv < 1.0 rad/s)
        # keep the linear tt; benders must be inside i-frame range.
        ms_curv = 0.0
        if missiles:
            _mb0 = min(missiles,
                       key=lambda m: math.hypot(m[0] - mex, m[1] - mey))
            _h = math.atan2(_mb0[3], _mb0[2])
            if self._ms_last_h is not None:
                _dh = abs((_h - self._ms_last_h + math.pi)
                          % (2.0 * math.pi) - math.pi)
                ms_curv = _dh / 0.0667
            self._ms_last_h = _h
        else:
            self._ms_last_h = None
        # loaded-tube window: a warhead enters the view ~1 DECISION before it
        # arms, so a close launch is unsignallable after the fact (traced
        # rush 101000404 twice: EM at d=1.09-1.35 armed=0, impact 400 the
        # next step, shield 0.02 s from ready both times).  The only early
        # warning that exists is their RELOAD LINE: once a bot has ever
        # cycled cd_ms, cd_ms<=0.05 inside 7 u means the tube is loaded and
        # a warhead lands within ~0.4 s of their trigger.  Respect it: hold
        # our own launch, hold luxury dashes, keep one defense unspent.
        if en["cd_ms"] > 0.30:
            self._en_ms_ever = True
        # LOADED-TUBE PATIENCE CAP: imminent reads a SITTING loaded tube
        # (cd_ms=0.00) as a launch every decision - an opponent that fired
        # once and then never again freezes our launcher for the rest of
        # the match (traced cross 720074531 t=38.1: immi=1 with nm=0 for
        # the whole endgame, _ms_gate shut, the tube warhead unhlpable
        # while the race was lost).  A tube that stays loaded 2.5 s is
        # information: they are not the launching kind this cycle.  Safety:
        # the moment they DO cycle cd_ms, the post-launch blind window
        # (en_ms_fresh) re-engages the full protection - the cap only
        # releases the indefinite sit.
        if self._en_ms_ever and en["cd_ms"] <= 0.05:
            if self._en_ms_load_t0 is None:
                self._en_ms_load_t0 = t
            _tube_stale = (t - self._en_ms_load_t0) > 2.5
        else:
            self._en_ms_load_t0 = None
            _tube_stale = False
        en_ms_imminent = (self._en_ms_ever and en["cd_ms"] <= 0.05
                          and dist < 7.0 and not (desperate or kill)
                          and not _tube_stale)
        # DEAD-ZONE KNOB (dash spending only!): imminent<=0.05 left cd_ms in
        # (0.05, 0.30] ungated for DASHES - the tube is 0.25 s from loaded
        # and a dash spent there (post-fan exit) was gone when the round
        # launched 0.08 s later (traced rush 341127804 t=7.47: post-fan
        # dash at cd_ms=0.18, launch ~7.55, 600 at 8.13).  BUT widening
        # imminent itself regressed rush 535455815 / harasser 221542654:
        # imminent|fresh then covered the WHOLE reload line, _ms_gate never
        # reopened and our launcher froze forever once they had ever fired
        # one round.  So: launcher gate keeps imminent at 0.05; only the
        # dash ladder reads the widened soon knob.
        en_ms_soon = (self._en_ms_ever and en["cd_ms"] <= 0.35
                      and dist < 7.0 and not (desperate or kill))
        # BLIND WINDOW: from just after their launch (cd_ms just reset)
        # until the round becomes visible (~1.1 s, arming), the warhead is
        # in the air but INVISIBLE - cd_ms > 0.30 marks the whole window
        # (traced harasser 505002020 t=25.6: launched ~25.5, invisible at
        # 25.60, dash-in onto its landing spot, 600 direct at 25.80; and
        # rush 606002424 t=25.8: cd_ms=0.65 mid-window, dash-in, 600 at
        # 26.00).  Freeze luxury dashes and our own launcher while it may
        # be homing; the fence goes up instead.
        en_ms_fresh = (self._en_ms_ever and en["cd_ms"] > 0.30
                       and dist < 6.5 and not (desperate or kill))
        # warhead-due: a VISIBLE guided round detonating inside 0.4 s.
        # DEATH-SPIRAL CLAUSE: a GUIDED round's linear tt is untrustworthy -
        # it spirals onto the live spot, so tt read 2.0-4.0 s while the
        # round closed from 3.9 u to impact (traced rush 535455815 t=3.13-
        # 3.93: cpa-dist 0.20 dead-on the whole way, we bounce-dashed at
        # tt=3.73, 600 direct at 3.93; harasser 221542654 t=9.13: evade
        # spent the dash on tt=1.19, the kill-dash window arrived 0.05 s
        # after the reload line).  cpa-dist < 0.8 (inside the 1.0 blast)
        # means the round HITS - gate on convergence + raw proximity too.
        ms_due = bool(missiles) and (ms_cpa[1] < 0.40 or
                                     (ms_conv and ms_dist < 4.5))
        # a convergent OR SPIRALING warhead alive owns the dash: it homes, it
        # will reach us, and the only true defense is the i-frame synced to
        # its final dive.  Luxury dashes are frozen until it dies.  LATCHED:
        # an orbit's raw distance breathes 2-4 u, so a per-decision test
        # drops the hold mid-orbit (the bounce got through exactly there) -
        # one detection arms a 0.6 s latch that any further detection
        # refreshes.  NOT in ms_due / the fence: a clean pass-by also reads
        # radial~0 at its cpa moment, and vetoing the bullets-first fence
        # for 2 decisions cost full fan waves (traced feinter/harasser
        # 303001212 regressions).
        if (ms_conv or ms_spiral) and bool(missiles):
            self._ms_hold_until = t + 0.6
        ms_hold = bool(missiles) and t < self._ms_hold_until

        if os.environ.get("VULTURE_DBG"):
            _mbs = [(round(mb[0], 1), round(mb[1], 1),
                     round(mb[2], 1), round(mb[3], 1)) for mb in missiles]
            print(f"VDBG t={t:6.2f} d={dist:5.2f} lead={lead:7.1f} "
                  f"mscpa=({ms_cpa[0]:.2f},{ms_cpa[1]:.2f}) mbs={_mbs} "
                  f"encd=({en['cd_mg']:.2f},{en['cd_ms']:.2f},"
                  f"{en['cd_sh']:.2f},{en['cd_da']:.2f}) "
                  f"immi={int(en_ms_imminent)} fresh={int(en_ms_fresh)} "
                  f"due={int(ms_due)} mincpa=({min_cpa[0]:.2f},"
                  f"{min_cpa[1]:.2f}) nb={len(bullets)} nm={len(missiles)} "
                  f"mecd=({me['cd_mg']:.2f},{me['cd_ms']:.2f},"
                  f"{me['cd_sh']:.2f},{me['cd_da']:.2f})", flush=True)

        front_clear = not corridor_blocked(
            mex + me["ax"] * 0.7, mey + me["ay"] * 0.7,
            enx - ux * 0.25, eny - uy * 0.25, obb, 0.30)
        # fan-clear: the 10-bullet fan is a beam, not a ray — side bullets
        # clip fence edges on a `front_clear` corridor (measured dmg/fan 20
        # vs farmers camping behind pickets).  Corridor must hold the fan's
        # full width at the enemy's distance (~±0.07 u per u of range).
        fan_clear = not corridor_blocked(
            mex + me["ax"] * 0.7, mey + me["ay"] * 0.7,
            enx - ux * 0.25, eny - uy * 0.25, obb, 0.35 + 0.07 * dist)

        # weapon flags (set by the branches below)
        mg = ms = sh = da = 0

        # ================= 2. FORECAST (budgeted) ========================
        # Enemy through the same C scorer with roles swapped: what would WE do
        # in their hull?  Gives predicted position, escape lane, corner state.
        en_pred = (enx, eny)
        esc_x, esc_y = ux, uy
        en_cornered = False
        if t > 0.4:  # first decisions lack meaningful ghost data
            obb_sw = [[o[0], o[1], o[2], o[3], o[4], o[5],
                       2.0 if o[6] == 1 else (1.0 if o[6] == 2 else 0.0)]
                      for o in obb]
            esc = score(en, me, me["cd_mg"], me["hp"] / max(me.get("maxhp", 1000.0), 1.0),
                        v["mbullets"], v["mmissiles"], obb_sw, zhx, zhy,
                        zone_active, 1.0, 1.0, 0.0, 0.0)
            top = max(range(NDIR), key=lambda i: esc[i])
            esc_x, esc_y = CANDS[top]
            en_pred = (enx + esc_x * SPEED * 0.35, eny + esc_y * SPEED * 0.35)
            s_top = esc[top]
            viable = sum(1 for s in esc if s > s_top - 150.0)
            en_cornered = viable <= 6

        # weapon gates raised by the forecast
        self.mg_align = 0.90
        if desperate or kill:
            self.mg_align = 0.50   # spray: landing damage is the only win
        elif en_cornered and dist < 9.0:
            self.mg_align = 0.60            # they can't dodge: stop sniping, spray
        elif t < self.cf_until:
            self.mg_align = 0.50            # crossfire: stream the escape lane

        # ------- aim: blend velocity lead with the forecast escape lane ------
        lead_t = min(dist / BULLET_SPEED, 0.9) * lead_f
        pvx = en["vx"] * 0.5 + esc_x * SPEED * 0.5
        pvy = en["vy"] * 0.5 + esc_y * SPEED * 0.5
        ax = enx + pvx * lead_t - mex
        ay = eny + pvy * lead_t - mey
        if abs(dodge_bias) > 0.25:
            k = min(dist / BULLET_SPEED, 0.8) * BULLET_SPEED
            ax += -uy * dodge_bias * 0.25 * k
            ay += ux * dodge_bias * 0.25 * k
        # STATIC-HULL LOCK: the aim blend leads with the enemy's forecast
        # escape lane - for a camper that is NOT MOVING the forecast drags
        # the bore off the hull (traced warden 871110164 t=38.7: fan fired
        # at dot 0.82 into a static target at d 1.1, landed 0 while their
        # aligned fans took 490 in 0.6 s - we lost from 727/119 AHEAD).
        # A static enemy cannot dodge: drop the lead entirely and pin the
        # bore on the hull.
        if espeed < 1.0 and dist < 9.0:
            ax, ay = enx - mex, eny - mey
        aimx, aimy = self._unit(ax, ay)

        # ------- MISSILE GUIDANCE (steer the round in flight) -------------
        # The warhead follows our live aim, but steers FROM the missile's
        # own position: after launch the gun aim must track an intercept
        # point from the warhead, not the tank, or the round drifts into
        # empty space / a fence (measured: 95% of rounds missed this way).
        our_ms = v.get("mmissiles") or []
        if our_ms:
            gx, gy = our_ms[0][0], our_ms[0][1]
            for _ in range(2):
                tau = math.hypot(enx - gx, eny - gy) / MISSILE_SPEED
                tx = enx + en["vx"] * tau
                ty = eny + en["vy"] * tau
                gx, gy = tx, ty
            gvx, gvy = self._unit(gx - our_ms[0][0], gy - our_ms[0][1])
            aimx, aimy = gvx, gvy
            if os.environ.get("VULTURE_DBG"):
                print(f"VDBG-W t={t:.2f} wp=({our_ms[0][0]:.2f},{our_ms[0][1]:.2f}) "
                      f"wd={math.hypot(enx - gx, eny - gy):.2f} "
                      f"aim=({gvx:.2f},{gvy:.2f}) espd={espeed:.2f}", flush=True)

        # ------- movement scores (C core) -------
        self.weave_age += 1
        if self.weave_age >= WEAVE_PERIOD:
            self.weave_age = 0
            self.weave_sign = -self.weave_sign
        # bank a big HP lead before the closes: hold at 8-10 u, fence their
        # bore line, chip on LAS — variance reduction, Brewenn playbook
        temporize = (not zone_phase and t >= 12.0 and en["hp"] > 600.0
                     and me["hp"] > en["hp"] + 350.0 and me["cd_da"] <= 1e-6
                     and not en_cornered)
        if zone_phase:
            approach_w = 120.0 if not (holding or contain) else 0.0
            weave_w = 30.0
            # winning a zone race: the interior is the whole argument —
            # grazing the contour bleeds us for nothing while they camp
            center_w = 22.0 if (holding or contain) else 6.0
            # ZONE-EDGE CONTAIN: an enemy outside the safe rect bleeds
            # 50/s - geometry IS the HP lead, no ledger entry needed.
            # Approaching them drags us across the shrinking contour to
            # trade bleed-for-bleed with a tank the zone is already
            # killing (traced rush 1041243001 t=32-57: approach 120 held
            # us 2.5-3.0 u out while the rect shrank through our hover,
            # 900 hp of pure bleed, dead at 0/61).  Hold the interior;
            # desperate/kill still own the approach (variance/finish).
            if not (desperate or kill) and \
                    (abs(enx) > zhx + 0.3 or abs(eny) > zhy + 0.3):
                approach_w = 0.0
                center_w = 40.0
        else:
            approach_w = 0.0 if contain else 110.0
            weave_w = 60.0 if contain else (30.0 if dist > 8 else 85.0)
            center_w = 0.0
        if temporize:
            approach_w = -40.0
            weave_w = 60.0
        # closed-zone fight: no interior exists any more — both sides
        # bleed 50/s regardless of position, so geometry reduces to WHERE
        # to receive their fans.  4-6 u keeps a full fan dodgeable with the
        # 15 Hz jink while our lead-corrected fans still land; knife-stick
        # (0.5-1.0) converts the fight into their reload-window coin flip
        # (traced vice 789925285: desperate approach 150 walked us to 0.5 u
        # with cd_mg=1.95, reply fan 322, lost the bleed race from behind).
        post40 = t > ZONE_END + 0.1
        # bleed-race ownership: in the closed zone the 50/s bleed is the real
        # clock - whoever is ahead wins by doing nothing.  Gates the fan
        # fire decision (MG section): with the race ours, never open the
        # exchange while their dodge is loaded.
        # kill does NOT void the race: post-40 with a lead, the bleed clock
        # finishes them with zero risk - aggression there is negative EV
        # (traced harasser 303001212: +11.6 lead at kill, we spent dash+
        # warhead chasing the finish, their in-flight fan flipped it)
        bleed_race_ours = ((post40 or t > ZONE_END - 1.0) and lead > 0.0
                           and not desperate)
        if desperate:
            approach_w = 40.0 if post40 else 150.0
            weave_w = 60.0
            center_w = 0.0
            # DESPERATE LEVER SELECT: behind + inside their band + their
            # gun live is NOT where a comeback is bought - it converts the
            # chase into their reload-window coin flip, and hull-hugging a
            # better knife-slugger signs the losing exchange series
            # (traced harasser 9881733 t=30-36: approach 150 held us at
            # hull contact through four mutual point-blank fans, 855-in
            # vs 500-out, dead before the zone closed).  The comeback
            # lever is the OPEN RING (2.6-4.5: their fan dodgeable with
            # the jink, their chase walks INTO our aimed fans) plus the
            # warhead schedule - not hull contact.  GATED ON DESPERATE:
            # generalizing to any lead<0 backfires - a mild-behind
            # break-away just kites into the shrinking zone and cedes
            # the ring to the chaser (same seed, lead<0 gate: 5-hp win
            # became a 588 loss).  Post-40 keeps the forced closure: the
            # bleed clock outruns geometry there.
            if dist < 2.6 and en["cd_mg"] < 1.6 and not (kill or post40):
                approach_w = -120.0
        elif banked and not zone_phase:
            # kite posture: kill-flag keeps the guns/dash free, the
            # legs stop paying for their gun
            approach_w = -60.0
            weave_w = 60.0
            center_w = 0.0
        if os.environ.get("VULTURE_DBG"):
            print(f"VDBG-P t={t:6.2f} zhx={zhx:5.2f} zhy={zhy:5.2f} za={int(zone_active)} "
                  f"zp={int(zone_phase)} ap={approach_w:6.1f} cw={center_w:5.1f} "
                  f"hold={int(holding)} cnt={int(contain)} des={int(desperate)} "
                  f"pin={self._pin_n} pd=({self._pin_dir[0]:+.2f},{self._pin_dir[1]:+.2f}) "
                  f"me=({mex:5.2f},{mey:5.2f})", flush=True)
        scores = score(me, en, en["cd_mg"], en["hp"] / max(en.get("maxhp", 1000.0), 1.0),
                       bullets, missiles, obb, zhx, zhy, zone_active,
                       self.weave_sign, weave_w, approach_w, center_w)
        # ---- FM rollout overlay (X2): true forward-model danger pricing ----
        # Gate: their gun or a warhead can reach us inside the horizon, or we
        # are at blend range; every other decision keeps the 5ms mean budget.
        # (Forensics note: a tight gate (ms_inbound/dist<3) scored WORSE on
        # the RR than the broad gate - the broad overlay also protects knife
        # games.  Blend strength, not gate width, controls chaos-flip risk:
        # 2.0 -> -4, 1.0 -> -1, 0.5 -> pending.  A/B saves hold at 0.5.)
        # VULTURE_FM_DASH_BASE=1: dash pricing runs as a BASE wedge (movement
        # overlay stays off) - the FM judges only the 3.75 u commitment, not
        # the walking direction, so it cannot reorder knife candidates.
        if ((self.fm_on or self.fm_dash_base) and not (desperate or kill)
                and (en["cd_mg"] < 1.9 or ms_inbound or dist < 7.0)
                and (self.pt["n"] % 2 == 0)):
            try:
                # X3a archetype-matched enemy policy: once >=3 of their fans
                # have been observed, classify the fire timing.  A window-timer
                # (fires land while OUR gun spends, >=60%) swaps the generic
                # on-cooldown ensemble for the FM_POL_WINDOW policy - the
                # rollout then reproduces their real firing rhythm instead of
                # over-pricing our reload windows (X2 root cause).
                kinds = None
                f = self.pt["en_mg_my_cd"]
                if len(f) >= 3:
                    wfrac = sum(1 for c in f if c > 0.5) / len(f)
                    if wfrac >= 0.6:
                        kinds = (4,)
                pen = fm_overlay(v, self._fm_seen, frames=60,
                                 w_dmg=float(os.environ.get("VULTURE_FM_W", "1.0")),
                                 kinds=kinds)
                base = min(pen)
                # X3a lethality veto: reordering knife-window candidates flips
                # semi-overfit games (forensics: identical 2 losses with the
                # generic AND the matched ensemble - the perturbation itself,
                # not the model, was the cost).  So the overlay now stays
                # SILENT unless the rollout shows a death-class danger gap
                # (default 300 HP inside the horizon): the base heuristics
                # keep command when they are adequate, the FM overrides only
                # what they are structurally blind to (warhead lanes,
                # point-blank crossfire, corner seal).  0 restores the
                # pure-reordering overlay.
                th = float(os.environ.get("VULTURE_FM_TH", "300"))
                fw = float(os.environ.get("VULTURE_FM_BLEND", "0.5"))
                if self.fm_on:
                    for i in range(NDIR):
                        scores[i] -= fw * max(0.0, pen[i] - base - th)
                    # X4 NEIGHBOR-LOCAL SEARCH (mva2-mirror): the reference
                    # bot's edge is not its fire schedule (both schedule
                    # mirrors A/B'd negative or flat in Round 4) - it is
                    # the local search that re-caps the anchor by rollout
                    # evidence (5 caps, swap at >=4 HP over 12 frames, ~30%
                    # of hot decisions).  Same primitive on our side: in a
                    # hot state, the anchor's two nearest caps are re-scored
                    # on the SAME rollout (no extra budget) and win only on
                    # a decisive margin (8 HP - double the reference swap
                    # gate, because our horizon is 5x longer and the C
                    # heuristic is the standing anchor).  Round-3 forensics
                    # killed GLOBAL reordering (th=0 flipped semi-overfit
                    # games); the neighbor family is the minimal wedge the
                    # forensics leave alive.
                    if (os.environ.get("VULTURE_FM_LOCAL", "1") != "0"
                            and not (desperate or kill) and dist < 7.5):
                        a = max(range(NDIR), key=lambda j: scores[j])
                        pa = pen[a]
                        bi, bc = a, pa
                        for k in (1, -1, 2, -2):
                            j = (a + k) % NDIR
                            if pen[j] < bc - 8.0:
                                bc, bi = pen[j], j
                        if bi != a:
                            scores[bi] += scores[a] - scores[bi] + 1.0
                # X3c dash pricing: the same rollouts with a frame-0 dash,
                # cached for the dash ladder below (veto a dash whose 3.75 u
                # commitment lands in a warhead lane / corner / hull; endorse
                # one the heuristics missed when the gun is spent anyway).
                self._fm_pen = pen
                self._fm_dash = None
                if (me["cd_da"] <= 0 and not (desperate or kill) and
                        os.environ.get("VULTURE_FM_DASH", "1") != "0"):
                    self._fm_dash = fm_overlay(
                        v, self._fm_seen, frames=60,
                        w_dmg=float(os.environ.get("VULTURE_FM_W", "1.0")),
                        kinds=kinds, dash0=True)
            except Exception:
                pass
        # bore-line shadow: when their muzzle lane is live, our candidates pay
        # for standing on their bore corridor (restricts their easy targets —
        # we simply refuse to be an easy target)
        if en["cd_mg"] < 0.55:
            eax, eay = en["ax"], en["ay"]
            for i in range(NDIR):
                px = mex + CANDS[i][0] * SPEED * 0.35
                py = mey + CANDS[i][1] * SPEED * 0.35
                proj = (px - enx) * eax + (py - eny) * eay
                if proj > 0.8:
                    perp = abs((px - enx) * eay - (py - eny) * eax)
                    if perp < 0.55:
                        scores[i] -= (0.55 - perp) * 160.0
        # band-window tariff (anti reload-window shooters): a legible
        # fan-user fires the moment MY gun spends (harasser's schedule is
        # exactly that).  Sitting in the unblockable band with my gun cold
        # and their fan live is a guaranteed negative trade — traced: fan
        # at t=34.2, dash banked elsewhere, 540-in/240-out inside 0.4 s.
        # Price the band EXIT hard until our gun is back; the emergent
        # rhythm is fire-then-step-out, and closing resumes only when the
        # reply cannot beat our reload.  desperate/kill keep the veto on
        # but softened (260): full aggression closes from range, yet still
        # never lingers in a live fan's unblockable band on a cold gun.
        # trigger widened to the full fan cycle (me cd > 0.35 = our gun
        # not imminently back; en cd < 1.9 = their fan live or near):
        # the old (me>1.1 & en<1.0) left the just-fired sliver (traced
        # farmer 711237568 t=37.5-37.8: closing 1.2→0.4 through a fresh
        # spread, 364 in 0.2 s) — the C gain credits that close, so the
        # tariff must own the band in every reload state — EXCEPT the
        # closed-zone bleed race: post-40 the zone forces co-location (all
        # candidates pay the tariff equally) and refusing the band at even
        # HP just bleeds both at 50/s while we land nothing = losing slower
        # (traced farmer 285080862 t=36.7-42.7: tariff-hover at the band
        # edge, 727-in/640-out, dead at 5.9 vs 159).  There the only
        # currency is damage differential: soften to engage.
        # LIVE-GUN KNIFE SLIVER: their fan is up RIGHT NOW and ours is not -
        # waiting in the band loses the reload race by 1-3 decisions (traced
        # cross 606002424 t=38.2: both knives at 0.83 u, their cd 0.00 vs our
        # 0.15, their fan landed 186 while ours was 0.02 s from ready).  Exit
        # beats the unblockable wave; re-engage when their barrel is cold.
        if me["cd_mg"] > 0.05 and en["cd_mg"] <= 0.05 and dist < 2.6 \
                and not (desperate or kill):
            for i in range(NDIR):
                px = mex + CANDS[i][0] * SPEED * 0.25
                py = mey + CANDS[i][1] * SPEED * 0.25
                dn = math.hypot(px - enx, py - eny)
                if dn < 2.0:
                    scores[i] -= (2.0 - dn) * 300.0
        # LIVE-WAVE ARM: the cd window opens only after their cd drops
        # below 1.9 - but the lethal moment is RIGHT AFTER their launch,
        # while the fan is mid-flight and cd reads ~2.0 (traced stonewall
        # 978828453 t=37.13: two fans landing over 0.34 s, cd gate shut,
        # kill-range press held, 365-in).  A wave passing within 1.2 u
        # inside 0.5 s IS the tariff moment.
        if me["cd_mg"] > 0.35 and (en["cd_mg"] < 1.9 or
                                   (min_cpa[0] < 1.2 and min_cpa[1] < 0.5)):
            tariff = 260.0 if (desperate or kill) else \
                (160.0 if post40 else 420.0)
            # IMMINENT-FAN ESCALATION: their fan lands within ~0.8 s and
            # ours is not back - inside 1.6 u that is the point-blank
            # shred, kill posture or not (traced stonewall 978828453
            # t=37.1-37.5: kill-range press at 0.6-1.0 u with cd_mg 0.48,
            # two fans 365-in in 0.34 s, dead at 5.8 with them at 100).
            # The finish strike must wait for the gun OUTSIDE the band.
            if en["cd_mg"] < 0.8 and dist < 1.6:
                tariff = max(tariff, 600.0)
            for i in range(NDIR):
                px = mex + CANDS[i][0] * SPEED * 0.25
                py = mey + CANDS[i][1] * SPEED * 0.25
                dn = math.hypot(px - enx, py - eny)
                if dn < 2.0:
                    # desperate/kill still close hard from range — only the
                    # standing-in-a-live-fan's-kill-zone line is priced (a
                    # cold gun inside ~1.1 is the roofless box: traced vice
                    # 789925285 t=40.6-41.2: charge at cd_mg=1.95, reply fan
                    # 322, dead); even full aggression keeps that floor
                    scores[i] -= (2.0 - dn) * tariff
        # REPLY-WINDOW DRIFT: a fan fired from mid-range (2.3-4.0 u) is
        # structurally dodgeable - their strafe beats the spread - and the
        # C gain still credits closing INTO the reply lane, so the emergent
        # shape was fire-then-close-linear: their fan lands on our straight
        # approach while our spread whiffs (traced harasser 646499123
        # t=35.20-35.67: fan fired from 2.79, closed 2.79->1.95 into their
        # reply, min_cpa 0.03 at 35.60, 180-in vs 120-out, +29 lead
        # flipped to -150 and the post-40 bleed race finished us).  While
        # our gun is FRESHLY spent (cd>1.5 = <0.5 s since the fan) and
        # their reply is live or inbound, break the approach: everything
        # inside 4.0 pays.  Perpendicular drift still escapes the spread;
        # linear closing is the only thing that feeds it.  Trigger is a
        # fork around the reload cycle (both endpoints learned from A/B):
        # MID-CYCLE gun (cd<1.2) = their fan returns inside our cold
        # window; JUST-FIRED (cd>1.85) = their reply is in flight RIGHT
        # NOW (harasser fires the tick after ours - traced 871110164:
        # dropping the just-fired arm flipped Win 224 -> Loss 0/84).
        # The 1.2-1.85 gap stays free: bullets are gone, the return is
        # far, and closing there is the safe half of the knife dance
        # (9881733 L flipped Win 5 -> Loss 0/392 when the gap was owned).
        if me["cd_mg"] > 1.5 and (en["cd_mg"] < 1.2 or en["cd_mg"] > 1.85 or
                                  (min_cpa[0] < 1.5 and
                                   min_cpa[1] < 0.5)) and \
                not (desperate or kill) and not post40 and \
                not os.environ.get("VULTURE_NO_DRIFT"):
            for i in range(NDIR):
                px = mex + CANDS[i][0] * SPEED * 0.30
                py = mey + CANDS[i][1] * SPEED * 0.30
                dn = math.hypot(px - enx, py - eny)
                if dn < 4.0:
                    scores[i] -= (4.0 - dn) * 180.0
        # symmetric-reload brake: the C gain credits closing whenever their
        # cd > 0.55 ("gun down"), but a schedule-locked knife-dweller with
        # a full fan fires precisely into our reload — closing while BOTH
        # guns sit cold converts the exchange into their signature even
        # trade (traced vice 789925285 t=35.0: closing at cd 1.88-vs-1.87
        # ate 180 of bracket-chip at 2.0 u).  Cancel the credit inside
        # exchange range until our gun is materially back.
        if me["cd_mg"] > 1.1 and en["cd_mg"] > 0.55 and \
                not (desperate or kill):
            # post-40 the brake yields to the bleed race (see the tariff note)
            brk = 150.0 if not post40 else 55.0
            for i in range(NDIR):
                px = mex + CANDS[i][0] * SPEED * 0.5
                py = mey + CANDS[i][1] * SPEED * 0.5
                dn = math.hypot(px - enx, py - eny)
                if dn < 2.6:
                    scores[i] -= (2.6 - dn) * brk
        # corner seal (ground control): when their options are few, our best
        # move is to occupy the lane they want to escape through
        if en_cornered and dist < 9.0:
            seal_x, seal_y = enx + esc_x * 2.5, eny + esc_y * 2.5
            term = 0.0
            for i in range(NDIR):
                px = mex + CANDS[i][0] * SPEED * 0.25
                py = mey + CANDS[i][1] * SPEED * 0.25
                align = self._unit(seal_x - mex, seal_y - mey)
                scores[i] += (CANDS[i][0] * align[0] + CANDS[i][1] * align[1]) * 90.0
        # anti-spam standoff: while their missile lane is hot, hold the 7-9 u
        # band (our 17 u/s MG outranges their 9 u/s missiles) - refuse to close
        en_spamming = en["cd_ms"] < 1.5 or ms_inbound
        if (en_spamming or temporize or contain) and not zone_phase and \
                not desperate:
            hold = 8.5 if temporize else (9.5 if contain else 7.5)
            for i in range(NDIR):
                px = mex + CANDS[i][0] * SPEED * 0.7
                py = mey + CANDS[i][1] * SPEED * 0.7
                dn = math.hypot(px - enx, py - eny)
                if dn < hold:
                    scores[i] -= (hold - dn) * 120.0
        # desperate re-entry: a bleeding deficit is unwinnable from the
        # free zone — every candidate pays for refusing the interior
        # their-window drift (posture-level fire-then-step-out rhythm):
        # during our reload against a live fan, the mid-ring is still not
        # real dodging room (2 reaction decisions at 17 u/s) — drift OUT
        # and weave instead of hovering at bracket-lead range
        if me["cd_mg"] > 1.1 and en["cd_mg"] < 1.9 and \
                dist < 7.0 and not (desperate or kill):
            drf = 60.0 if not post40 else 25.0
            for i in range(NDIR):
                px = mex + CANDS[i][0] * SPEED * 0.5
                py = mey + CANDS[i][1] * SPEED * 0.5
                dn = math.hypot(px - enx, py - eny)
                if dn < 3.2:
                    scores[i] -= (3.2 - dn) * drf
        if desperate and bleeds:
            for i in range(NDIR):
                px = mex + CANDS[i][0] * SPEED * 0.35
                py = mey + CANDS[i][1] * SPEED * 0.35
                outside = max(abs(px) - zhx, 0.0) + max(abs(py) - zhy, 0.0)
                scores[i] -= outside * 260.0
        # ZONE CLAIM (traced rush 853163186 both sides, 48 s standoffs):
        # bleeding while outside the zone with NO lead to protect and the
        # enemy not contesting the interior is donating 50/s to a coin
        # flip - the L game was won 504/0 the moment the anti-stick freed
        # the legs, the R game still bled out 2.7/8.6 parked at max range
        # while the zone shrank to zero BETWEEN the two hulls.  The
        # interior is the whole argument: step in, the bleed differential
        # is +50/s until they follow (and a follower is a chaser the
        # knife logic already owns).  Excluded when the lead is worth
        # protecting (contain/holding/banked) or already covered by the
        # desperate re-entry above.  ESCAPE-FIRST PRECEDENCE: while the
        # anti-stick pin is live the legs are nullified (traced L8: the
        # claim's +x differential ~+980 at zhx=2.9 cancelled the press
        # penalty and re-armed the wall-grind that v7 had broken) - a
        # claim is worthless while displacement is zero, so it is OFF
        # for pin_n >= 2 and the anti-stick owns the candidate set.
        if bleeds and self._pin_n < 2 and \
                not (contain or holding or desperate or kill or
                     banked) and \
                max(abs(enx), abs(eny)) > max(abs(mex), abs(mey)) - 0.5:
            if os.environ.get("VULTURE_DBG"):
                print(f"VDBG-C claim t={t:6.2f} me=({mex:5.2f},{mey:5.2f}) "
                      f"en=({enx:5.2f},{eny:5.2f}) zhx={zhx:5.2f} zhy={zhy:5.2f} "
                      f"lead={mex * 0 + (me['hp'] - en['hp']):6.1f}", flush=True)
            for i in range(NDIR):
                px = mex + CANDS[i][0] * SPEED * 0.35
                py = mey + CANDS[i][1] * SPEED * 0.35
                outside = max(abs(px) - zhx, 0.0) + max(abs(py) - zhy, 0.0)
                scores[i] -= outside * 200.0
        # closed-zone desperate ring: the fight is a bleed race at 50/s
        # with zero interior — hold the 4-6 u band where their fans are
        # jink-dodgeable, keep the dash cadence free, land fans on
        # reload-race wins (see the post40 posture above)
        if desperate and post40:
            for i in range(NDIR):
                px = mex + CANDS[i][0] * SPEED * 0.5
                py = mey + CANDS[i][1] * SPEED * 0.5
                dn = math.hypot(px - enx, py - eny)
                if dn < 3.4:
                    scores[i] -= (3.4 - dn) * 300.0
        # warhead lane hard-line: while a guided round is cpa-deep the
        # candidates must keep legs — traced (striker 73971900): the
        # kill-dash fired correctly at tt=0.33, then approach+weave walked
        # us straight back into the blast lane and the 400 landed anyway.
        # A dash clears 3.75 u; drift can hand it all back in 0.3 s.
        if missiles and ms_cpa[0] < 1.6:
            for mb in missiles:
                for i in range(NDIR):
                    fx = mex + CANDS[i][0] * SPEED * 0.45
                    fy = mey + CANDS[i][1] * SPEED * 0.45
                    tt2, dd = self._cpa(mb[0], mb[1], mb[2], mb[3], fx, fy)
                    if dd < 1.2:
                        scores[i] -= (1.2 - dd) * 1200.0
        # warhead × inner-wall bail: the guided dive detonates on wall
        # contact (wall.OnHit fires the radius-1.0 blast) — hugging an
        # inner lintel while a warhead chases converts a survivable cross
        # into a 400 (traced striker 789925285 t=13.6-14.1: kill-dash
        # fired, then we re-inched onto the (2.5,2.0) slab and the blast
        # landed).  While a live warhead closes, pay doubly to leave
        # every wall's detonation corridor.
        if ms_inbound:
            bail_walls = BORDER_SLABS + [o for o in obb if o[6] == 0.0]
            for i in range(NDIR):
                px = mex + CANDS[i][0] * SPEED * 0.45
                py = mey + CANDS[i][1] * SPEED * 0.45
                for o in bail_walls:
                    g = _wall_gap(px, py, o)
                    if g < 0.9:
                        scores[i] -= (0.9 - g) * 500.0
        # corral escape: the border strip is a killing pen when the fight is
        # close (traced rush 285080862: banked 540 lead, dash landed pinned
        # at the top border y=7.3, hull-push + knife chips + a warhead =
        # dead inside 1.3 s while the C border term stayed flat exactly at
        # the strip boundary).  In the strip with their fan/warhead live and
        # the fight inside 3.5: pay strip-dwellers hard, reward the inward
        # candidates.  Zone-gated: once the zone shrinks under the strip the
        # bleed logic already owns the geometry.
        in_strip = abs(mey) > 6.4 or abs(mex) > 11.8
        # LONG-RANGE strip dwell is the same pen: standing at 5-6 u on the
        # strip while their gun cycles = free fans with the wall at our
        # back and no dodge room (traced feinter 404001616 t=2.9-3.2:
        # pinned at x=-11, four fans landed 240, gun cold the whole time).
        # Any dist, whenever their burst is live or a warhead lane exists.
        if in_strip and not (desperate or kill) and \
                (en["cd_mg"] < 1.9 or ms_inbound or bleeds) and \
                (not zone_active or (zhx > 10.5 and zhy > 6.2)):
            for i in range(NDIR):
                px = mex + CANDS[i][0] * SPEED * 0.45
                py = mey + CANDS[i][1] * SPEED * 0.45
                depth = max(abs(px) - 11.8, 0.0) + max(abs(py) - 6.4, 0.0)
                if depth > 0.0:
                    scores[i] -= (0.6 + depth) * 420.0
                else:
                    scores[i] += 140.0
        # enemy-fence flank: their picket on our fan lane mutes BOTH sides
        # (a picket stops bullets regardless of owner) — vs a stationary
        # camper the standoff is a pure stall (traced farmer 285080862
        # t=3-27: 24 s at d=5-7 with cd_mg=0.00 and every missile dying on
        # a fresh picket; 1000/1000 into the closure knife, race lost on
        # stray hits).  Walk the arc: reward candidates from which the fan
        # corridor is clear — circling converts the siege into free fans.
        if not fan_clear and 2.3 < dist < 13.0 and me["cd_mg"] < 1.2 and \
                espeed < 8.0:
            for i in range(NDIR):
                px = mex + CANDS[i][0] * SPEED * 0.45
                py = mey + CANDS[i][1] * SPEED * 0.45
                if not corridor_blocked(
                        px + me["ax"] * 0.7, py + me["ay"] * 0.7,
                        enx - ux * 0.25, eny - uy * 0.25,
                        obb, 0.35 + 0.07 * dist):
                    scores[i] += 150.0
        # ANTI-STICK: when the commanded motion has been nullified by a
        # wall/hull pin, the candidate whose direction we keep re-pressing
        # is exactly the one that produced nothing - tax it, and pay for
        # anything that predicts real displacement (tangential slide rounds
        # the slab end; back-off breaks an enemy hull-push).  Feedback beats
        # geometry: the C collision term is positional and cannot know +x
        # died (traced rush 853163186 L/R, farmer/rush 285080862 border
        # pins - same null-displacement signature).
        # trigger at 4 (was 2): a 1-2 tick wall GRAZE is not a pin -
        # distorting the knife dance on transient nullifications cost
        # harasser 359231235 R the whole match (NO_STICK flips it to
        # 844/0).  A real pin saturates to 10 inside 0.3 s; 4 = 0.27 s
        # of sustained nullification.
        if self._pin_n >= 4 and not os.environ.get("VULTURE_NO_STICK"):
            bx, by = self._pin_dir
            for i in range(NDIR):
                c = CANDS[i][0] * bx + CANDS[i][1] * by
                if c > 0.35:
                    scores[i] -= (c - 0.35) * (350.0 + 200.0 * min(self._pin_n, 6))
                elif c > -0.2:
                    scores[i] += 130.0      # tangential: slide around the end
                else:
                    scores[i] += 220.0      # back-off: break the contact
        # ZONE FLOOR: the engine bleeds 50 HP/s from the instant the hull's
        # centre crosses the rect edge - the largest sustained rate in the
        # game after a direct warhead, and it ignores every other argument.
        # Weighted zone terms (claim, desperate re-entry) can be outvoted by
        # band/dodge/retreat terms; near or outside the edge the candidate
        # set is restricted to margin-restoring directions instead.  A live
        # warhead cpa keeps precedence (its dodge owns the i-frames and the
        # ladder already re-enters afterwards).
        _zf_on = not os.environ.get("VULTURE_NO_ZONEFLOOR")
        _ss_on = not os.environ.get("VULTURE_NO_SPLASH")
        if zone_active and not ms_due and _zf_on:
            _out_now = (max(abs(mex) - zhx, 0.0) + max(abs(mey) - zhy, 0.0))
            if _out_now > -0.25:
                _gain = []
                for i in range(NDIR):
                    _px = mex + CANDS[i][0] * SPEED * 0.5
                    _py = mey + CANDS[i][1] * SPEED * 0.5
                    _out = max(abs(_px) - zhx, 0.0) + max(abs(_py) - zhy, 0.0)
                    _gain.append(_out_now - _out)
                if max(_gain) > 0.05:
                    for i in range(NDIR):
                        if _gain[i] <= 0.0:
                            scores[i] -= 1e9
                # closed floor (zhx/zhy -> 0): nothing restores margin -
                # pay by penetration depth so the fight happens over the
                # arena centre, not in a corner (the 40 s+ race is won on
                # position quality, not on who reached the wall first).
                elif max(_gain) <= 0.0 and zhx < 1.0:
                    for i in range(NDIR):
                        _px = mex + CANDS[i][0] * SPEED * 0.5
                        _py = mey + CANDS[i][1] * SPEED * 0.5
                        scores[i] -= (abs(_px) + abs(_py)) * 120.0
        # SPLASH STANDOFF: an armed warhead's blast is flat 400 within a
        # 1.0 u trigger (engine: aoe collider + hull = ~1.4 reach) - a
        # fence that eats the direct hit still detonates ON the lane, and
        # candidates that end the step beside the detonation point pay the
        # splash anyway.  Price the predicted detonation position.
        for _mb in (missiles if _ss_on else []):
            if len(_mb) > 4 and _mb[4] < 0.5:
                continue          # unarmed rounds cannot detonate (fizzle on contact)
            _md = math.hypot(_mb[0] - mex, _mb[1] - mey)
            if _md > 6.0:
                continue
            _mt = min(_md / MISSILE_SPEED, 0.5)
            _mx = _mb[0] + _mb[2] * _mt
            _my = _mb[1] + _mb[3] * _mt
            for i in range(NDIR):
                _px = mex + CANDS[i][0] * SPEED * 0.5
                _py = mey + CANDS[i][1] * SPEED * 0.5
                _d2 = (_px - _mx) ** 2 + (_py - _my) ** 2
                if _d2 < 1.5 ** 2:
                    scores[i] -= (1.5 - math.sqrt(_d2)) * 400.0
        best = max(range(NDIR), key=lambda i: scores[i])
        movx, movy = CANDS[best]
        self._pin_cmd = (movx, movy)
        if os.environ.get("VULTURE_DBG"):
            _top = sorted(range(NDIR), key=lambda i: -scores[i])[:5]
            _ts = " ".join(f"({CANDS[i][0]:+.2f},{CANDS[i][1]:+.2f}):{scores[i]:.0f}" for i in _top)
            print(f"VDBG-S t={t:6.2f} best=({movx:+.2f},{movy:+.2f}) {_ts}", flush=True)

        # self-mute rescue: a standing OWN picket on our muzzle line eats
        # every fan we fire for its whole 10 s life — measured 1.3 s of
        # cd_mg=0.00 with the enemy in band range.  When our lane is blocked
        # by type-2 obbs, slide perpendicular to reopen it.
        if me["cd_mg"] <= 1.2:
            own_obs = [o for o in obb if o[6] == 2]
            if own_obs and corridor_blocked(
                    mex + me["ax"] * 0.7, mey + me["ay"] * 0.7,
                    enx - ux * 0.25, eny - uy * 0.25, own_obs, 0.20):
                for i in range(NDIR):
                    scores[i] += abs(CANDS[i][0] * uy - CANDS[i][1] * ux) * 55.0
        # wall-pin missile: enemy hugging a wall we can level with — the
        # warhead detonates on wall contact at their projection and the
        # radius-1.0 blast + picket-kill CROSS the wall (see _wall_pin;
        # blocked corridors don't stop it, contact standoff does)
        pin = _wall_pin(enx, eny, mex, mey, obb)
        # warhead-economy launch gate: NEVER launch while an enemy warhead
        # is airborne unless the race is already mathematically lost.
        # Traced harasser 101000404: t=23.4-25.2 we spent ALL SEVEN weapon
        # windows (missile-dash-fan-shield-dash-missile-dash) inside one
        # reload of theirs; their guided round, up since 24.6, re-steered
        # onto our live spot and landed 600 direct with every defense on
        # cooldown.  Guided rounds converge late - instantaneous cpa gates
        # cannot vouch for a lane that will not stay put.  One warhead in
        # the air at a time is a HARD rule now.
        _ms_gate = ((not missiles or desperate or kill)
                    and not en_ms_imminent and not en_ms_fresh)
        # KNIFE WARHEAD: the launch ladder's standoffs (camp gate 1.9,
        # HUNT 1.9/0.85) all assume range - at knife every gate is shut
        # and the tube stays holstered through the endgame (traced
        # harasser 977028012 t=37.1-38.7: behind 234/529, cd_ms=0.00 for
        # 2 full seconds at dist 0.5-0.9, the 600 that wins the race
        # never left the tube).  Behind on the ledger the direct 600 IS
        # the win condition; the blast may catch us too - worst case a
        # draw, which beats the loss (variance is the asset).
        if zone_phase and lead < -60.0 and dist < 3.4 and \
                me["cd_ms"] <= 1e-6 and not our_ms and _ms_gate and \
                en["hp"] <= 650.0 and \
                (me["hp"] > 430.0 or desperate or dist >= 2.2):
            if os.environ.get("VULTURE_DBG"):
                print(f"VDBG-KW t={t:.2f} d={dist:.2f} lead={lead:.0f} "
                      f"enhp={en['hp']:.0f} mehp={me['hp']:.0f}", flush=True)
            self.last_ms_t = t
            return (movx, movy, aimx, aimy, mg, 1, sh, da)
        # CAMPED-CAMPER WARHEAD: a static enemy inside a shrinking zone is
        # a fixed point - the guided round converges on them for free while
        # they bleed (traced harasser 344952092 t=35.5-41.4: they camped at
        # (-0.4,0.2), d 2.0-2.2, with a +300 ledger lead and let the zone
        # race us down; our tube sat cd_ms=0.00 for 6 s because the zone
        # gate opens at t>=39 AND the 0.85 launch standoff needs
        # dist>=2.24 - their camp spot sat exactly under both).  Behind on
        # the ledger, variance is the only asset (mirror doctrine): fire
        # through the camp window; the standoff is the raw arming margin.
        if zone_phase and lead < -60.0 and espeed < 1.0 and dist >= 1.9 and \
                me["cd_ms"] <= 1e-6 and not our_ms and _ms_gate and \
                (en["cd_sh"] > 0.25 or me["cd_mg"] <= 0.15):
            if os.environ.get("VULTURE_DBG"):
                print(f"VDBG-CAMP t={t:.2f} d={dist:.2f} lead={lead:.0f} "
                      f"espd={espeed:.2f}", flush=True)
            self.last_ms_t = t
            return (movx, movy, aimx, aimy, mg, 1, sh, da)
        # FENCE-CRACKER: vs a shield-spammer the picket eats every fan —
        # traced turtle 328980572 t=28-37 (fresh-seed RR loss): knife range,
        # +120 ledger lead, their shield re-cast on a ~1.2 s cycle absorbed
        # 9 s of fans at 12 hp/s while the zone clock burned the lead away,
        # and cd_ms sat 0.00 the whole time because every launch gate above
        # requires being BEHIND.  The warhead IS the fence answer (direct
        # 600 through it, or the blast kills the picket outright); this is
        # ledger conversion, not desperation — it fires when AHEAD too.
        # Self-blast guard: detonation lands on their hull or picket near
        # face, so we stand off >= 3.0 (blast r 1.0 + hull margins).
        if (self.pt["en_sh"] >= 2 and 3.0 <= dist <= 6.8
                and me["cd_ms"] <= 1e-6 and not our_ms and _ms_gate
                and any(o[6] == 1 for o in obb)):
            if os.environ.get("VULTURE_DBG"):
                print(f"VDBG-FENCE t={t:.2f} d={dist:.2f} lead={lead:.0f} "
                      f"ensh={self.pt['en_sh']}", flush=True)
            self.last_ms_t = t
            return (movx, movy, aimx, aimy, mg, 1, sh, da)
        if pin is not None and me["cd_ms"] <= 1e-6 and not our_ms and \
                _ms_gate:
            aimx, aimy = self._unit(pin[0] - mex, pin[1] - mey)
            self.last_ms_t = t
            return (movx, movy, aimx, aimy, mg, 1, sh, da)

        # ---------------- HUNT: shepherd + picket buster + kill-shot --------
        if (not zone_phase or t >= 39.0 or desperate) and me["cd_ms"] <= 1e-6 and \
                dist * 0.85 >= 1.9 and not our_ms and _ms_gate:
            # (launches only while OUR lane is clear of their warheads;
            # see _ms_gate above - a shield tanks one, a fan detonates the
            # next, the dash guards the remainder, but none of that is
            # available if we spent the windows ourselves)
            # (no overlap: one round in the air at a time — a second launch
            # before the first resolves was measured as pure waste)
            # shepherd denial on their dash-in (HP-gated, self-blast-guarded)
            if en_moving_in and me["hp"] > 460 and dist < 7.0:
                landx = enx + en["vx"] * (dist / max(espeed, 1.0)) * (dist - 1.05) / MISSILE_SPEED
                landy = eny + en["vy"] * (dist / max(espeed, 1.0)) * (dist - 1.05) / MISSILE_SPEED
                land_d = math.hypot(landx - mex, landy - mey)
                if land_d > 2.2:
                    self.last_ms_t = t
                    return (movx, movy, aimx, aimy, mg, 1, sh, da)
            if desperate:
                # inflict damage or lose: the zone gate opens here too —
                # when the race is mathematically lost the warhead IS the
                # win condition (traced: cd_ms=0.00 throughout a 12 s
                # bleed-out vs a camping farmer: one direct hit flips it)
                self.last_ms_t = t
                return (movx, movy, aimx, aimy, mg, 1, sh, da)
            # picket buster (kill window: from ram range too — their fence
            # only needs one missile of the hole before our next fan).
            # Kill-state economy: two bullets finish a <=130 hull, so never
            # spend the finishing reload on a fence-eaten warhead (traced
            # cross 1191419 t=26.4: missile at cd_mg=0.95, their reply
            # warhead landed with our gun 0.25 s from the shoot-down)
            if not front_clear and (4.5 <= dist <= 11.0 or (kill and dist >= 2.4)) and \
                    not (kill and me["cd_mg"] < 1.2) and \
                    not (bleed_race_ours and kill) and \
                    not (kill and dist < 4.0 and en["cd_mg"] < 0.5) and \
                    not (kill and dist < 4.5 and
                         any(self._cpa(b[0], b[1], b[2], b[3],
                                       mex + aimx * dist * 0.5,
                                       mey + aimy * dist * 0.5)[0] < 0.5
                             and self._cpa(b[0], b[1], b[2], b[3],
                                           mex + aimx * dist * 0.5,
                                           mey + aimy * dist * 0.5)[1] < 0.45
                             for b in bullets)) and \
                    abs(aimx * uy - aimy * ux) < 0.55 and (aimx * ux + aimy * uy) > 0:
                self.last_ms_t = t
                return (movx, movy, aimx, aimy, mg, 1, sh, da)
            # corridor kill-shot -> arm the crossfire window: stream bullets
            # onto their escape lane while the missile forces them to move
            if front_clear and 5.0 <= dist <= 14.0 and \
                    (aimx * ux + aimy * uy) > 0.85 and \
                    abs(aimx * uy - aimy * ux) < 0.40:
                self.cf_until = t + 0.9
                self.last_ms_t = t
                return (movx, movy, aimx, aimy, mg, 1, sh, da)

        # ---------------- shields ----------------
        shield_wanted = False
        sh_branch = "none"
        s_aim = (aimx, aimy)
        # shield priority: a guided warhead due inside 1.2 s outranks the
        # fan fence - its distance reading is untrustworthy (it re-steers
        # onto our live spot in the last 0.3 s), so the fence must not be
        # queued behind a burst that only LOOKS more urgent
        # TUBE-EMPTY HOLD: when their warhead tube is <=0.35 from open,
        # an arriving fan is COVER for the round (rush's crossfire identity:
        # fan first, guided round in the same lane behind it).  The round
        # is invisible from launch to impact at close range - the only
        # signal is cd_ms - and 60-120 of fan never outweighs a 600
        # warhead (traced rush 1041243001 t=29.0: bullets-first spent the
        # fence on a harmless fan 0.27 s before the warhead read cpa 0.05
        # dead-on; 400 direct on a cold shield).  Yield the fence to the
        # tube; pre-fence below takes it (soon-knob keeps the gate
        # contiguous over the dead zone).
        _tube_hot = (self._en_ms_ever and en["cd_ms"] <= 0.35
                     and dist < 7.0 and not (desperate or kill))
        if (min_cpa[0] < 1.2 and min_cpa[1] < 0.55 and dist >= 1.6
                and not ms_due and not _tube_hot):
            # BULLETS FIRST: a fan arriving inside 0.55 s kills before any
            # warhead lane resolves - and when a far-lane missile reads
            # cpa>2.8 with tt<1.5, the old ordering vetoed the bullet fence
            # entirely (traced harasser 101000404: 700 dmg of fans landed
            # with cd_sh=0.00 because the ms branch held priority)
            shield_wanted = True
            sh_branch = "bullets-first"
            s_aim = (self._unit(corr_x / corr_n - mex,
                                corr_y / corr_n - mey) if corr_n
                     else (ux, uy))
        elif missiles and (ms_cpa[1] < 1.2 or (ms_conv and ms_dist < 4.5)) \
                and ms_cpa[0] < 2.8:
            # fence-tanks the warhead — and it must go up EARLY: a guided
            # round dives onto our live spot in the last 0.3 s (traced:
            # a fence raised at tt=0.27 was curved around; the instant a
            # launch reads convergent, spawn the plane at the intercept)
            shield_wanted = True
            sh_branch = "warhead-fence"
            for mb in missiles:
                if self._cpa(mb[0], mb[1], mb[2], mb[3], mex, mey) == ms_cpa:
                    s_aim = self._unit(mb[0] + mb[2] * 0.25 - mex,
                                       mb[1] + mb[3] * 0.25 - mey)
        elif (en_ms_imminent or en_ms_fresh or en_ms_soon) and dist < 6.0 and \
                (en["ax"] * ux + en["ay"] * uy) > 0.7 and front_clear:
            # pre-fence the loaded tube: a close warhead is unfenceable after
            # it appears (1 decision of warning), so the fence must already
            # be standing on their bore line when the trigger is pulled.
            # The picket outlives the launch (10 s life vs 2 s reload) and
            # still blocks the burst behind it - it is insurance, not a spend.
            shield_wanted = True
            sh_branch = "pre-fence"
            s_aim = (ux, uy)
        elif (corr_n >= 2 and min_cpa[0] < 1.2 and min_cpa[1] < 0.75 and not ms_inbound
                and dist >= 1.6):
            # (knife range: a fence is legal again — the self-mute rescue
            # overlay reopens our own lane, and the spawn @2.0 covers their
            # burst out to ~1.4 past us; below 1.12 bullets spawn inside
            # our hull and NOTHING blocks them
            # widened from (3, 1.05, 0.55): measured 400-600 dmg per match
            # taken from fan scatter our old thresholds ignored entirely
            shield_wanted = True
            sh_branch = "corr-fence"
            s_aim = self._unit(corr_x / corr_n - mex, corr_y / corr_n - mey)
        elif burst_period > 1.2 and dist < 11.0 and front_clear and \
                en["cd_mg"] > burst_period - 0.35 and \
                (en["ax"] * ux + en["ay"] * uy) > 0.8:
            shield_wanted = True
            sh_branch = "burst-fence"
        elif (holding or temporize) and dist >= 4.5 and \
                dist < 12.0 and front_clear and \
                (en["ax"] * -ux + en["ay"] * -uy) > 0.85:
            # Brewenn temporize: fence in their bore line while winning the race
            shield_wanted = True
            sh_branch = "temporize"
            s_aim = self._unit(enx + en["ax"] * 3.0 - mex, eny + en["ay"] * 3.0 - mey)
        elif t - self.last_mg_t < 1.4 and 4.4 < dist < 6.0 and \
                1.0 < t - self.last_mg_t and en["cd_mg"] < 1.0 and \
                (en["ax"] * -ux + en["ay"] * -uy) > 0.85:
            # reply-shield tempo: fence their counter-burst window right
            # after we fired at close range
            shield_wanted = True
            sh_branch = "reply-shield"
            s_aim = (en["ax"], en["ay"])

        sh = 0
        # FENCE DISCIPLINE (spawn census, 3 seeds vs mva_2: warhead-fence
        # was 22/35 picket spawns, 16 of them with our gun LOADED; MG census
        # same seeds: 578 gun-ready aligned in-range decisions, the fan-lane
        # blocker was a SHIELD in 87% - own picket alone 186, both 312,
        # enemy alone 2).  A picket lives 10 s; the visible round it answers
        # lives ~1.5 s.  Met with a fence while our gun is loaded, the
        # picket keeps taxing the muzzle lane long after the round is gone
        # (7.3 such pickets/match ~ 73 picket-seconds of self-mute).  The
        # loaded-gun answers are the fan (shoot-down detonates the round at
        # >2.2 u) and the dash (i-frames on the final dive); the fence is
        # the reload-time answer.  Class principle, opponent-agnostic:
        # match the defense's cost to the threat's duration.
        if sh_branch == "warhead-fence" and not (ms_due or me["cd_mg"] > 0.9):
            shield_wanted = False
        if shield_wanted and me["cd_sh"] <= 1e-6:
            sh = 1
            aimx, aimy = s_aim
            mg = 0        # a fresh fence would self-mute our own fan
            if os.environ.get("VULTURE_MGCENSUS"):
                print(f"VDBG3 t={t:.2f} shSPAWN br={sh_branch} d={dist:.2f} "
                      f"mymg={me['cd_mg']:.2f} enmg={en['cd_mg']:.2f} "
                      f"enms={en['cd_ms']:.2f}", flush=True)

        # ---------------- MG ----------------
        mg = 0
        # WARHEAD SHOOT-DOWN: bullets detonate warheads (ballistic chain).
        # Doctrine: their missiles are a schedule — the fence tanks the
        # first, the fan detonates the next (only while our fence is on cd
        # and the round is still > 2.2 u away: detonation AOE is 1.0 + hull).
        # INTERCEPT LEAD (traced rush 853163186 R: warhead #2 fired ~31.9,
        # gun live 33.0, round ~5 u out at radial 9 — the fixed 0.25 s lead
        # aimed at where the round HAD BEEN, the burst washed past, and the
        # gun was cold for the dive).  Solve the closing triangle: a bullet
        # at 17 u/s meets a round closing at radial r after md/(17+r) s,
        # so lead the aim by the round's own velocity over that time.  A
        # detonation at md>2.2 puts the r=1.0 blast out of our hull's
        # reach — the 400/600 simply never happens.
        ms_tar = None
        ms_tar_aim = None
        # BLEED-RACE HOLD, time-capped: a fan fired while their dash is
        # loaded is a free loss IF they actually dash it (traced harasser
        # 202000808: ahead 94/78, fan dodged, reply 63.3).  But an
        # uncapped hold is a deathlock - harasser 871110164 t=40.0-40.4:
        # mutual-ready at dist 1.7-2.2, their dash stayed loaded, we bled
        # 3.3/tick for 0.5 s and then fired into their 123 reply anyway.
        # Their dash staying loaded through the cap is information: they
        # are not the dodging kind this cycle - fire (first mover at
        # knife-band wins the exchange, an even trade signed AHEAD wins
        # the bleed race).
        _br_hold = (bleed_race_ours and dist >= 1.6 and
                    en["cd_da"] <= 0.12)
        if _br_hold:
            if self._brh_t0 is None:
                self._brh_t0 = t
            _br_hold = (t - self._brh_t0) < 0.40
        else:
            self._brh_t0 = None
        if missiles and me["cd_mg"] <= 1e-6 and not our_ms and sh == 0:
            # (fence-first used to gate this on cd_sh>0; under fence
            # discipline the loaded-gun shoot-down IS the first answer
            # when the fence is withheld, so only a fence fired this tick
            # keeps the gun holstered)
            best_sc = -1e18
            for mb in missiles:
                md = math.hypot(mb[0] - mex, mb[1] - mey)
                if md > 7.0 or md < 2.2:
                    # FIRE WINDOW (traced rush 853163186 R: a 12.9 u burst
                    # gave the round 0.5 s of guidance to bend off the
                    # straight-line lead - ROTATION_MAX_STEP is 0.04 rad/
                    # frame = 2.4 rad/s, so a long intercept is a coin
                    # flip; at md<=7 the window is 0.27 s and the burst
                    # still covers the whole final approach).  Hold the
                    # fan; the round needs (md-2.2)/9 s to reach us and
                    # our cd is 2.0 - the window cannot be missed.
                    continue
                rx, ry = mex - mb[0], mey - mb[1]
                rl = math.hypot(rx, ry) or 1.0
                rad = (mb[2] * rx + mb[3] * ry) / rl
                if rad < 1.0:
                    continue            # not approaching: fence/dash own it
                ti = md / (BULLET_SPEED + rad)
                if ti > 1.3:
                    continue
                sc = (14.0 - md) * 100.0 + rad * 50.0
                if sc > best_sc:
                    best_sc = sc
                    ms_tar = mb
                    ms_tar_aim = (mb[0] + mb[2] * min(max(ti, 0.08), 1.2),
                                  mb[1] + mb[3] * min(max(ti, 0.08), 1.2))
        if ms_tar is not None:
            aimx, aimy = self._unit(ms_tar_aim[0] - mex,
                                    ms_tar_aim[1] - mey)
            mg = 1
            self._msd_lock = True
            self.last_mg_t = t
            self.pt["my_mg_t"].append(t)
        elif getattr(self, "_msd_lock", False):
            # STREAM LOCK: the 10-bullet burst emits over 0.5 s reading
            # Tank.LastDirection AT EACH EMIT TICK - if the aim reverts to
            # the enemy after the first bullets, the stream bends off the
            # round's lane mid-burst.  While the burst is live, keep the
            # aim solved on the approaching round so every bullet sweeps
            # the intercept corridor.
            if t - self.last_mg_t < 0.55 and missiles and not our_ms:
                _lmb, _lbest = None, -1e18
                for mb in missiles:
                    md = math.hypot(mb[0] - mex, mb[1] - mey)
                    if md < 2.0 or md > 12.0:
                        continue
                    rx, ry = mex - mb[0], mey - mb[1]
                    rl = math.hypot(rx, ry) or 1.0
                    rad = (mb[2] * rx + mb[3] * ry) / rl
                    if rad < 0.5:
                        continue
                    ti = min(max(md / (BULLET_SPEED + rad), 0.08), 1.2)
                    sc = (12.0 - md) * 100.0 + rad * 50.0
                    if sc > _lbest:
                        _lbest, _lmb = sc, (mb, ti)
                if _lmb is not None:
                    _mb, _ti = _lmb
                    aimx, aimy = self._unit(_mb[0] + _mb[2] * _ti - mex,
                                            _mb[1] + _mb[3] * _ti - mey)
                else:
                    self._msd_lock = False
            else:
                self._msd_lock = False
        # KNIFE EXCHANGE-RATE BRAKE: a fan fired at 2.3-4.0 u at a knife
        # dancer is structurally dodgeable (bullets need 0.15 s to cross
        # 1.5+ u) - spending there donates the reload window and their
        # identity punishes a cold gun in the band (traced harasser
        # 1045897814 t=31.2: fan spent at d 3.3, dodged whole, then two
        # reply fans +240 while we drifted in at 1.5-1.9 cold).  Hold the
        # shot at mid-knife range until THEIR window opens, or close to
        # point-blank behind it (brake clause sits below).
        # BLEED-RACE HOLD, time-capped: a fan fired while their dash is
        # loaded is a free loss IF they actually dash it (traced harasser
        # 202000808: ahead 94/78, fan dodged, reply 63.3).  But an
        # uncapped hold is a deathlock - harasser 871110164 t=40.0-40.4:
        # mutual-ready at dist 1.7-2.2, their dash stayed loaded, we bled
        # 3.3/tick for 0.5 s and then fired into their 123 reply anyway.
        # Their dash staying loaded through the cap is information: they
        # are not the dodging kind this cycle - fire (first mover at
        # knife-band wins the exchange, an even trade signed AHEAD wins
        # the bleed race).
        # DODGE-ENVELOPE LICENSE (see the veto inside): the fan is a beam
        # that flies dist/17 s; a fast target with its dash loaded clears
        # it whole (jink flips every 2 frames around the lead mean, the
        # dash adds 3.75 u of escape).  Landing evidence over 3 traced
        # matches: every landed fan on EITHER side was fired from <=3.5 u;
        # mid-range fans into a loaded dash landed ~0 while donating the
        # reload window.  Beyond 2.8 u, fire only into a spent dodge (or
        # a target that cannot use one: slow, cornered) - otherwise hold
        # and let the approach spend the reload gap; desperate/bleeding
        # states keep variance as the asset.
        elif sh == 0 and me["cd_mg"] <= 1e-6 and dist < 17.0 and \
                (fan_clear or dist < 1.3 or
                 (dist < 2.3 and en["cd_mg"] > 1.5) or
                 # KNIFE-RACE FIRST MOVER: in the closed zone their fan is
                 # coming regardless (they fire on cd - waiting does not
                 # prevent the reply, it only hands them the first hit).
                 # Bullets land in dist/17 s; first fire wins the exchange
                 # and an even trade signed AHEAD wins the bleed race.
                 # (traced harasser 871110164 t=40.0-40.4: gun ready 7
                 # decisions at dist 1.7-2.0, held for en cd>1.5 while
                 # their cd 0.5 ticked down, fired 40.47 into their 123
                 # reply, 266->143 - the +20 lead bled to a loss.)
                 (bleeds and dist < 2.3 and en["cd_mg"] < 0.60) or
                 # BLEED FIRST-MOVER AT MID-KNIFE: holding fire while we
                 # bleed is a signed donation at ANY range the fan still
                 # catches (traced cross 720074531 t=38.13-38.33: gun
                 # ready, mgBLK g1=0 at dist 2.34-2.94, bleeding 3.3 per
                 # decision while behind - the reply fired at 38.73 and
                 # the 120/62.5 exchange ended us).  Behind on the ledger
                 # the even trade is a draw, not a loss; the dash-dodge
                 # case is owned by the 2.3-4.0 brake below (their
                 # espeed>=6 keeps this clause honest).
                 (bleeds and lead < 0.0 and dist < 3.4)) and \
                not (2.3 <= dist < 4.0 and en["cd_mg"] <= 0.35 and
                     espeed >= 6.0 and d_trend > -0.6 and
                     not (kill or desperate)) and \
                not _br_hold and \
                not (2.8 <= dist < 6.0 and en["cd_da"] <= 0.20 and
                     espeed >= 3.0 and not en_cornered and
                     not (kill or desperate or bleeds)) and \
                espeed < 24.0 and (
                    (aimx * ux + aimy * uy) >
                    (0.80 if (dist < 2.0 and (kill or bleed_race_ours))
                     else self.mg_align)):
                # CHANNEL TRIGGER note (A/B'd out vs a hard dodger: extra
                # fans at a 0.62 aim-channel land ~0 and starve the shoot-
                # down stream of its reload window - traced mva2 777 block).
            # reload-race gate (point-blank): inside the band an even
            # 60/60 fan exchange is a pure coin flip on the next reload —
            # and an even trade signed at equal HP loses mathematically
            # (traced stonewall 789925285: four 60/60 swaps t=35.8-36.0,
            # they won the last reload race).  Fire on: our post-fan exit
            # immunity covering their earliest reply (en cd > 0.35), or
            # the mutual-ready knife standoff (both guns live, they will
            # not blink first — their schedule waits in OUR reload window;
            # first fan to land ends the trade when their hp < 600), or
            # kill/desperate (variance is the asset).  A knife fan held
            # forever while both bleed 50/s is just losing slower.
            # bleed-race hold (new): in the closed-zone endgame with a HP
            # lead, a fan fired while THEIR dash is loaded is a free loss -
            # they dodge it whole and the reply lands on our cold gun
            # (traced harasser 202000808: ahead 94/78 at t=40.1, fan
            # dodged, reply 63.3, race flipped).  When the bleed race is
            # ours, make them spend the dash first; when it is not,
            # variance is the asset and we fire anyway.
            # BLEED-RACE FORCED FIRE: the mutual-ready veto's lead>-170
            # arm also created a deathlock - behind by 382 in the closed
            # zone, both guns live, dist 1.1-2.9, BOTH sat and bled
            # 50/s for 1.6 s (traced harasser 1045897814 t=41.9-43.5:
            # mg0 with cd_mg=0.00 every tick until dead at 17 hp).  The
            # veto protects even trades in the midgame, but in a bleed
            # race while BEHIND, refusing to fire is a guaranteed loss
            # and firing is the only line that can win: the reply may be
            # late or dash-spent, and an even trade is a draw, not a
            # loss.  When we bleed, variance is the asset.
            mg = 1
            self.last_mg_t = t
            self.pt["my_mg_t"].append(t)
        if me["cd_mg"] <= 1e-6 and mg == 0 and sh == 0 and \
                os.environ.get("VULTURE_MGCENSUS"):
            _adot = aimx * ux + aimy * uy
            _g1 = bool(fan_clear or dist < 1.3 or
                       (dist < 2.3 and en["cd_mg"] > 1.5))
            _g2 = bool(dist >= 2.3 or en["cd_mg"] > 0.35 or kill or
                       desperate or (en["cd_mg"] <= 1e-6 and
                                     (lead > -170.0 or bleeds)))
            _hold = bool(bleed_race_ours and dist >= 1.6 and
                         en["cd_da"] <= 0.12)
            _brk = bool(2.3 <= dist < 4.0 and en["cd_mg"] <= 0.35 and
                        espeed >= 6.0 and d_trend > -0.6 and
                        not (kill or desperate))
            _ns_en = sum(1 for o in obb if o[6] == 1.0)
            _ns_my = sum(1 for o in obb if o[6] == 2.0)
            print(f"VDBG3 t={t:.2f} mgBLK d={dist:.2f} g1={int(_g1)} "
                  f"g2={int(_g2)} hold={int(_hold)} brk={int(_brk)} "
                  f"adot={_adot:.3f} "
                  f"espd={espeed:.1f} lead={lead:.0f} bro={bleed_race_ours:d} "
                  f"enmg={en['cd_mg']:.2f} sh={_ns_my}/{_ns_en}", flush=True)

        # ---------------- dash doctrine ----------------
        dash_dir = None
        dash_branch = "none"
        dash_ready = me["cd_da"] <= 1e-6
        _bl = not os.environ.get("VULTURE_NO_BL")
        # PIN-ESCAPE DASH (traced rush 853163186 R endgame): the hull sat
        # wedged in the slab pocket x=7.3-7.6 (slabs (6.90,1.29) spanning
        # y -0.88..3.46 and (7.54,-2.41) spanning y -3.48..-1.34 - the
        # 0.46 u gap between them is narrower than the hull) for 21 s,
        # pin=10 the whole time: every walk candidate was nullified (the
        # anti-stick tangential slides also died - approach_w kept
        # re-selecting up-left presses into the slab) and ~1000 hp bled
        # away OUTSIDE the shrinking zone while the camper held the
        # interior.  Walking cannot clear a pocket in time; the dash's
        # 3.75 u is the only jump.  Scan the 24 directions: ray-cast the
        # dash path against walls + synthetic borders (a dash that hits a
        # wall re-pins - Tank.cs dash collides with Wall), keep free runs
        # >= 1.6 u, score landings by post-dash freedom (short moves that
        # stay wall-clear AND make progress toward the enemy) plus zone
        # re-entry.  Yields to a diving warhead (kill-dash owns the
        # i-frames there); beats bounce/evade/spam which are all blind to
        # geometry-nullified legs.
        _pin_esc = None
        if dash_ready and self._pin_n >= 4 and \
                not (ms_cpa[0] < 1.6 and not ms_spiral and ms_tar is None) and \
                not os.environ.get("VULTURE_NO_STICK"):
            _scan = obb + BORDER_SLABS
            _out_now = (max(abs(mex) - zhx, 0.0) + max(abs(mey) - zhy, 0.0)) \
                if zone_active else 0.0
            best_s = -1e18
            _d_now = dist
            for i in range(NDIR):
                dx, dy = CANDS[i]
                free = DASH_DIST
                for s in range(1, 16):
                    px = mex + dx * DASH_DIST * s / 15.0
                    py = mey + dy * DASH_DIST * s / 15.0
                    hit = False
                    for o in _scan:
                        # 0.30 = hull-overlap band: a dash SLIDING along a
                        # wall face (gap ~0.5) is legal progress; only a
                        # head-on hit (overlap) stops it (0.55 rejected the
                        # pocket's up-slide along the (6.9,1.3) slab face)
                        if _wall_gap(px, py, o) < 0.30:
                            hit = True
                            break
                    if hit:
                        free = DASH_DIST * (s - 1) / 15.0
                        break
                if free < 1.6:
                    continue
                lx = mex + dx * free * 0.92
                ly = mey + dy * free * 0.92
                # the landing must be LEGAL by the full application rule
                # (pinned lifts the zone-margin veto) - otherwise the
                # application veto re-routes the dash to the C-score
                # favorite, which inside a pocket is the wall-grind
                # direction itself (traced t=34.40: escape (+0.87,-0.50)
                # vetoed, fallback (−1,0) slammed the slab)
                if _landing_bad(lx, ly, en, me["cd_mg"] <= 1e-6, dist,
                                desperate, kill, zhx, zhy, zone_active,
                                obb, mex, mey, lead, t, pinned=True):
                    continue
                prog = 0
                for k in range(NDIR):
                    qx = lx + CANDS[k][0] * 0.7
                    qy = ly + CANDS[k][1] * 0.7
                    if abs(qx) > 13.2 or abs(qy) > 7.2:
                        continue
                    clear = True
                    for o in _scan:
                        if _wall_gap(qx, qy, o) < 0.55:
                            clear = False
                            break
                    if not clear:
                        continue
                    if CANDS[k][0] * ux + CANDS[k][1] * uy > 0.3:
                        prog += 1
                out_l = (max(abs(lx) - zhx, 0.0) + max(abs(ly) - zhy, 0.0)) \
                    if zone_active else 0.0
                # retreat tariff: 'freedom toward the enemy' from a landing
                # that ran AWAY is a lie (traced: (+0.87,-0.50) scored
                # prog=10 from a border-side landing 3.6 u farther out)
                ld_l = math.hypot(lx - enx, ly - eny)
                retreat = max(0.0, ld_l - _d_now - 1.0)
                sc = prog * 120.0 + free * 40.0 + (_out_now - out_l) * 80.0 \
                    - retreat * 250.0
                if os.environ.get("VULTURE_DBG") and sc > 150.0:
                    print(f"VDBG-E t={t:6.2f} dir=({dx:+.2f},{dy:+.2f}) "
                          f"free={free:.2f} prog={prog} ret={retreat:.1f} "
                          f"sc={sc:.0f}", flush=True)
                if sc > best_s:
                    best_s, _pin_esc = sc, CANDS[i]
            if best_s < 200.0:
                _pin_esc = None
            # ARMING WALK (engine-true, dash_probe2.py): Tank.cs runs
            # base.Update() (ability activation) BEFORE the movement read,
            # so a dash flies along the PREVIOUS decision's walk direction,
            # NOT the mov submitted with da=1.  Fire only when the last
            # walk already matches the escape direction; otherwise spend
            # this decision WALKING it (the anti-stick wants that anyway)
            # and fire the next decision.
            if _pin_esc is not None:
                if self._pes_dir is not None and \
                        self._pes_dir[0] * _pin_esc[0] + \
                        self._pes_dir[1] * _pin_esc[1] > 0.98:
                    pass                              # armed - fire
                else:
                    self._pes_dir = _pin_esc
                    _pin_esc = None                   # arm first
            else:
                self._pes_dir = None
        if dash_ready:
            if _pin_esc is not None:
                dash_dir = _pin_esc
                dash_branch = "pin-escape"
            elif (dist < 1.05 or (dist < 1.40 and me["cd_mg"] > 0.12)) \
                    and not ms_due and \
                    not (ms_hold and ms_dist < 4.0) and \
                    not (en["cd_mg"] < 0.70 and min_cpa[0] > 1.2 and
                         not (kill or desperate)) and \
                    not (self._en_ms_ever and
                         (en["cd_ms"] <= 0.35 or en["cd_ms"] > 1.0)):
                # bounce-lock / pre-band (bullets spawn inside our hull
                # below ~1.2).  Widened from (1.05-or-their-gun-down):
                # traced barrages shredded us 460-in-0.4 s at dist 0.7-1.1
                # with the dash idle.  We hold ONLY when our own fan is
                # on this edge or next-edge (me cd <= 0.12): fire the
                # unblockable strike, then the post-fan branch exits.
                # DASH CALENDAR (knife edition): the bounce spends the
                # dash 0.7 s - if their fan returns inside that window
                # (en cd < 0.70) we sit coverless at the exact tick their
                # band spawns inside our hull (traced harasser 9881733
                # t=37.73: bounce at en cd 0.48, their fan + mutual fan
                # landed 372-in at 38.33-38.80 with cd_da 0.18 - the
                # i-frame we needed was 0.16 s away).  Veto the bounce
                # when no wave is live (min_cpa clean); the preempt
                # branch below then owns the dash AT their fire tick.
                # LOADED-TUBE FACT: the en_ms_soon/fresh gates are
                # desperate-suppressed, but a YOUNG guided round (cd_ms
                # > 1.0 = first 1.0 s of flight, pre-arming, often
                # invisible) re-steers onto the dash exit - the bounce
                # hands the warhead a moving target in the open (traced
                # harasser 274455210 t=37.8: knife bounce at cd_ms~1.5,
                # 600 direct on the exit spot, 631->29, dead).  Engine
                # fact, not risk-aversion: no posture overrides it.
                dash_dir = (-ux, -uy)
                dash_branch = "bounce"
            elif ms_cpa[0] < 1.6 and not ms_spiral and ms_tar is None and \
                    (me["cd_sh"] <= 0.02 or
                     # one-decision reach: a round at radial r crosses
                     # 0.07*r u during the decision latency, so a static
                     # 1.4 u window is crossed BEFORE we can react
                     # (traced rush 1041243001 t=38.47: msd 1.52 rad 8.9
                     # held, blast at 38.60, dash still ready)
                     ms_dist < 1.4 + 0.07 * min(ms_rad, 13.0) or
                     (_bl and ms_cpa[0] < 1.0)) and \
                    (ms_cpa[1] <= 0.15 and ms_dist < 4.6 or
                     (ms_conv and
                      (ms_dist < 1.2 or
                       # one-decision honesty: a diving round (rad ~9)
                       # covers 0.6 u per decision - a round read at
                       # tti 0.17 lands BEFORE the next decision tick,
                       # so the old 0.15 fired one tick late into the
                       # blast (traced rush 1041243001 t=38.47: tti 0.17
                       # held, 400 at 38.60 with the dash still ready)
                       ms_tti < 0.25)) or
                     (_bl and ms_conv and ms_cpa[0] < 1.0 and
                      ms_dist < 1.6)):  # warhead kill-dash
                # FENCE-HOLD: a kill-dash is the LAST resort, fired only
                # when the picket is SPENT (cd_sh>0 = fence alive, life
                # 10 s >> cd 2.0) or the round is already INSIDE the plane
                # radius (~2.0) where the picket can no longer intercept -
                # there only the i-frame remains.  With a standing fence
                # and the round still outside, the dash drags us off the
                # plane's cover line and the guided round re-steers onto
                # the moved spot AROUND our own picket (traced rush
                # 975792172 t=3.13 and 5.0: fence up, kill-dash fired
                # anyway, 400 direct twice - 920 hp handed over while the
                # tank that could have tanked it sat inside the plane).
                # BLAST-LIST EXCEPTION (engine-read Missile.cs, corrected
                # this window): aoeCollisions+oldAoeCollisions is a 2-FRAME
                # memory (~33 ms), not a whole-flight retrospective - the
                # 400 lands only on tanks within r=1.0 of the round AT the
                # detonation tick, shield or no shield (shields in the
                # blast die; others take 400 regardless).  A round that
                # projects cpa<1.0 is therefore detonating within our
                # blast radius: the standing fence only converts the
                # direct 600 into a shield kill while the blast still pays
                # us (traced harasser 713244568 t=28.47-29.20: round flew
                # cpa 0.03 past our hull, looped back, collided with the
                # raised fence, 400 at 29.20 while cd_sh 1.15 - the fence
                # tanked nothing).  The i-frame on the detonation tick is
                # the ONLY remaining save (Health.Damage is a no-op while
                # invincible), so the fence-gate opens for cpa<1.0 rounds.
                # SPIRAL GATE (traced rush 853163186 R, two 400s): a GUIDED
                # round that orbits at cpa 0.7-0.8 / dist ~1.2 reads
                # 'imminent' every tick (linear cpa tt oscillates 0.0-0.3)
                # - the old arm fired the i-frame 0.6-0.7 s before the
                # actual dive-in, cd_da returned 0.03 s late, and the
                # round detonated on a live hull twice.  The orbit
                # signature is near-zero radial velocity (ms_spiral,
                # measured -1.1 u/s closing at 3.5 u out vs 9 u/s speed):
                # hold the kill-dash while it orbits, fire it on the DIVE
                # (radial spikes, tti collapses into the 0.15 s window).
                # One i-frame, spent at the detonation tick, is the whole
                # difference between 880/0 and 0/400.
                # fence-gate opens for cpa<1.0 rounds.
                # i-frame SYNC: the immune window is 0.15 s, so a dash fired
                # at tt>0.15 expires BEFORE impact and the guided round
                # simply re-steers onto our live spot after it (traced
                # harasser 505002020 t=25.6: dash at tt=0.20, immunity out
                # 25.75, 600 direct at 25.80).  Trigger inside the window
                # so the immunity COVERS the detonation; earlier tt is the
                # fence's job (it is already up from the ms_cpa<1.2 branch).
                # I-FRAME HONESTY + ARMED TRUTH (engine-read Missile.cs;
                # traced 780736051): the immune window is 0.15 s, so a dash
                # fired at linear tt > ~0.22 expires BEFORE the real
                # detonation - a 2.4 rad/s guided round simply re-steers
                # onto our live spot after it, and the dash that should
                # have covered the dive is gone (traced: kill-dash at
                # tt=0.41 with our own picket just raised, i-frame out
                # 0.25 s pre-blast, 400 splash anyway; and a second dash
                # on a round that was still UNARMED at 1.46 u - contact
                # with an unarmed round is a zero-damage fizzle, so that
                # dash armed the dud and burned the i-frame the armed
                # dive needed 0.4 s later).  Fire only on contact-imminent
                # reach (any round - an i-frame through the arm/fizzle
                # race is safe either way) or an ARMED round whose linear
                # tt the immunity truly covers - near-straight rounds only
                # (curv < 1.0 keeps linear tt honest, the documented
                # ms_curv doctrine, here finally wired); benders must be
                # inside the plane radius where the picket cannot save us.
                _reach = 0.90 + 0.07 * min(ms_rad, 13.0)
                _armed_n = sum(1 for mb in missiles
                               if len(mb) > 4 and mb[4] >= 0.5)
                # STRICT ARMED GATE: only an ARMED round earns the dash.
                # An unarmed round cannot hurt us on contact (it fizzles),
                # its first observation reads curv=0 ('straight') and its
                # reach-read fires the dash one to two decisions before the
                # real armed dive - the spent i-frame (cd 0.7) is exactly
                # what the dive needs (traced 780736051: dash on the
                # unarmed frame at 2.93, armed contact at 3.47 with
                # cd_da 0.2 - 600 direct; hold instead and the kill-dash
                # fires at 3.33-3.40 with the immunity covering it).
                _kd_fire = bool(_armed_n) and \
                    (ms_dist < _reach or
                     (ms_cpa[0] <= 0.22 and
                      (ms_curv < 1.0 or ms_dist < 1.6)))
                best_mb, best_dd = None, 9.9
                if _kd_fire:
                    for mb in missiles:
                        tt, dd = self._cpa(mb[0], mb[1], mb[2], mb[3],
                                           mex, mey)
                        if dd < best_dd:
                            best_dd, best_mb = dd, mb
                if best_mb is not None:
                    vs = math.hypot(best_mb[2], best_mb[3]) or 1.0
                    p1 = (-best_mb[3] / vs, best_mb[2] / vs)
                    p2 = (best_mb[3] / vs, -best_mb[2] / vs)
                    fx = best_mb[0] + best_mb[2] * 0.30
                    fy = best_mb[1] + best_mb[3] * 0.30
                    d1 = math.hypot(fx - (mex + p1[0] * DASH_DIST),
                                    fy - (mey + p1[1] * DASH_DIST))
                    d2 = math.hypot(fx - (mex + p2[0] * DASH_DIST),
                                    fy - (mey + p2[1] * DASH_DIST))
                    dash_dir = p1 if d1 > d2 else p2
                    dash_branch = "kill-dash"
                if os.environ.get("VULTURE_DBG"):
                    print(f"VDBG-K t={t:6.2f} msd={ms_dist:.2f} "
                          f"cpa=({ms_cpa[0]:.2f},{ms_cpa[1]:.2f}) "
                          f"curv={ms_curv:.1f} conv={ms_conv} tti={ms_tti:.2f} "
                          f"rad={ms_rad:.1f} radd={ms_rad_d:.2f} "
                          f"fire={int(bool(best_mb))}",
                          flush=True)
            elif (min_cpa[0] < 1.0 and min_cpa[1] < 0.55) or \
                    ((not ms_inbound or ms_cpa[1] > 0.9) and
                     ms_cpa[0] < 1.5 and ms_cpa[1] < 1.4 and
                     not ms_hold):                          # evade
                # the dash is reserved only inside the kill-dash window
                # (tt < 0.6): outside it, fans/positioning own the dash
                # (widened from 1.1/1.4: guided rounds re-steer onto our live
                # spot, so the pre-blast window starts earlier than raw CPA)
                best_e, best_s = -1, -1e18
                for i in range(NDIR):
                    ex = mex + CANDS[i][0] * SPEED * 0.35
                    ey = mey + CANDS[i][1] * SPEED * 0.35
                    sc = scores[i] * 0.05
                    for b in bullets:
                        _, dd = self._cpa(b[0] + b[2] * 0.25, b[1] + b[3] * 0.25,
                                          b[2], b[3], ex, ey)
                        if dd < 1.0:
                            sc -= (1.0 - dd) * 900.0
                    for mb in missiles:
                        _, dd = self._cpa(mb[0] + mb[2] * 0.25, mb[1] + mb[3] * 0.25,
                                          mb[2], mb[3], ex, ey)
                        if dd < 1.4:
                            sc -= (1.4 - dd) * 1100.0
                    if sc > best_s:
                        best_s, best_e = sc, i
                # TUBE-HOLD: during the tube-hot window the dash is the
                # warhead's insurance, not the fan's - a dash here drags us
                # off the pre-fence plane and the guided round re-steers
                # onto the moved spot past our own picket (traced rush
                # 1041243001 t=29.0: evade + fence vs the cover fan, the
                # warhead homed onto the dashed position, 400 direct).
                if not _tube_hot:
                    dash_dir = CANDS[best_e]
                    dash_branch = "evade"
            elif ((dist < 2.6 or (dist < 3.3 and en["cd_da"] <= 0.05)) and
                  en["cd_mg"] <= 0.12 and
                  min_cpa[0] > 1.2 and not ms_inbound and
                  not ms_hold and not ms_due and
                  not (kill or desperate) and
                  not (post40 and lead < 0.0) and
                  not (_en_holding and dist > 1.9)):
                # PREEMPT I-FRAME (knife fan-sync): their fan is one to two
                # decisions from live (en cd <= 0.12) and we stand inside
                # the band where its spawn crosses our hull plane.  No wave
                # is in flight yet, so the evade branch is blind to it -
                # and firing first just donates the mutual exchange we
                # structurally lose at knife (their closing fire spawns
                # inside our fence plane; our fan into their strafe lands
                # ~0: traced harasser 9881733 t=38.27 - simultaneous fans,
                # we dealt 0, ate 372, and the post-40 race died there).
                # Spend the i-frames ON their fire tick instead: the 9
                # immune frames cover the burst, their gun drops to 1.95,
                # and OUR fan fires into that reload from outside the
                # band.  Held only out of the post-40 death race: there a
                # behind-and-bleeding tank wants variance, not patience
                # (the 1045897814 forced-fire deathlock stays armed).
                # DIVE-RAID REACH (traced mva_2 324633725 t=30.13-30.33):
                # hot gun + LOADED dash means the point-blank burst starts
                # from up to dive range (2.78 -> 0.57 in one step, 480
                # landed while our dash idled in hand); at that range the
                # bullets arrive inside one decision interval, so the
                # dodge must be bought BEFORE the dive, not after.  The
                # old en_ms_fresh veto (their tube merely WARM) is what
                # disarmed the preempt there - their warhead launch 0.4 s
                # earlier froze our ladder through the raid without the
                # round ever threatening (cpa wide, no converge); the
                # veto now reads the round itself (ms_inbound/due/hold),
                # not the reload line.
                best_e, best_s = -1, -1e18
                for i in range(NDIR):
                    lx = mex + CANDS[i][0] * DASH_DIST
                    ly = mey + CANDS[i][1] * DASH_DIST
                    dn = math.hypot(lx - enx, ly - eny)
                    sc = scores[i] * 0.05 + min(dn, 6.0) * 40.0
                    if sc > best_s:
                        best_s, best_e = sc, i
                dash_dir = CANDS[best_e]
                dash_branch = "preempt"
            elif en_moving_in and dist < max(4.0, dash_in_dist + 1.0) and \
                    not en_ms_imminent and not ms_due and not en_ms_fresh \
                    and not ms_hold:                                       # counter-dash
                px, py = -uy, ux
                if mex * px + mey * py > 0:
                    px, py = -px, -py
                dash_dir = self._unit(px - ux * 0.3, py - uy * 0.3)
                dash_branch = "counter-dash"
            elif ((not ms_inbound or ms_cpa[1] > 0.9) and
                  (not missiles or desperate or kill) and not en_ms_soon and
                  (not zone_phase or t >= 39.0 or kill) and 2.6 <= dist <= 6.5 and \
                    not (kill and (missiles or en["cd_ms"] < 1.2)) and not ms_due and \
                    not ms_hold and not en_ms_fresh and \
                    (en["cd_mg"] > (0.25 if desperate else
                                    (0.80 if close_game else 0.50)) or
                     kill or (en_cornered and en["cd_mg"] > 0.25)) and \
                    (kill or desperate or en_cornered or
                     me["cd_mg"] <= 0.40)):
                # ATTACK WITH THE BURST (mirrored from the traced raid
                # economy, not from any one opponent: a dash-in lands at
                # 1.4-2.4 u where the bullets arrive inside the dodge
                # envelope - the visit is only worth its risk when OUR
                # burst lands on arrival (cd_mg <= ~0.40 covers the dash
                # + flight + one decision) and THEIR dodge cannot eat it
                # (cd_da up = the burst whiffs, cd_mg hot = the visit is
                # a donation into tir_fin_dash-style punishers).  When
                # the burst cannot be on our arrival, the dash stays
                # holstered - the 4-6 u band is approach, not presence.
                # surprised landing distance (jitter breaks the reply timing)
                self._lcg = (self._lcg * 1103515245 + 12345) & 0x7fffffff
                land_r = 2.0 + (0.4 if self._lcg % 100 < 35 else 0.0)
                # a band-landing is only a bet when our fan beats theirs to
                # the reload line by a real margin (their burst must not be
                # up while we sit 0.15 s telegraphed on arrival) or when the
                # HP lead can absorb an even trade
                if en_cornered and dist < 5.0 and \
                        (en["cd_mg"] - me["cd_mg"] > 0.25 or lead > 600.0):
                    land_r = 1.4
                L = (enx - ux * land_r, eny - uy * land_r)      # dash-in attack
                if math.hypot(L[0] - mex, L[1] - mey) <= DASH_DIST + 0.3:
                    dash_dir = self._unit(L[0] - mex, L[1] - mey)
                    dash_branch = "dash-in"
            elif t - self.last_mg_t < 0.75 and dist < 2.4 and \
                    (not ms_due and not en_ms_soon and not ms_inbound
                     or (min_cpa[0] < 1.4 and not ms_hold)):
                # post-fan disengage: the band visit exists to fire the
                # point-blank fan — the instant it spends, exit before
                # their reply-fan becomes unblockable.  Traced: staying
                # cost a net 360-460 per exchange twice.  The exit angle
                # is JITTERED (±0.22-0.55): landing-punishers pre-aim the
                # deterministic perp exit (traced vice 789925285: their
                # fan read the landing lane twice on both 123.3 hits) —
                # a rotated exit spreads the landing cone past their lead
                self._lcg = (self._lcg * 1103515245 + 12345) & 0x7fffffff
                jr = (0.22 + 0.11 * (self._lcg % 3)) * \
                    (1.0 if self._lcg % 100 < 50 else -1.0)
                px, py = -uy, ux                                       # dash-out after burst
                if mex * px + mey * py > 0:
                    px, py = -px, -py
                ca, sa = math.cos(jr), math.sin(jr)
                px, py = px * ca - py * sa, px * sa + py * ca
                dash_dir = self._unit(px * 1.2 - ux, py * 1.2 - uy)
                dash_branch = "post-fan"
            elif bleeds and min_cpa[0] > 1.2 and \
                    (not ms_inbound or ms_cpa[1] > 0.9) and \
                    (not missiles or desperate or kill) and not en_ms_imminent and \
                    not (me["cd_mg"] > 1.1 and en["cd_mg"] < 1.0 and
                         dist < 3.2) and \
                    not (dist < 3.5 and en["cd_mg"] < 0.7 and
                         not (desperate or kill)) and \
                    not (me["cd_mg"] <= 1e-6 and dist < 3.5) and not en_ms_fresh \
                    and not ms_hold:
                # gun-ready preempt: a ready gun at fan range is worth more
                # than the 9 HP/s the immunity shave saves - and the spam
                # dash used to STEAL the trigger via the da=1 => mg=0 edge
                # (traced harasser 303001212 t=40.4/41.1: mg zeroed twice
                # at knife with everything ready)
                # RESERVE clause: never spend the dash while a missile is
                # inbound or a fan wave is CPA-deep — the blast is
                # unblockable, only the dodge is real (two 400-blasts
                # landed with cd_da=0.38 exactly this way) — and never
                # during our reload window inside their fire range: the
                # post-fan exit must own the dash there (traced vice
                # 789925285 t=39.93: spam branch spent it 0.6 s before
                # the fan, the reply landed 322 with cd_da=0.05)
                # a dash idles 0.7 s after any real use anyway: when we
                # bleed, spend dead-time dashes on immunity (shaves the
                # effective bleed rate).  Bounce/evade/counter branches
                # above always claim the dash first when it matters.
                dash_dir = self._unit(-mex * 0.6 + ux * 0.4,
                                      -mey * 0.6 + uy * 0.4)
                dash_branch = "spam"

        da = 0
        # X3c FM dash VETO: the forward model prices this exact dash (frame-0
        # dash rollout vs plain rollout along the same direction, worst-case
        # over the enemy ensemble).  A large NEGATIVE gain = the 3.75 u
        # commitment measurably worsens the 1 s horizon (warhead lane,
        # corner seal, their hull) - drop the dash entirely, including the
        # fallback scan (it would re-arm a neighbor of the same bad lane).
        # kill-dash exempt: it buys i-frames against a resolved detonation,
        # not a landing spot - the FM horizon cannot see that trade.
        if dash_dir is not None:
            # post-fan/dash-in exempt: forensically-built wedges (harasser
            # 789925285, vice 789925285) - the FM horizon prices the exit
            # lane as dangerous but the unblockable band we are leaving is
            # strictly worse; the rollout cannot see the i-frame asymmetry.
            _kdx = dash_branch in ("kill-dash", "post-fan", "dash-in")
            if (self._fm_dash is not None and not _kdx and
                    not (desperate or kill)):
                i = _nearest_cand(dash_dir[0], dash_dir[1])
                gain = self._fm_pen[i] - self._fm_dash[i]
                if gain < -float(os.environ.get("VULTURE_FM_DASH_V", "250")):
                    if os.environ.get("VULTURE_DBG"):
                        print(f"VDBG-FMDV t={t:.2f} b={dash_branch} "
                              f"gain={gain:.0f}", flush=True)
                    dash_dir = None
        if dash_dir is not None:
            lx = mex + dash_dir[0] * DASH_DIST
            ly = mey + dash_dir[1] * DASH_DIST
            # KILL-DASH LANDING EXEMPTION: the warhead kill-dash buys the
            # 0.15 s i-frame, not the landing spot - in the late rect the
            # zone/band landing vetoes rejected EVERY exit (the 300-rate
            # contour made the whole neighborhood bad), so the dash was
            # silently dropped and the 400 landed anyway (traced rush
            # 1041243001 t=38.4-38.6: kill-dash selected 3 ticks running,
            # every landing vetoed, blast at 38.60 with the dash ready).
            # The i-frame covers the detonation wherever we land; keep
            # only the wall/border rules (pinned=True lifts zone-margin
            # and band rules, keeps obb/border/corner).
            _kd = dash_branch == "kill-dash"
            ok = not _landing_bad(lx, ly, en, me["cd_mg"] <= 1e-6, dist,
                                  desperate, kill, zhx, zhy, zone_active, obb,
                                  mex, mey, lead, t, pinned=_kd)
            if not ok and dash_branch != "pin-escape":
                # fallback exit: the arena has inner wall slabs (obb0) and
                # the primary dash direction often lands ON them in the
                # knife zone — silently dropping the dash (traced harasser
                # 789925285 t=44.0: bounce vetoed by the (-2.5,-2.0)
                # lintel with the alternates sitting empty).  Take the
                # best-scoring candidate whose landing is legal instead.
                # PIN-ESCAPE EXCLUSION: the C-score favorite inside a
                # pocket IS the wall-grind direction — a vetoed escape
                # must drop the dash, not re-arm the grind (the scan
                # already pre-filters landings through _landing_bad).
                best_alt, best_sc = None, -1e18
                for i in range(NDIR):
                    l2x = mex + CANDS[i][0] * DASH_DIST
                    l2y = mey + CANDS[i][1] * DASH_DIST
                    if _landing_bad(l2x, l2y, en, me["cd_mg"] <= 1e-6,
                                    dist, desperate, kill, zhx, zhy,
                                    zone_active, obb, mex, mey, lead, t):
                        continue
                    if scores[i] > best_sc:
                        best_sc, best_alt = scores[i], i
                if best_alt is not None:
                    dash_dir = CANDS[best_alt]
                    ok = True
            if ok:
                da = 1
                movx, movy = dash_dir   # dash dir = LastMovingDirection
                mg = 0                  # disjoint edges
                if dash_branch == "pin-escape":
                    self._pes_dir = None        # spent
                    if os.environ.get("VULTURE_DBG"):
                        print("VDBG-O obb0=" + " ".join(
                            f"({o[0]:.1f},{o[1]:.1f},h{o[2]:.1f}/{o[3]:.1f},r{math.atan2(o[5],o[4]):.2f})"
                            for o in obb if o[6] == 0.0), flush=True)
            # record the COMMAND THE HULL WILL EXECUTE: a selected-but-
            # vetoed dash (ok=False, no fallback) leaves the C-core walk
            # in movx/movy - writing dash_dir here planted a phantom pin
            # (displacement measured along a command that never ran,
            # traced harasser 359231235 R: repeated vetoed pin-escapes
            # escalated pin_n while the legs were fine)
            self._pin_cmd = (movx, movy)
            if os.environ.get("VULTURE_DBG"):
                print(f"VDBG2 t={t:6.2f} sh={sh}({sh_branch}) "
                      f"da={int(ok)}({dash_branch}) "
                      f"dd=({dash_dir[0]:+.2f},{dash_dir[1]:+.2f})"
                      if dash_dir is not None else
                      f"VDBG2 t={t:6.2f} sh={sh}({sh_branch}) da=0(none)",
                      flush=True)

        # X3c FM dash ENDORSE: the ladder gave no dash, the tube of i-frames
        # is idle, the gun is spent anyway (mg=0 edge is free), and the FM
        # says dashing along the commanded movement buys real worst-case HP
        # (e.g. exiting a warhead lane the C score cannot see).  Landing must
        # still pass the heuristic landing rules.
        if (da == 0 and dash_dir is None and dash_ready and
                self._fm_dash is not None and me["cd_da"] <= 0 and
                me["cd_mg"] > 0.35 and not (desperate or kill) and
                (abs(movx) > 0.1 or abs(movy) > 0.1) and
                # dash-calendar guard: never spend the dash 0.6 s before
                # their fan at knife range - the post-fan exit must own it
                # (traced vice 789925285 t=39.93)
                not (dist < 2.6 and en["cd_mg"] < 1.0)):
            i = _nearest_cand(movx, movy)
            gain = self._fm_pen[i] - self._fm_dash[i]
            if gain > float(os.environ.get("VULTURE_FM_DASH_E", "250")):
                lx2 = mex + movx * DASH_DIST
                ly2 = mey + movy * DASH_DIST
                if not _landing_bad(lx2, ly2, en, me["cd_mg"] <= 1e-6, dist,
                                    desperate, kill, zhx, zhy, zone_active,
                                    obb, mex, mey, lead, t):
                    da = 1
                    mg = 0
                    dash_branch = "fm-endorse"
                    if os.environ.get("VULTURE_DBG"):
                        print(f"VDBG-FMDE t={t:.2f} gain={gain:.0f}", flush=True)

        # ARMING WALK execution: a pending pin-escape that was not fired
        # this decision (unarmed, or the ladder gave the dash to another
        # branch) walks the escape direction NOW so the next decision's
        # da=1 flies exactly along it (see the ARMING WALK note above -
        # the dash reads the PREVIOUS decision's movement).  Only while
        # the pin is live: the moment the legs work the walk hands back
        # to the C core.
        if (self._pes_dir is not None and da == 0 and dash_ready and
                self._pin_n >= 4 and
                not os.environ.get("VULTURE_NO_STICK")):
            movx, movy = self._pes_dir
            self._pin_cmd = (movx, movy)
            if os.environ.get("VULTURE_DBG"):
                print(f"VDBG-A t={t:6.2f} arming walk "
                      f"({movx:+.2f},{movy:+.2f})", flush=True)

        if os.environ.get("VULTURE_DBG"):
            print(f"VDBG-R t={t:6.2f} mov=({movx:+.2f},{movy:+.2f}) "
                  f"mg={mg} ms={ms} sh={sh} da={da}", flush=True)
        return (movx, movy, aimx, aimy, mg, 0, sh, da)


def make_brain():
    return Vulture()
