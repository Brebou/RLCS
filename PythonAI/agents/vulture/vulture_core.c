/*
 * VULTURE hot-path core (C, compiled once via ctypes at import).
 *
 * Scores N candidate movement directions for the tank at 15 Hz decision rate.
 * Everything is plain floats; the Python side owns the hierarchy (phases,
 * weapon timing, memory) and calls vc_score once per decision.
 *
 * Scoring model (weights are engine-true):
 *   - Bullets: analytic closest-approach per candidate (relative motion),
 *     penalty grows as CPA closes and as time-to-impact shrinks.
 *   - Missiles: same with blast radius 1.5 (missile r=0.3 + hull 0.419 + margin).
 *   - Walls/shields: OBB sweep of the candidate path (5 samples), hull r=0.45.
 *   - Borders: hard penalties past |x|=12.8, |y|=7.3 (inner stop ~13.3/7.3).
 *   - Zone: penalty for each sample outside the safe half-size (margin 0.5).
 *   - Enemy: hull-overlap ban, muzzle-band pre-burst (their MG cd < 0.55),
 *     attraction when their gun is down.
 *   - Approach / weave / LOS openness terms (phase-driven from Python).
 */

#include <math.h>
#include <string.h>

#define SPEED      7.0f
#define TS_N       5
static const float TS[TS_N] = {0.00f, 0.12f, 0.25f, 0.45f, 0.70f};

static inline float fdot(float ax, float ay, float bx, float by) {
    return ax * bx + ay * by;
}

/* Chebyshev-style overflow of a point outside an OBB (negative = inside). */
static inline float obb_over(float px, float py, float cx, float cy,
                             float hx, float hy, float ca, float sa) {
    float dx = px - cx, dy = py - cy;
    float lx =  dx * ca + dy * sa;
    float ly = -dx * sa + dy * ca;
    float ox = fabsf(lx) - hx, oy = fabsf(ly) - hy;
    return ox > oy ? ox : oy;
}

/* Stride-7 OBB array: cx,cy,hx,hy,cos,sin,type (0 wall,1 enemy shield,2 own) */
static int seg_blocked_px(float ax, float ay, float bx, float by,
                          const float* ob, int no, float thick) {
    for (int k = 1; k <= 8; k++) {
        float t = k / 9.0f;
        float px = ax + (bx - ax) * t;
        float py = ay + (by - ay) * t;
        for (int i = 0; i < no; i++) {
            const float* o = ob + i * 7;
            if (obb_over(px, py, o[0], o[1], o[2], o[3], o[4], o[5]) < thick)
                return 1;
        }
    }
    return 0;
}

__attribute__((visibility("default")))
int vc_score(
    float mex, float mey, float envx_me, float envy_me /* unused hook */,
    float enx, float eny, float en_cmg, float en_moving_in,
    float weave_sign, float weave_w, float approach_w,
    const float* bullets, int nb,      /* x,y,vx,vy         stride 4 */
    const float* missiles, int nm,     /* x,y,vx,vy         stride 4 */
    const float* ob, int no,           /* stride 7, see above        */
    float zhx, float zhy, int zone_active, float zone_w, float center_w,
    float en_hp_frac, float me_hp_frac,
    const float* cands, int nc,        /* unit dirs, stride 2        */
    float* out)                        /* nc scores                  */
{
    float ux = enx - mex, uy = eny - mey;
    float dl = sqrtf(ux * ux + uy * uy);
    if (dl < 1e-6f) { ux = 1.0f; uy = 0.0f; dl = 1.0f; }
    ux /= dl; uy /= dl;

    for (int c = 0; c < nc; c++) {
        float cx = cands[c * 2], cy = cands[c * 2 + 1];
        float s = 0.0f;

        /* ---- path sampling: walls, borders, zone, shields ---- */
        float coll = 0.0f, zpen = 0.0f, shpen = 0.0f;
        for (int k = 0; k < TS_N; k++) {
            float t = TS[k], tw = 1.0f + t;
            float px = mex + cx * SPEED * t;
            float py = mey + cy * SPEED * t;
            for (int i = 0; i < no; i++) {
                const float* o = ob + i * 7;
                float ov = obb_over(px, py, o[0], o[1], o[2], o[3], o[4], o[5]);
                if (ov < 0.45f) {           /* inside box expanded by hull r */
                    float w = o[6] == 0.0f ? 800.0f : (o[6] == 1.0f ? 500.0f : 140.0f);
                    float depth = 0.45f - ov;
                    if (depth > 2.0f) depth = 2.0f;
                    coll += w * tw * depth;
                }
            }
            if (zone_active) {
                /* ENGINE-TRUE CENTRE RULE (GameRules.cs: damage applies to
                 * a ship whose CENTRE is outside the safe rectangle) - the
                 * old 0.5 margin priced safe positions as bleeding, and in
                 * the late rect (t=37: +-1.39 x 0.79) that tripled the
                 * effective exclusion and handed the centre-squat for free
                 * (traced vice 119737845: we hovered at |y|=1.1 OUTSIDE
                 * while vice held (0,0) bleed-free and won the race).
                 * Small 0.15 guidance margin; rate doubles when the rect
                 * is tiny (bleed is then the dominant clock). */
                float zr = zhx < 2.5f ? 225.0f : 150.0f;
                float ox = fabsf(px) - (zhx - 0.15f);
                float oy = fabsf(py) - (zhy - 0.15f);
                if (ox > 0.0f) zpen += ox * zr * tw;
                if (oy > 0.0f) zpen += oy * zr * tw;
            }
        }
        s -= coll + zpen + shpen;

        /* ---- borders ---- */
        float fx = mex + cx * SPEED * 0.7f;
        float fy = mey + cy * SPEED * 0.7f;
        if (fabsf(fx) > 12.8f) s -= (fabsf(fx) - 12.8f) * 600.0f;
        if (fabsf(fy) > 7.30f) s -= (fabsf(fy) - 7.30f) * 600.0f;

        /* ---- bullets: analytic CPA per candidate ---- */
        for (int i = 0; i < nb; i++) {
            const float* b = bullets + i * 4;
            float rx = b[0] - mex, ry = b[1] - mey;
            float wx = b[2] - cx * SPEED, wy = b[3] - cy * SPEED;
            float w2 = wx * wx + wy * wy;
            if (w2 < 0.25f) continue;
            float ts = -fdot(rx, ry, wx, wy) / w2;
            if (ts < 0.0f) ts = 0.0f;
            if (ts > 0.70f) continue;
            float px = rx + wx * ts, py = ry + wy * ts;
            float d = sqrtf(px * px + py * py);
            if (d < 1.05f)
                s -= (1.05f - d) * (1.30f - ts) * 95.0f;
        }

        /* ---- missiles: wider CPA ---- */
        for (int i = 0; i < nm; i++) {
            const float* b = missiles + i * 4;
            float rx = b[0] - mex, ry = b[1] - mey;
            float wx = b[2] - cx * SPEED, wy = b[3] - cy * SPEED;
            float w2 = wx * wx + wy * wy;
            if (w2 < 0.25f) continue;
            float ts = -fdot(rx, ry, wx, wy) / w2;
            if (ts < 0.0f) ts = 0.0f;
            if (ts > 0.90f) continue;
            float px = rx + wx * ts, py = ry + wy * ts;
            float d = sqrtf(px * px + py * py);
            if (d < 1.50f)
                s -= (1.50f - d) * (1.30f - ts) * 130.0f;
        }

        /* ---- enemy interaction (evaluated at predicted mid-point) ---- */
        float px = mex + cx * SPEED * 0.25f;
        float py = mey + cy * SPEED * 0.25f;
        float dexx = px - enx, dexy = py - eny;
        float dex = sqrtf(dexx * dexx + dexy * dexy);
        if (dex < 0.90f) {
            s -= 600.0f;                                   /* hull overlap */
        } else if (en_cmg < 0.55f) {
            if (dex < 1.70f) s -= (1.70f - dex) * 240.0f;  /* muzzle band  */
        } else {
            float gain = 2.20f - dex;                       /* gun down: close */
            if (gain > 0.0f) s += gain * (80.0f + 120.0f * (1.0f - en_hp_frac));
        }
        (void)en_moving_in;

        /* ---- drive terms ---- */
        s += fdot(cx, cy, ux, uy) * approach_w;
        s += (cx * uy - cy * ux) * weave_sign * weave_w;

        if (center_w != 0.0f) {
            float ex = mex + cx * SPEED * 0.7f;
            float ey = mey + cy * SPEED * 0.7f;
            s -= sqrtf(ex * ex + ey * ey) * center_w;
        }

        /* ---- LOS openness to enemy (walls + enemy shields) ---- */
        {
            int blocked_all = 0, blocked_hard = 0;
            for (int k = 1; k <= 8; k++) {
                float tt = k / 9.0f;
                float qx = mex + (enx - mex) * tt;
                float qy = mey + (eny - mey) * tt;
                for (int i = 0; i < no; i++) {
                    const float* o = ob + i * 7;
                    if (o[6] > 1.5f) continue;             /* own shields don't count */
                    if (obb_over(qx, qy, o[0], o[1], o[2], o[3], o[4], o[5]) < 0.05f) {
                        blocked_all = 1;
                        if (o[6] < 0.5f) blocked_hard = 1;
                    }
                }
            }
            if (blocked_all) s -= 45.0f;
            if (blocked_hard) s -= 30.0f;
        }

        out[c] = s;
    }
    return 0;
}

/* Python-side corridor + dash-landing helpers. */
__attribute__((visibility("default")))
int vc_corridor_blocked(
    float ax, float ay, float bx, float by,
    const float* ob, int no, float thick)
{
    return seg_blocked_px(ax, ay, bx, by, ob, no, thick);
}

__attribute__((visibility("default")))
int vc_landing_bad(
    float lx, float ly,
    float enx, float eny, float en_cmg,
    float zhx, float zhy, int zone_active,
    const float* ob, int no)
{
    if (fabsf(lx) > 12.8f || fabsf(ly) > 7.30f) return 1;
    if (zone_active && (fabsf(lx) > zhx - 0.05f || fabsf(ly) > zhy - 0.05f)) return 1;
    for (int i = 0; i < no; i++) {
        const float* o = ob + i * 7;
        if (obb_over(lx, ly, o[0], o[1], o[2], o[3], o[4], o[5]) < 0.45f)
            return 1;
    }
    if (en_cmg < 0.55f) {
        float dx = lx - enx, dy = ly - eny;
        if (sqrtf(dx * dx + dy * dy) < 1.2f) return 1;
    }
    return 0;
}
