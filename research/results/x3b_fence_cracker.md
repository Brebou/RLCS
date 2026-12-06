# X3b - Fence-cracker: warhead through the picket when ahead

## Structural hole (FM-guided forensics, fresh-seed turtle 328980572)
Base (FM=0) Vulture lost one side 334/0 at 2502 frames. Decode:

- t=25-41, knife-mid range (d 2.2-7.6), Vulture AHEAD +120 on the ledger
  (940 vs 820). Turtle re-casts its shield on a ~2.0 s cycle (cooldown
  exactly 2.0 s, `ShieldAbility.cs`); the picket absorbs every fan at
  ~12 hp/s while the zone clock burns the lead away.
- Vulture's `cd_ms` sat at 0.00 for 10+ s of wall-clock: EVERY missile
  launch gate above the new clause (KNIFE WARHEAD, CAMPED-CAMPER) is
  gated on `lead < -60` - the tube is only ever armed when BEHIND.
- The game collapsed into a point-blank chaos trade (d < 1.2, their fire
  spawning inside our fence plane) that the ledger could not survive.

General statement: **an ahead Vulture has no fence answer** - the missile
ladder treats the warhead as a desperation tool, so vs a shield-spammer
the whole engagement degenerates into attrition the picket wins.

## Fix (two parts)
1. **Detector bug (load-bearing)**: the shield re-cast counter gated on
   `cd_sh > 9.5`, but shield COOLDOWN is 2.0 s - `en_sh` could NEVER
   increment, for any opponent, ever. Now gates at `> 1.8`.
2. **FENCE-CRACKER clause** in the missile ladder (before `pin`): when
   the enemy has re-cast shields >= 2x, 3.0 <= d <= 6.8 (self-blast
   guard: detonation >= 1.0 from us), tube ready, our lane clear, and
   the picket is visible in the obb -> fire the warhead. Fires when
   AHEAD: this is ledger conversion, not desperation.

## Validation (all green)
- Turtle 328980572: both sides Win (158.4/0 - the fence cracked at
  t=16.6, en_sh=8; 880/0 mirrored side).
- 21 spot rows vs stonewall/harasser/joker/vice/turtle/sentinel/rush
  (standing-RR seeds): 0 outcome changes.
- Standing RR v17 (1260 jobs, 0 errors): **Vulture 120/120** - and the
  two v16 knife-flip losses (warden 911707906, dancer 94121376) are
  HEALED (+2 vs v16). Population: dancer -1, warden -1 (both extra
  losses to Vulture), all 19 others unchanged.
- Fresh-seed RR (salt 777001, 840 jobs): **80/80**, turtle hole closed,
  no new flips. First configuration of the X-series to sweep both
  benchmarks.

## Notes
- The en_sh fix also feeds the memory bucket (shield-rate feature), so
  this is a genuine observation repair, not an opportunistic gate.
- Standing RR is now clean 120/120 with FM OFF - the fence-cracker is a
  base wedge, always active (no VULTURE_FM dependency).
