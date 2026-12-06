# Population Round 3 - Stonewall floor lift (24 -> 39/120)

## Context
Open-loop round 3, floor-focused per the balance-from-the-top doctrine.
Floor bot: stonewall, stuck at 24/120 since round 2 (was 38 in round 1),
winless vs 11 of 20 opponents.

## Forensics (joker 862777806, stonewall side L, Loss 0/31.7 @ 33 s)
Two general death mechanisms, both fortress-native failures:
1. STATIC SILHOUETTE - garrison converges to anchor and freezes 18 s
   (-1.63,-0.16); any committer pre-aims a fixed target for free.
2. BREACH DEATH - once the enemy crosses inside the picket plane
   (d < 2.0) their fire spawns unblockable point-blank while the
   lane-discipline gun trades single shots; died 220 vs 32 with the
   gun cold (cd 1.35) at knife range, wall irrelevant.

## Fix (personality-fitted, no mobility heuristic added)
- RAMPART PATROL: slow lissajous walk ~2.45 u/s on the anchor instead
  of freezing (patrol, never a dash - identity kept).
- BROADSIDE AT THE BREACH: at d < 3.4 with the gun ready, fire the full
  fan regardless of lane discipline (at knife range the fan is the
  wall's voice; single-lane shots lose every trade).
- RETIRE BEHIND THE WALL: while the broadside reloads at d < 3.4, the
  line gives ground biased centerward so the enemy's next fan has to
  cross the picket plane again.

## Variants tried and retired (evidence-kept)
- Steel-gated retreat (yield only under fire): 29/120 - closers punish
  conditional ground.
- Broadside-only, stand ground: 30/120 - the reload window is the leak.
- Unconditional retire: **37/120 isolated row, 39/120 full RR**.

## RR v16 movement (1260 jobs, 0 errors, Vulture 120/120 held)
- stonewall 24 -> 39 (+15, biggest single-round lift of the loop)
- gains: striker +2, feinter +3, harasser +2, sentinel +1, edgerunner +1
- collateral (next round's training signal): warden -4, ghost -4,
  shutter -3, turtle -2, rush -2, kite -2, farmer -2, tumbler -1
- bottom-7 sum 244 -> 248; no nerf tool used anywhere.

## X2 prelude (this round also closed the FM planner arc)
- vulture_fm.c fm_plan(): 24-dir x 4-policy symmetric rollout planner;
  targeted A/B 36/36 vs 34/36 off; standing RR 119/120 (blend 0.5);
  fresh-seed RR 840 games 78/80 vs 79/80 off => wash on the population,
  default OFF (VULTURE_FM=1 knob), FM library stays as the X3/RHEA
  foundation (0.98 us/frame, 1 s horizon <= 0.089 u fidelity).
