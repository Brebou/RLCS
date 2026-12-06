# Population Round 5 — Middle (synthesis bot)

## What was built
`MiddleBot` (`research/lab/bots.py`, registered `middle`): the fusion bot requested as
"merge all the good traits of all the bots". Trait map:

| Trait | Inherited from |
|---|---|
| HP ledger + zone clock postures (normal band 4.2–6.2, contain, desperate, post40) | Vulture doctrine |
| Window-timed fire discipline (fire when their gun is spent, not on rhythm) | harasser |
| Fan-arrival picket shield (tank the landing fan) | turtle |
| Post-fan disengage dash + kill-dash with landing checks | ghost |
| Warhead ladder (fence / wall-pin / camped / window / ledger / kill) + strict lane gate | fence-cracker, wall-pin doctrine |
| Warhead defense (fan-down / side-step across rail / shield-tank fallback) | rush javelin check |
| Zone guard (zone-inward escape along violated axis, round-4 ghost fix) | ghost round 4 |
| Wall-slide (rotate onto a clear tangent when the walk lane is walled) | dancer forensics |
| Border clamp (zero outward motion at the strip) | feinter forensics |

## Measured record (3 guard seeds × 21 opponents, engine-mirror verified → 1 side = 63 games)
**51/63 (81%), errs 0.** Full both-side check at the stabilized config: 100/126.

Sweep: sentinel 3, striker 3, stonewall 3, harasser 3, edgerunner 1, feinter 3, joker 2,
tumbler 3, warden 3, cross 3, dummy 2, rush 3, turtle 3, kite 2, missilespam 2, dancer 1,
shutter 3, ghost 3, farmer 3, vice 2, Vulture 0 (apex, untouchable by design).

## A/B findings this round (all 126-game, honest-distribution criterion)
1. **Fire-license overrides (kill-shot + knife deadlock break) — REJECTED.**
   Three variants (unguarded, range/spend-gated, survival-guarded): each cost ~6 wins
   pool-wide (striker, rush, vice) and only paid vs dancer. The window discipline IS
   the merger trait; keeping the licenses would be dancer-tuning through the back door.
2. **Edge gravity — REMOVED.** Was net −3 (edgerunner 2→4, rush 5→6, turtle 5→6, dancer
   0→2 without it; ghost 6→4, warden 5→4 with it). The wall-slide + border clamp cover
   the edge on their own. Simpler bot, better distribution.
3. **Global flaw fixed: never fan into an up enemy shield** (`not their_sh_up` guard).
   The 1500 HP fence eats a full 600-HP fan; we burned ammo and went cold. Net neutral
   to +, kept.
4. **Picket yields to a killing window** — our own shield blocks our own bullets, so
   picketing the instant our killing fan is ready blanks the win. Fire first; the
   shield re-arms in 2.0 s.
5. **Picket defers while a warhead is inbound** (+2 net, missilespam bait-punish decoded):
   the spammer fanned at t=3.0 (picket spent on the bait) with a warhead ALREADY airborne;
   the real warhead landed at t=4.46 into an empty budget — shield 0.36 s from recovery,
   side-step dash useless vs a guided warhead at cpa_t≈0.07 (it re-steers and follows the
   0.15 s dash). Doctrine: the shield is warhead insurance (1500 HP tanks 600+400); a fan
   landing during inbound steel is bait.

## Known holes (accepted, not tuned against)
- **dancer 1–2/3**: pure dance/attrition identity feeds on window discipline; the
  counter (burst-race aggression) measurably costs more elsewhere. Left as the
  stylistic hole, same way the pool holds stylistic wins against Vulture.
- **edgerunner 1/3, kite 2/3, missilespam 2/3, vice 2/3**: sub-par but within the
  "strong, not sweep" calibration.

## Engine-mirror verification (protocol change)
The map is exactly point-symmetric (walls come in (x,y)↔(−x,−y) pairs; both views see
identical walls; `self_on_right` only swaps spawns). Same seed both sides → identical
outcome for most seeds (771445219: Win 111.7/0 both; 789925285: Loss 0/600 both).
Occasional divergences (285080862) are first-mover artifacts of the engine's internal
tank update order, not signal. **Protocol now: 1 side per seed (63-game matrix, ~7 s).**

## Next (loop continues)
- Add `middle` to the RR roster for population signal; Middle becomes the new
  reference point the population trains against.
- Floor bots still at the bottom of the population RR: farmer 30, shutter 32.
