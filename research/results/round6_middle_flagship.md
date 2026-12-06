# Population Round 6 — Middle rebuilt as the synthesis flagship + farmer floor-lift

## Middle v2 (user directive: "at least at the level of Vulture and even better")
Round 5's Middle (Python distillation of pool traits, 92/126) failed the directive
because Vulture's machinery already supersets every pool trait in trace-hardened
form: `fan_clear` corridors refuse fans into up enemy shields, `_tube_hot` defers
the fence while their warhead tube is hot, self-mute awareness (`mg=0` on fresh
fence), knife-race first-mover and bleed-race forced-fire gates. A re-distillation
is a strict subset by construction.

**Middle v2 = Vulture's full stack + the FM forward-model planner always ON**
(`fm=True, fm_dash_base=True` — C rollouts, 24-dir × 4-policy, lethality veto,
dash pricing). This is the deep-exploration directive (complex C algorithms under
the 5 ms budget) expressed as a bot: general planning capability, not opponent
tuning. Vulture keeps FM OFF (perturbation tax on its seed-tuned equilibrium).

Engineering: the FM switch moved from module-level `_FM_ON` (process-global env,
contamination risk) to per-instance flags (`policy.Vulture(fm=..., fm_dash_base=...)`);
verified Vulture stays OFF while Middle is ON in the same worker process.

The round-5 Python Middle survives as `middlelite` (population diversity).

## Measured
- **Middle matrix (21 opponents + Vulture, 3 seeds, engine-mirrored): 62/63** —
  sweeps the pool AND Vulture 3/3; sole drop 1 sentinel game.
- **Full RR (22 bots, 3 seeds/side, 1386 games, 0 err): middle 124/126** — new apex.
- **Vulture 122/126: all 4 losses are to middle; still perfect vs the rest of the
  pool** (no refactor regression).
- per-opponent: striker 93, feinter 84, ghost/harasser/dancer 74-75, missilespam 67,
  tumbler 64, cross 62, warden/edgerunner 61, rush 59, turtle 57, farmer 53,
  joker 51, sentinel 48, vice 43, kite 37, stonewall 33, shutter 30, dummy 13 (control).

## Farmer floor-lift (personality-fitted, +22 on pool record)
Field forensics (harasser 202201384): farmer walked to its campsite and FROZE —
zero movement, zero fire, zero shield for 12 s while the enemy circled at 12.7 u,
then walked in and fanned a statue down 640→0 in 2.5 s (farmer dealt 60 all game).
Two fixes, both in the farmer's own idiom (patient zone farmer, never a statue):
1. Camped ≠ parked: slow orbit around the home point + graze away from anything
   closing inside 10 (the pen fence stays at fan range; the zone clock is ours).
2. Shield trigger moved from cd-jump sniffing (which missed casts entirely —
   cd_sh stayed 0.00 through a 660 HP fan death) to bullet-rail detection
   (any enemy bullet reaching us within 0.5 s, lat < 1.6).
3. Fire discipline: shoot the herd when it stops moving (espeed < 6) — a fan at
   a 7 u/s orbiter whiffs and every whiff opens our reload window to a rhythm bot.
   Warheads reserved for harvest (slow enemy, threatened lane, or cull < 500 HP).
Result: 31/120 (26%) → **53/120 (44%)** excluding middle games; direct flips vs
feinter and ghost; sent the RR winrate from floor-2 to mid-pack.

## Open-loop state after round 6
- Apex: middle 124/126 (FM planner = the structural edge).
- Vulture 122/126 (perfect vs pool, loses the planner race to middle).
- Floor now: shutter 30, stonewall 33, kite 37 (dummy 13 = control, untouched).
- Protocol: engine-mirror verified → 1 side per seed in iteration matrices.

## Next (loop continues)
- Round 7 floor work: shutter (30), stonewall (33), kite (37) — field forensics
  first, personality-fitted fixes only.
- middlelite stays in the registry as a mid-tier sparring partner.
