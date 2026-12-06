/*
 * vulture_fm.c — float64 forward model of the Automathon 1.0.0 engine.
 *
 * Purpose (open-loop deep-exploration, Phase X1): a fast, source-faithful
 * simulator of one 60 Hz frame, to power rollout planners (candidate
 * evaluator -> RHEA -> opponent-model ensembles) inside Vulture's 5 ms budget.
 *
 * Every constant and mechanic below was read from the engine source:
 *   Game/Tank.cs, Bullet.cs, Missile.cs, Shield.cs, Wall.cs, DashAbility.cs,
 *   MachineGunAbility.cs, MissileAbility.cs (COOLDOWN 1.5 s, SPAWN 1.5),
 *   ShieldAbility.cs, Ability.cs, Game/GameRules.cs, Map/RandomMapGenerator.cs,
 *   Engine/GameplayManager/GameplayManager.cs (+ UpdateZone),
 *   Engine/Physics/{PhysicsManager,Contact,LayerMatrix}.cs,
 *   Engine/Behaviors/Timer.cs.
 *
 * Frame order replicated from GameplayManager.Update():
 *   1. tanks update (velocity from clamped movement input unless dashing,
 *      LastMovingDirection/LastDirection, ability activations)
 *   2. projectiles update (missile guidance + arming; bullet out-of-arena)
 *   3. physics: integrate positions, resolve contacts (tanks only;
 *      projectiles die through collision events instead)
 *   4. collision events: bullet/missile hits, damage, destruction
 *   5. frame++, zone shrink + zone damage (dashing tanks immune)
 *
 * Deliberate simplifications (measured by the fidelity harness, /tmp/fm_fidelity.py):
 *   - float64 math instead of Q16.16 fixed-point (expected drift < 1e-3 u/s)
 *   - contact resolution = full push-out + normal-velocity removal instead of the
 *     Baumgarte sequential-impulse solver (KBias 0.2, slop 0.03, 6 substeps)
 *   - burst bullet i spawns at activation + MG_DELAY + i*MG_SPACING frames
 *
 * Build: gcc -O2 -shared -fPIC -o vulture_fm.so vulture_fm.c -lm
 */

#include <math.h>
#include <string.h>

/* ---------------- constants (source-exact) ---------------- */
#define TANK_RADIUS     0.419            /* min(1.138, 0.838)/2 */
#define TANK_SPEED      7.0
#define BULLET_RADIUS   0.1
#define BULLET_SPEED    17.0
#define BULLET_DAMAGE   60.0
#define MISSILE_RADIUS  0.3
#define MISSILE_SPEED   9.0
#define MISSILE_TURN    0.04             /* rad per frame */
#define MISSILE_DIRECT  600.0
#define MISSILE_AREA    400.0
#define MISSILE_AOE     1.0
#define MISSILE_ARM     1.0              /* travelled units before armed */
#define SHIELD_DIST     2.0
#define SHIELD_HP       1500.0
#define DASH_SPEED      25.0
#define ARENA_X         13.70
#define ARENA_Y         7.70
#define OUT_X           15.7
#define OUT_Y           9.7
#define MAX_HP          1000.0

#define CD_MG_FRAMES    120              /* 2.0 s */
#define CD_MS_FRAMES    90               /* 1.5 s */
#define CD_SH_FRAMES    120              /* 2.0 s */
#define CD_DA_FRAMES    42               /* 0.7 s */
#define DASH_FRAMES     9                /* 0.15 s */
#define MG_BURST        10
#define BULLET_LIFE     600              /* 10 s */
#define MISSILE_LIFE    300              /* 5 s */
#define SHIELD_LIFE     600              /* 10 s */
#define ZONE_START      600              /* frame (10 s) */
#define ZONE_SHRINK     1800             /* frames (30 s) */
#define ZONE_DPS        50.0

/* burst schedule calibration knobs (Timer semantics: first tick next frame) */
#define MG_DELAY        1                /* frames from button to bullet 0 */
#define MG_SPACING      3                /* frames between bullets (0.05 s) */

#define FM_MAX_BULLETS  128
#define FM_MAX_MISSILES 32
#define FM_MAX_SHIELDS  16
#define FM_MAX_WALLS    32               /* map lintels only (view gives <= 16) */

/* thin invisible borders: stop missiles + shields, NOT bullets/tanks (LayerMatrix) */
#define THIN_HALF_T     0.05
/* thick arena borders: stop tanks + dash only */
#define THICK_CX        14.70            /* center x of left/right thick slabs */
#define THICK_HX        1.0
#define THICK_CY        8.70
#define THICK_HY        1.0

/* ---------------- types ---------------- */
typedef struct {
    double mx, my, ax, ay;
    int mg, ms, sh, da;
} FMAct;

typedef struct {
    double x, y, vx, vy;
    double ax, ay;        /* LastDirection (unit) */
    double lmx, lmy;      /* LastMovingDirection (unit) */
    double hp;
    int cd_mg, cd_ms, cd_sh, cd_da;   /* frames left; 0 = ready */
    int dash_t;                        /* frames of dash left */
    double pdvx, pdvy;                 /* velocity to restore at dash end */
    int burst_next;                    /* bullets already scheduled this burst */
    int burst_left;                    /* bullets yet to spawn */
    int burst_age;                     /* frames since activation */
    int dead;
} FMTank;

typedef struct {
    double x, y, vx, vy;
    int owner, alive, life, dying;   /* dying: destroyed this frame, removed next frame */
} FMBullet;

typedef struct {
    double x, y, vx, vy, rot;
    int owner, alive, life, dying;
    double travelled;
    int armed, fizzled;
    unsigned prev_tanks;               /* aoe overlap mask, previous frame */
    unsigned prev_shields;
} FMMissile;

typedef struct {
    double x, y, rot, hp;
    int owner, alive, life, dying;
} FMShield;

typedef struct {
    double x, y, hx, hy, c, s;         /* obb: center, half extents, rot cos/sin */
} FMWall;

/* last projectile death record (debug) */
int fm_dbg_kind; double fm_dbg_x, fm_dbg_y; int fm_dbg_owner;

typedef struct {
    FMTank tank[2];
    FMBullet b[FM_MAX_BULLETS];   int nb;
    FMMissile m[FM_MAX_MISSILES]; int nm;
    FMShield  sh[FM_MAX_SHIELDS]; int nsh;
    FMWall    w[FM_MAX_WALLS];    int nw;    /* map walls (collide with everything) */
    int frame;
    double zx, zy;                    /* zone half size */
    int over;                         /* match decided */
    int winner;                       /* -1 draw/none, else tank index that SURVIVES */
} FMState;

/* ---------------- geometry helpers ---------------- */

/* circle vs rotated box; returns penetration (<=0 => no hit) and push-out normal */
static double circ_obb(double px, double py, double r,
                       double wx, double wy, double hx, double hy,
                       double c, double s, double* nx, double* ny)
{
    double dx = px - wx, dy = py - wy;
    /* into box frame (rotate by -angle) */
    double lx =  c * dx + s * dy;
    double ly = -s * dx + c * dy;
    double qx = lx, qy = ly;
    if (qx >  hx) qx =  hx; if (qx < -hx) qx = -hx;
    if (qy >  hy) qy =  hy; if (qy < -hy) qy = -hy;
    double ex = lx - qx, ey = ly - qy;
    double d2 = ex * ex + ey * ey;
    if (d2 > r * r) return 0.0;
    double nlx, nly, pen;
    if (d2 > 1e-12) {
        double d = sqrt(d2);
        pen = r - d;
        nlx = ex / d; nly = ey / d;
    } else {
        /* center inside the box: exit through the nearest face */
        double px_ = hx - fabs(lx), py_ = hy - fabs(ly);
        if (px_ < py_) { nlx = lx >= 0 ? 1.0 : -1.0; nly = 0.0; pen = px_ + r; }
        else           { nlx = 0.0; nly = ly >= 0 ? 1.0 : -1.0; pen = py_ + r; }
    }
    /* back to world frame (rotate by +angle) */
    *nx = c * nlx - s * nly;
    *ny = s * nlx + c * nly;
    return pen;
}

static double clamp1(double v) { return v > 1.0 ? 1.0 : (v < -1.0 ? -1.0 : v); }

/* ---------------- internal per-frame pieces ---------------- */

static void resolve_tank_static(FMTank* t, double wx, double wy, double hx, double hy,
                                double c, double s)
{
    double nx, ny;
    double pen = circ_obb(t->x, t->y, TANK_RADIUS, wx, wy, hx, hy, c, s, &nx, &ny);
    if (pen <= 0.0) return;
    t->x += nx * pen; t->y += ny * pen;
    double vn = t->vx * nx + t->vy * ny;
    if (vn < 0.0) { t->vx -= nx * vn; t->vy -= ny * vn; }
}

static void fm_spawn_bullet(FMState* s, int owner, double dx, double dy)
{
    for (int i = 0; i < FM_MAX_BULLETS; i++) {
        FMBullet* b = &s->b[i];
        if (b->alive) continue;
        b->x = s->tank[owner].x + dx * 0.7;
        b->y = s->tank[owner].y + dy * 0.7;
        b->vx = dx * BULLET_SPEED; b->vy = dy * BULLET_SPEED;
        b->owner = owner; b->alive = 1; b->life = BULLET_LIFE;
        if (i >= s->nb) s->nb = i + 1;
        return;
    }
}

static void fm_spawn_missile(FMState* s, int owner, double dx, double dy)
{
    for (int i = 0; i < FM_MAX_MISSILES; i++) {
        FMMissile* m = &s->m[i];
        if (m->alive) continue;
        m->x = s->tank[owner].x + dx * 1.5;
        m->y = s->tank[owner].y + dy * 1.5;
        m->rot = atan2(dy, dx);
        m->vx = cos(m->rot) * MISSILE_SPEED;
        m->vy = sin(m->rot) * MISSILE_SPEED;
        m->owner = owner; m->alive = 1; m->life = MISSILE_LIFE;
        m->travelled = 0.0; m->armed = 0; m->fizzled = 0;
        m->prev_tanks = 0; m->prev_shields = 0;
        if (i >= s->nm) s->nm = i + 1;
        return;
    }
}

static void fm_spawn_shield(FMState* s, int owner, double dx, double dy)
{
    for (int i = 0; i < FM_MAX_SHIELDS; i++) {
        FMShield* k = &s->sh[i];
        if (k->alive) continue;
        k->x = s->tank[owner].x + dx * SHIELD_DIST;
        k->y = s->tank[owner].y + dy * SHIELD_DIST;
        k->rot = atan2(dy, dx) + M_PI / 2.0;
        k->hp = SHIELD_HP; k->owner = owner; k->alive = 1; k->life = SHIELD_LIFE;
        if (i >= s->nsh) s->nsh = i + 1;
        return;
    }
}

static void fm_damage_tank(FMState* s, int i, double dmg)
{
    FMTank* t = &s->tank[i];
    if (t->dead || t->dash_t > 0) return;      /* dash = invincible */
    t->hp -= dmg;
    if (t->hp <= 0.0) {
        t->hp = 0.0;
        t->dead = 1;
        s->over = 1;
        s->winner = 1 - i;                     /* loser index i died */
        /* both dead in the same frame => draw (refined by the second kill) */
    }
}

/* ---------------- one 60 Hz frame ---------------- */

void fm_step(FMState* s, const FMAct* a0, const FMAct* a1)
{
    if (s->over) return;
    const FMAct* acts[2] = { a0, a1 };
    int i, j;

    /* engine destroys are deferred: an entity killed last frame is removed now */
    for (i = 0; i < s->nb; i++) if (s->b[i].dying) { s->b[i].alive = 0; s->b[i].dying = 0; }
    for (i = 0; i < s->nm; i++) if (s->m[i].dying) { s->m[i].alive = 0; s->m[i].dying = 0; }
    for (i = 0; i < s->nsh; i++) if (s->sh[i].dying) { s->sh[i].alive = 0; s->sh[i].dying = 0; }

    /* ---- 1. tanks ----
       Engine order inside a frame (Tank.Update calls base.Update() first, which
       updates the ability components BEFORE the tank reads its input):
         A. abilities evaluate this frame's buttons, but LastMovingDirection /
            LastDirection are still the PREVIOUS frame's (a decision's new
            movement/aim only lands in phase B, same frame, after abilities);
         B. movement/aim update (velocity = clamp(move,1)*7 unless dashing).
       Verified by trace: dash at decision frame d uses decision d-1's movement;
       missile/shield spawned at d use decision d-1's aim; burst bullets (d+1...)
       use the new aim. */
    for (i = 0; i < 2; i++) {
        FMTank* t = &s->tank[i];
        if (t->dead) continue;
        const FMAct* a = acts[i];

        /* cooldown ticks (engine timers tick once per frame) */
        if (t->cd_mg > 0) t->cd_mg--;
        if (t->cd_ms > 0) t->cd_ms--;
        if (t->cd_sh > 0) t->cd_sh--;
        if (t->cd_da > 0) t->cd_da--;
        if (t->dash_t > 0 && --t->dash_t == 0) {
            t->vx = t->pdvx; t->vy = t->pdvy;   /* restore pre-dash velocity */
        }

        /* A. abilities (buttons held across the 4-frame decision step) */
        if (a->mg && t->cd_mg == 0) {
            t->cd_mg = CD_MG_FRAMES;
            t->burst_next = 0; t->burst_left = MG_BURST; t->burst_age = 0;
        }
        if (a->ms && t->cd_ms == 0) {
            t->cd_ms = CD_MS_FRAMES;
            fm_spawn_missile(s, i, t->ax, t->ay);      /* stale (d-1) aim */
        }
        if (a->sh && t->cd_sh == 0) {
            t->cd_sh = CD_SH_FRAMES;
            fm_spawn_shield(s, i, t->ax, t->ay);       /* stale (d-1) aim */
        }
        if (a->da && t->cd_da == 0) {
            t->cd_da = CD_DA_FRAMES;
            t->dash_t = DASH_FRAMES;
            t->pdvx = t->vx; t->pdvy = t->vy;          /* velocity as of now */
            t->vx = t->lmx * DASH_SPEED; t->vy = t->lmy * DASH_SPEED;
        }

        /* B. movement + aim */
        {
            double mx = a->mx, my = a->my;
            double mag = sqrt(mx * mx + my * my);      /* ClampMagnitude(1) */
            if (mag > 1.0) { mx /= mag; my /= mag; }
            if (!t->dash_t) {
                t->vx = mx * TANK_SPEED;
                t->vy = my * TANK_SPEED;
            }
            if (mx != 0.0 || my != 0.0) {
                double n = sqrt(mx * mx + my * my);
                t->lmx = mx / n; t->lmy = my / n;
            }
            if (a->ax != 0.0 || a->ay != 0.0) {
                double n = sqrt(a->ax * a->ax + a->ay * a->ay);
                t->ax = a->ax / n; t->ay = a->ay / n;
            }
        }

        /* burst schedule (bullet i on the first tick frame f with f >= 3i,
           fixed-point truncation of ElapsedSeconds vs 0.05*i; first tick = 1;
           spawns read the aim already updated in phase B) */
        if (t->burst_left > 0) {
            t->burst_age++;
            while (t->burst_left > 0 &&
                   t->burst_next < MG_BURST &&
                   t->burst_age >= (t->burst_next == 0 ? MG_DELAY : MG_SPACING * t->burst_next)) {
                fm_spawn_bullet(s, i, t->ax, t->ay);
                t->burst_next++; t->burst_left--;
            }
            if (t->burst_next >= MG_BURST) t->burst_left = 0;
        }
    }

    /* ---- 2. projectiles + shield lifespan update ---- */
    for (i = 0; i < s->nsh; i++) {
        FMShield* k = &s->sh[i];
        if (!k->alive || k->dying) continue;
        if (--k->life <= 0) k->dying = 1;
    }
    for (i = 0; i < s->nb; i++) {
        FMBullet* b = &s->b[i];
        if (!b->alive) continue;
        if (fabs(b->x) > OUT_X || fabs(b->y) > OUT_Y) b->dying = 1;
        else if (--b->life <= 0) b->dying = 1;
    }
    for (i = 0; i < s->nm; i++) {
        FMMissile* m = &s->m[i];
        if (!m->alive) continue;
        if (s->tank[m->owner].dead) { m->alive = 0; continue; }  /* guidance target gone */
        double goal = atan2(s->tank[m->owner].ay, s->tank[m->owner].ax);
        double d = goal - m->rot;
        while (d > M_PI) d -= 2.0 * M_PI;
        while (d < -M_PI) d += 2.0 * M_PI;
        if (d > MISSILE_TURN) d = MISSILE_TURN;
        if (d < -MISSILE_TURN) d = -MISSILE_TURN;
        m->rot += d;
        m->vx = cos(m->rot) * MISSILE_SPEED;
        m->vy = sin(m->rot) * MISSILE_SPEED;
        m->travelled += MISSILE_SPEED / 60.0;
        m->armed = m->travelled >= MISSILE_ARM;
        if (--m->life <= 0) m->dying = 1;
    }

    /* ---- 3. physics: integrate + resolve (tanks only) ---- */
    for (i = 0; i < 2; i++) {
        FMTank* t = &s->tank[i];
        if (t->dead) continue;
        t->x += t->vx / 60.0;
        t->y += t->vy / 60.0;
    }
    for (i = 0; i < s->nb; i++) {
        FMBullet* b = &s->b[i];
        if (!b->alive) continue;
        b->x += b->vx / 60.0;
        b->y += b->vy / 60.0;
    }
    for (i = 0; i < s->nm; i++) {
        FMMissile* m = &s->m[i];
        if (!m->alive) continue;
        m->x += m->vx / 60.0;
        m->y += m->vy / 60.0;
    }

    /* tank vs thick arena borders (always) */
    for (i = 0; i < 2; i++) {
        FMTank* t = &s->tank[i];
        if (t->dead) continue;
        if (t->x >  ARENA_X - TANK_RADIUS) {
            double pen = t->x - (ARENA_X - TANK_RADIUS);
            t->x -= pen; if (t->vx > 0) t->vx = 0;
        }
        if (t->x < -ARENA_X + TANK_RADIUS) {
            double pen = (-ARENA_X + TANK_RADIUS) - t->x;
            t->x += pen; if (t->vx < 0) t->vx = 0;
        }
        if (t->y >  ARENA_Y - TANK_RADIUS) {
            double pen = t->y - (ARENA_Y - TANK_RADIUS);
            t->y -= pen; if (t->vy > 0) t->vy = 0;
        }
        if (t->y < -ARENA_Y + TANK_RADIUS) {
            double pen = (-ARENA_Y + TANK_RADIUS) - t->y;
            t->y += pen; if (t->vy < 0) t->vy = 0;
        }
        /* tank vs map walls */
        for (j = 0; j < s->nw; j++)
            resolve_tank_static(t, s->w[j].x, s->w[j].y, s->w[j].hx, s->w[j].hy,
                                s->w[j].c, s->w[j].s);
        /* tank vs shields (Dash layer skips shields) */
        if (!t->dash_t)
            for (j = 0; j < s->nsh; j++) {
                FMShield* k = &s->sh[j];
                if (!k->alive) continue;
                double c = cos(k->rot), sn = sin(k->rot);
                resolve_tank_static(t, k->x, k->y, 0.75, 0.1, c, sn);
            }
    }
    /* tank vs tank (Dash still collides with Tank) */
    {
        FMTank* A = &s->tank[0]; FMTank* B = &s->tank[1];
        if (!A->dead && !B->dead) {
            double dx = B->x - A->x, dy = B->y - A->y;
            double d = sqrt(dx * dx + dy * dy);
            double pen = 2.0 * TANK_RADIUS - d;
            if (pen > 0.0) {
                double nx, ny;
                if (d > 1e-9) { nx = dx / d; ny = dy / d; }
                else { nx = 1.0; ny = 0.0; }
                A->x -= nx * pen / 2; A->y -= ny * pen / 2;
                B->x += nx * pen / 2; B->y += ny * pen / 2;
                double vn = (B->vx - A->vx) * nx + (B->vy - A->vy) * ny;
                if (vn < 0.0) {
                    A->vx += nx * vn / 2; A->vy += ny * vn / 2;
                    B->vx -= nx * vn / 2; B->vy -= ny * vn / 2;
                }
            }
        }
    }

    /* ---- 4. collision events (post-integration positions) ---- */

    /* current-frame aoe masks, computed BEFORE any destruction this frame */
    unsigned cur_tanks[FM_MAX_MISSILES], cur_shields[FM_MAX_MISSILES];
    for (i = 0; i < s->nm; i++) {
        cur_tanks[i] = 0; cur_shields[i] = 0;
        FMMissile* m = &s->m[i];
        if (!m->alive) continue;
        for (j = 0; j < 2; j++)
            if (!s->tank[j].dead) {
                double dx = s->tank[j].x - m->x, dy = s->tank[j].y - m->y;
                if (dx * dx + dy * dy <= (MISSILE_AOE + TANK_RADIUS) * (MISSILE_AOE + TANK_RADIUS))
                    cur_tanks[i] |= 1u << j;
            }
        for (j = 0; j < s->nsh; j++) {
            FMShield* k = &s->sh[j];
            if (!k->alive || k->dying) continue;
            double c = cos(k->rot), sn = sin(k->rot);
            double nx, ny;
            if (circ_obb(m->x, m->y, MISSILE_AOE, k->x, k->y, 0.75, 0.1, c, sn, &nx, &ny) > 0.0)
                cur_shields[i] |= 1u << j;
        }
    }

    /* bullets */
    for (i = 0; i < s->nb; i++) {
        FMBullet* b = &s->b[i];
        if (!b->alive) continue;
        int destroyed = 0;
        /* vs map walls */
        for (j = 0; j < s->nw && !destroyed; j++) {
            double nx, ny;
            if (circ_obb(b->x, b->y, BULLET_RADIUS, s->w[j].x, s->w[j].y,
                         s->w[j].hx, s->w[j].hy, s->w[j].c, s->w[j].s, &nx, &ny) > 0.0)
                destroyed = 1;
        }
        /* vs shields */
        for (j = 0; j < s->nsh && !destroyed; j++) {
            FMShield* k = &s->sh[j];
            if (!k->alive || k->dying) continue;
            double c = cos(k->rot), sn = sin(k->rot), nx, ny;
            if (circ_obb(b->x, b->y, BULLET_RADIUS, k->x, k->y, 0.75, 0.1, c, sn, &nx, &ny) > 0.0) {
                k->hp -= BULLET_DAMAGE;
                if (k->hp <= 0.0) k->dying = 1;
                destroyed = 1;
            }
        }
        /* vs tanks (skip owner; dashing tank is on the Dash layer) */
        for (j = 0; j < 2 && !destroyed; j++) {
            FMTank* t = &s->tank[j];
            if (t->dead || j == b->owner || t->dash_t > 0) continue;
            double dx = t->x - b->x, dy = t->y - b->y;
            double rr = TANK_RADIUS + BULLET_RADIUS;
            if (dx * dx + dy * dy <= rr * rr) {
                fm_damage_tank(s, j, BULLET_DAMAGE);
                destroyed = 1;
            }
        }
        /* vs other bullets: both die */
        for (j = i + 1; j < s->nb && !destroyed; j++) {
            FMBullet* o = &s->b[j];
            if (!o->alive) continue;
            double dx = o->x - b->x, dy = o->y - b->y;
            if (dx * dx + dy * dy <= 4.0 * BULLET_RADIUS * BULLET_RADIUS) {
                o->dying = 1; destroyed = 1;
            }
        }
        /* vs missiles: bullet dies, missile detonates (if armed) */
        for (j = 0; j < s->nm && !destroyed; j++) {
            FMMissile* m = &s->m[j];
            if (!m->alive) continue;
            double dx = m->x - b->x, dy = m->y - b->y;
            double rr = MISSILE_RADIUS + BULLET_RADIUS;
            if (dx * dx + dy * dy <= rr * rr) {
                destroyed = 1;
                if (m->armed) {
                    /* direct "hit" on the bullet is a no-op; blast applies */
                    if (cur_tanks[j] || m->prev_tanks) {
                        for (int k2 = 0; k2 < 2; k2++) {
                            unsigned bit = 1u << k2;
                            if ((cur_tanks[j] & bit) || (m->prev_tanks & bit))
                                fm_damage_tank(s, k2, MISSILE_AREA);
                        }
                    }
                    unsigned sm = cur_shields[j] | m->prev_shields;
                    for (int k2 = 0; k2 < s->nsh; k2++)
                        if (sm & (1u << k2)) s->sh[k2].alive = 0;
                    m->dying = 1;
                } else {
                    m->dying = 1; m->fizzled = 1;   /* unarmed: fizzle */
                    fm_dbg_kind = 20; fm_dbg_x = m->x; fm_dbg_y = m->y; fm_dbg_owner = m->owner;
                }
            }
        }
        if (destroyed) b->dying = 1;
    }

    /* missiles */
    for (i = 0; i < s->nm; i++) {
        FMMissile* m = &s->m[i];
        if (!m->alive) continue;
        int hit_tank = -1, hit_shield = -1, hit_wall = 0, boom = 0;
        fm_dbg_kind = 0;
        /* vs map walls and thin invisible borders */
        for (j = 0; j < s->nw && !boom; j++) {
            double nx, ny;
            if (circ_obb(m->x, m->y, MISSILE_RADIUS, s->w[j].x, s->w[j].y,
                         s->w[j].hx, s->w[j].hy, s->w[j].c, s->w[j].s, &nx, &ny) > 0.0)
                { hit_wall = 1; boom = 1; }
        }
        if (!boom) {
            /* thin border slabs: inner face +-13.700 / +-7.700, thickness 0.1 */
            if (fabs(m->x) > ARENA_X - MISSILE_RADIUS || fabs(m->y) > ARENA_Y - MISSILE_RADIUS)
                { hit_wall = 1; boom = 1; }
        }
        /* vs shields */
        for (j = 0; j < s->nsh && !boom; j++) {
            FMShield* k = &s->sh[j];
            if (!k->alive || k->dying) continue;
            double c = cos(k->rot), sn = sin(k->rot), nx, ny;
            if (circ_obb(m->x, m->y, MISSILE_RADIUS, k->x, k->y, 0.75, 0.1, c, sn, &nx, &ny) > 0.0)
                { hit_shield = j; boom = 1; }
        }
        /* vs tanks: skip owner while unarmed (initCollidingWithTank), skip dashing */
        for (j = 0; j < 2 && !boom; j++) {
            FMTank* t = &s->tank[j];
            if (t->dead || t->dash_t > 0) continue;
            if (j == m->owner && !m->armed) continue;
            double dx = t->x - m->x, dy = t->y - m->y;
            double rr = TANK_RADIUS + MISSILE_RADIUS;
            if (dx * dx + dy * dy <= rr * rr) { hit_tank = j; boom = 1; }
        }
        /* vs other missiles: both detonate */
        if (!boom)
            for (j = i + 1; j < s->nm && !boom; j++) {
                FMMissile* o = &s->m[j];
                if (!o->alive) continue;
                double dx = o->x - m->x, dy = o->y - m->y;
                if (dx * dx + dy * dy <= 4.0 * MISSILE_RADIUS * MISSILE_RADIUS)
                    { hit_tank = -2; boom = 1; }   /* -2 marks missile-missile */
            }

        if (!boom) { m->prev_tanks = cur_tanks[i]; m->prev_shields = cur_shields[i]; continue; }

        fm_dbg_kind = 1; fm_dbg_x = m->x; fm_dbg_y = m->y; fm_dbg_owner = m->owner;
        if (hit_wall) fm_dbg_kind = 2;
        if (hit_shield >= 0) fm_dbg_kind = 3;
        if (hit_tank >= 0) fm_dbg_kind = 4;
        if (!m->armed) { m->dying = 1; m->fizzled = 1; fm_dbg_kind += 10; continue; }

        unsigned bmasks_t = cur_tanks[i] | m->prev_tanks;
        unsigned bmasks_s = cur_shields[i] | m->prev_shields;
        /* direct damage */
        if (hit_tank >= 0) fm_damage_tank(s, hit_tank, MISSILE_DIRECT);
        if (hit_shield >= 0) {
            s->sh[hit_shield].hp -= MISSILE_DIRECT;
            if (s->sh[hit_shield].hp <= 0.0) s->sh[hit_shield].dying = 1;
        }
        /* blast: tanks take 400 unless they already took the direct 600; shields die */
        for (j = 0; j < 2; j++) {
            if (!(bmasks_t & (1u << j))) continue;
            if (j == hit_tank) continue;                 /* DealAtLeast already 600 */
            fm_damage_tank(s, j, MISSILE_AREA);
        }
        for (j = 0; j < s->nsh; j++)
            if (bmasks_s & (1u << j)) s->sh[j].dying = 1;
        m->dying = 1;
        /* missile-missile: the other one detonates too */
        if (hit_tank == -2)
            for (j = i + 1; j < s->nm; j++) {
                FMMissile* o = &s->m[j];
                if (!o->alive) continue;
                double dx = o->x - m->x, dy = o->y - m->y;
                if (dx * dx + dy * dy <= 4.0 * MISSILE_RADIUS * MISSILE_RADIUS) {
                    if (o->armed) {
                        unsigned bt = cur_tanks[j] | o->prev_tanks;
                        unsigned bs = cur_shields[j] | o->prev_shields;
                        for (int k2 = 0; k2 < 2; k2++)
                            if (bt & (1u << k2)) fm_damage_tank(s, k2, MISSILE_AREA);
                        for (int k2 = 0; k2 < s->nsh; k2++)
                            if (bs & (1u << k2)) s->sh[k2].dying = 1;
                    }
                    o->dying = 1;
                }
            }
    }

    /* ---- 5. zone ---- */
    s->frame++;
    {
        int el = s->frame - ZONE_START;
        if (el < 0) el = 0;
        if (el > ZONE_SHRINK) el = ZONE_SHRINK;
        double scale = 1.0 - (double)el / (double)ZONE_SHRINK;
        s->zx = ARENA_X * scale;
        s->zy = ARENA_Y * scale;
        if (s->frame > ZONE_START || el > 0) {
            for (i = 0; i < 2; i++) {
                FMTank* t = &s->tank[i];
                if (t->dead || t->dash_t > 0) continue;
                if (fabs(t->x) > s->zx || fabs(t->y) > s->zy)
                    fm_damage_tank(s, i, ZONE_DPS / 60.0);
            }
        }
    }
}

/* ---------------- setup ---------------- */

void fm_reset(FMState* s)
{
    memset(s, 0, sizeof(FMState));
    s->tank[0].x = -10.0; s->tank[0].y = 0.0;
    s->tank[0].ax = 1.0;  s->tank[0].ay = 0.0;
    s->tank[0].lmx = 1.0; s->tank[0].lmy = 0.0;
    s->tank[0].hp = MAX_HP;
    s->tank[1].x = 10.0;  s->tank[1].y = 0.0;
    s->tank[1].ax = -1.0; s->tank[1].ay = 0.0;
    s->tank[1].lmx = -1.0; s->tank[1].lmy = 0.0;
    s->tank[1].hp = MAX_HP;
    s->zx = ARENA_X; s->zy = ARENA_Y;
    s->winner = -1;
}

void fm_set_walls(FMState* s, const double* walls, int n)
/* walls: n rows of [x, y, hx, hy, rot] (view convention) */
{
    int i;
    for (i = 0; i < n && i < FM_MAX_WALLS; i++) {
        s->w[i].x = walls[5 * i + 0];
        s->w[i].y = walls[5 * i + 1];
        s->w[i].hx = walls[5 * i + 2];
        s->w[i].hy = walls[5 * i + 3];
        double r = walls[5 * i + 4];
        s->w[i].c = cos(r);
        s->w[i].s = sin(r);
    }
    s->nw = i;
}

void fm_get_dbg(int* kind, double* x, double* y, int* owner)
{
    *kind = fm_dbg_kind; *x = fm_dbg_x; *y = fm_dbg_y; *owner = fm_dbg_owner;
}

/* ================= X2: candidate-evaluator rollout planner =================
 * For each of the 24 candidate directions, roll the FM forward `frames`
 * frames against an ensemble of open-loop enemy policies (drift / orbit x2 /
 * retreat, all of them fanning and missiling the moment their cooldowns allow,
 * aiming at our predicted position).  Cost = HP lost along the way (zone
 * bleed included by the FM itself) plus an optional per-frame zone-pressure
 * term.  Out: worst-case cost per direction (max over policies).
 * The enemy's buttons are computed at every decision frame from its live FM
 * state, so its fans/warheads interleave with ours exactly as in the engine.
 */

enum { FM_POL_DRIFT = 0, FM_POL_ORBIT_CCW = 1, FM_POL_ORBIT_CW = 2, FM_POL_APPROACH = 3,
       FM_POL_WINDOW = 4 };

static void pol_act(const FMState* s, int en, int me, int kind, FMAct* a)
{
    const FMTank* e = &s->tank[en];
    const FMTank* m = &s->tank[me];
    double dx = m->x - e->x, dy = m->y - e->y;
    double d = sqrt(dx * dx + dy * dy);
    if (d < 1e-6) { dx = 1.0; dy = 0.0; d = 1.0; }
    double ux = dx / d, uy = dy / d;
    double mx, my;
    double sp = sqrt(e->vx * e->vx + e->vy * e->vy);
    switch (kind) {
        case FM_POL_ORBIT_CCW: mx = -uy; my = ux; break;
        case FM_POL_ORBIT_CW:  mx = uy; my = -ux; break;
        case FM_POL_APPROACH:  mx = ux; my = uy; break;
        case FM_POL_WINDOW:    /* window-timer: hold the 3.2..5.5 band, fan
                                  ONLY while OUR gun is spent.  This is the
                                  harasser/joker identity the generic
                                  on-cooldown ensemble mis-times (X2
                                  forensics, harasser 977028012). */
            if (d < 3.2)      { mx = -ux; my = -uy; }
            else if (d > 5.5) { mx = ux;  my = uy;  }
            else              { mx = -uy; my = ux;  }
            break;
        default:               /* drift: keep moving, else close on us */
            if (sp > 1.0) { mx = e->vx / sp; my = e->vy / sp; }
            else          { mx = -ux; my = -uy; }
            break;
    }
    double tx = m->x + m->vx * 0.3 - e->x;
    double ty = m->y + m->vy * 0.3 - e->y;
    double tn = sqrt(tx * tx + ty * ty);
    double ax, ay;
    if (tn > 1e-6) { ax = tx / tn; ay = ty / tn; }
    else           { ax = -ux; ay = -uy; }
    a->mx = mx; a->my = my; a->ax = ax; a->ay = ay;
    a->mg = (e->cd_mg == 0);
    a->ms = (e->cd_ms == 0);
    if (kind == FM_POL_WINDOW) {
        /* the window-timer's steel only flies inside OUR reload window */
        a->mg = a->mg && (m->cd_mg > 0.35);
        a->ms = a->ms && (m->cd_ms > 0.20);
    }
    a->sh = 0; a->da = 0;
}

#define FM_PLAN_DIRS 24

/* X3c: dash0 = candidate initiates a dash along its own direction at the
 * first frame of the horizon (engine rule: dash rides the movement input,
 * 9 immune frames, 3.75 u, collides with Tank+Wall).  Comparing
 * fm_plan vs fm_plan_dash per direction prices the dash ladder with the
 * forward model: endorse when dashing buys worst-case HP, veto when the
 * 3.75 u commitment lands in a warhead lane / corner / their hull. */
static void plan_core(const FMState* s0, int me, const int* kinds, int n_pol,
                      int frames, double w_dmg, double w_zone, int dash0,
                      double* out)
{
    int en = 1 - me;
    const FMTank* E = &s0->tank[en];
    if (n_pol <= 0) { for (int d = 0; d < FM_PLAN_DIRS; d++) out[d] = 0.0; return; }
    for (int d = 0; d < FM_PLAN_DIRS; d++) {
        double ang = 2.0 * M_PI * d / FM_PLAN_DIRS;
        FMAct mine;
        mine.mx = cos(ang); mine.my = sin(ang);
        mine.ax = 1.0; mine.ay = 0.0;
        mine.mg = 0; mine.ms = 0; mine.sh = 0; mine.da = 0;
        double worst = -1e30;
        for (int p = 0; p < n_pol; p++) {
            FMState s = *s0;
            FMAct ea;
            double cost = 0.0;
            for (int f = 0; f < frames && !s.over; f++) {
                pol_act(&s, en, me, kinds[p], &ea);
                /* my candidate fights back exactly like the enemy ensemble:
                   re-aim each decision frame, fan + warhead on cooldown.
                   Without this the rollout prices every close candidate as
                   suicide (we eat a full second of fire while returning
                   none) and the overlay degenerates into permanent kiting. */
                if (f % 4 == 0) {
                    const FMTank* M2 = &s.tank[me];
                    const FMTank* E2 = &s.tank[en];
                    double tx = E2->x + E2->vx * 0.3 - M2->x;
                    double ty = E2->y + E2->vy * 0.3 - M2->y;
                    double tn = sqrt(tx * tx + ty * ty);
                    if (tn > 1e-6) { mine.ax = tx / tn; mine.ay = ty / tn; }
                    mine.mg = (M2->cd_mg == 0);
                    mine.ms = (M2->cd_ms == 0);
                }
                mine.da = (dash0 && f == 0 && s.tank[me].cd_da == 0);
                double hp0 = s.tank[me].hp;
                if (me == 0) fm_step(&s, &mine, &ea);
                else         fm_step(&s, &ea, &mine);
                double dmg = hp0 - s.tank[me].hp;
                if (dmg > 0.0) cost += dmg * w_dmg;
                /* net ledger: damage we deal inside the horizon discounts the
                   danger (an HP lead converts to zone/doctrine advantage) */
                if (s.tank[en].hp < E->hp)
                    cost -= (E->hp - s.tank[en].hp) * w_dmg * 0.5;
                if (w_zone > 0.0 &&
                    (fabs(s.tank[me].x) > s.zx || fabs(s.tank[me].y) > s.zy))
                    cost += w_zone;
            }
            if (s.tank[me].dead) cost += 1e6;   /* dying inside the horizon */
            if (cost > worst) worst = cost;
        }
        out[d] = worst;
    }
}

void fm_plan(const FMState* s0, int me, const int* kinds, int n_pol, int frames,
             double w_dmg, double w_zone, double* out)
{
    plan_core(s0, me, kinds, n_pol, frames, w_dmg, w_zone, 0, out);
}

void fm_plan_dash(const FMState* s0, int me, const int* kinds, int n_pol,
                  int frames, double w_dmg, double w_zone, double* out)
{
    plan_core(s0, me, kinds, n_pol, frames, w_dmg, w_zone, 1, out);
}
