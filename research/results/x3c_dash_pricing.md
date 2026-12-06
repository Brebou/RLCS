# X3c - Dash pricing inside the FM rollout (knob-only, default OFF)

## What was built
- C core: `fm_plan_dash` (shared `plan_core` with a `dash0` flag): the same
  24-direction worst-case rollout, but the candidate dashes along its own
  direction at frame 0 (engine rule: dash rides the movement input, 9
  i-frames, 3.75 u, collides Tank+Wall).
- Python: `fm_overlay(..., dash0=True)`; per-decision gain vector
  `gain[i] = base[i] - dash[i]` cached for the dash ladder.
- Two coordinated actions, both FM-gated:
  - **VETO**: drop a ladder-selected dash whose commitment measurably
    worsens the 1 s horizon (warhead lane / corner / hull). Fallback scan
    skipped too (it would re-arm a neighbor of the same bad lane).
    Exempt: kill-dash, post-fan, dash-in (forensic wedges; the rollout
    cannot see the i-frame asymmetry of leaving an unblockable band).
  - **ENDORSE**: when the ladder gives no dash, the gun is spent anyway
    (mg=0 edge free), and dashing along the commanded movement buys
    worst-case HP - with a dash-calendar guard (`not (d<2.6 & en_cd<1.0)`,
    the vice-789925285 inversion).
- `VULTURE_FM_DASH_BASE=1` also runs the pricing with the movement overlay
  OFF (base-wedge candidate test).
- Cost: ~120 us per call, only every 2nd decision when gated. Budget fine.

## The model is right (sanity)
At knife range the gain vector prices every enemy-facing direction as
death (-1e6): dashing INTO the opponent at d~3 = point-blank exposure.
Doctrine-consistent.

## Results (honest, three benchmarks)
| config | guard A/B (36) | standing RR | fresh RR (80) |
|---|---|---|---|
| base (X3b fence)      | 34/36 | 120/120 | 80/80 |
| +dash base wedge      | 35/36 | 118/120 | 78/80 |
| +dash inside full FM  | 35/36 | (not run - same class) | - |

- Base wedge fixed the stonewall 285080862 knife-death (0/460 -> 298/0,
  116/0) and healed both harasser knife games on the guard seeds
  (15/0-0/260 -> 289/0, 271/0), with broad margin improvements.
- But it flips ~2 knife games on BOTH the standing seeds (harasser
  9881733 R, joker 290439291 R) AND the fresh seeds (harasser 746952694
  R, warden 19092731 R). Third configuration in a row with the same
  signature: the perturbation tax, not a model error.

## Decision
Default OFF, part of the `VULTURE_FM=1` bundle (dash pricing on there by
default, `VULTURE_FM_DASH=0` sub-off, `VULTURE_FM_DASH_V/E` thresholds,
`VULTURE_FM_DASH_BASE=1` for the standalone base-wedge mode). This is the
third independent confirmation of the X2/X3a doctrine: at this level the
standing knife games decide on coin-flip-scale perturbations; keep the
forward model as a knob and as a forensic instrument, not as a standing
re-orderer.
