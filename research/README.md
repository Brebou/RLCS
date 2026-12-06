# Automathon Research Project — Vulture & the Self-Improving Population

Synthesis of the whole research effort on **Automathon 1.0.0** (antorchn/automathon):
a fixed-point, 60 Hz deterministic 1-v-1 tank duel. Two products came out of it:

1. **Vulture** — our competition agent: a C-scored, hierarchical-heuristic duelist.
   Live at `PythonAI/agents/vulture/` (snapshot copy in `research/snapshot_vulture_agent/`).
2. **A self-improving opponent population** — 20 bots of distinct "personality"
   raised together under an open-loop recursive-improvement protocol, so that a
   win against any of them is meaningful rather than an artifact of incompetence.

Everything below was established by **tracing deterministic matches** (engine
source verified, no guessing) — every behavioural fix cites the trace that
motivated it.

---

## 1. Engine facts (all source-verified)

| Element | Truth |
|---|---|
| Loop | 60 Hz physics, agent decisions every 4 frames; 1000 HP |
| Bullets | 17 u/s, 60 dmg, spawn at `aim × 0.7` from centre; **unblockable band ≲ 1.12–1.22** (spawn inside an enemy fence plane) |
| MG | 10-bullet fan, 2.0 s cooldown |
| Shield | 1500 HP plane at `me + aim × 2.0`; blocks own bullets too; **useless vs point-blank fire (< 2.0) spawning inside the plane** |
| Missile | 600 direct / 400 blast, r 1.0, arms after 1.0 u of flight, guided re-steer; **detonates on the wall at the enemy's projection — blast & shield-kill cross the wall** (`Wall.cs`, `Missile.cs`) |
| Dash | 25 u/s × 0.15 s (3.75 u), 0.7 s cd, **immune 9 frames incl. vs bullets/missiles (crossing does not detonate)**; collides with tanks AND walls |
| Zone | safe RECTANGLE centred on the arena; full arena until t = 10 s, linear shrink to 0 at t = 40 s (`GameRules.cs`); 50 HP/s to a ship whose centre is outside; post-40 = 50 HP/s everywhere (pure HP-ledger race) |
| Map | 4+ inner wall lintels (type-0 OBB slabs, e.g. ±(2.5, 2.0), (−1.6, 3.7), (−4.8, 1.3)…) — they trip dash landings and wedge naive pathing |
| Movement | `Velocity = movementInput × SPEED` clamped to magnitude ≤ 1 — sub-unit moves are legal; velocity is zeroed by wall contact (the wedge mechanic) |

## 2. Vulture — architecture

```
PythonAI/agents/vulture/
  vulture_core.c   C hot path: 24-direction candidate scorer (vc_score),
                   auto-recompiled if stale; NDIR=24 candidates per decision
  policy.py        the brain: a strict hierarchy —
                   HP ledger (lead/holding/contain/desperate/close_game/kill)
                   → posture weights (early/mid/end-game, zone phase)
                   → guidance → C score → overlays → HUNT → shields → MG
                   → dash ladder (with _landing_bad + fallback loop)
  agent.py         bridge adapter: GameState → view → action; pure-Python
                   fallback when no C compiler is present
```

**Doctrine stack** (each item user-corrected and engine-verified):

- *Dash*: immune in the zone and vs bullets/missiles; the dash economy treats
  a dash as too valuable to reserve for warheads — fan-tank one missile,
  fan-shoot warheads, dodge the rest; zone dash-spam bleeds ≈ 41/s, not 50/s.
- *Zone HP-lead doctrine*: with an HP lead, staying outside the contested
  space bleeding is safe — a bullet costs more than a second of bleed (`contain`).
- *Mirror doctrine*: switch to `desperate` ("inflict damage or lose") only when
  mathematically lost.
- *HP ledger*: negative long-term trades are forbidden — the ledger decides.
- *Memory*: allowed, **not load-bearing** — off by default (`VULTURE_NO_MEM=1`),
  knob-only, poison-guard n ≥ 3 (tournament conditions may not preserve state).

**Wedge catalogue** (each traced before it was written): landing-zone clause,
desperate re-entry, warhead lane hard-line, wall-pin weaponisation, HUNT gates,
post-fan disengage jitter, missile-fence widen, band-window tariff, dash
calendar inversion gate, mutual-ready knife fire, reload-race gate,
`_landing_bad` fallback, warhead×inner-wall bail, bleed first-mover (W1),
knife warhead (W3), loaded-tube patience cap (W4), corral-escape overlay.

## 3. Results

- **Round-robin v13 (1260 jobs, 0 errors): Vulture 120/120** — a perfect sweep
  of the whole population, both sides, 3 fresh seeds per pair.
- **Cross-generational A/B**: the pre-wedge brain scores 116/120 on identical
  jobs; head-to-head old-vs-new splits 25W–23L — the wedges are specialist
  counterplay, not uniform power, and the apex record is honest.
- **Held-out generalization**: vs 3 fresh unseen-style bots + frozen Kestrel
  v7.7 on 12 fresh seeds, Vulture scores **91/96** (old brain 90/96) — no
  population overfit.
- Population floor lifted over rounds v10→v13: turtle 24→77, edgerunner 20→68,
  kite 36→55 (full table: `research/results/balance_v13.md`).

## 4. The open-loop improvement protocol

Governing rules (user-defined, binding):

1. **Never adversarial tuning** — no behaviour that only makes sense with
   access to opponent code; fix general loss mechanisms only.
2. **Never stop improving** — all bots grow together.
3. **No collapse mode** — fixes must be original and personality-fitted, never
   copy-pasted between bots.
4. **Never stop the loop** — only the user stops it.
5. **Each round**: reflect on field data, invent a new strategy or behaviour.
6. **Keep experimenting** with original global strategies; new bots start weak
   and are raised until challenging.

**Balance doctrine (latest correction)**: balance is reached **from the top —
by improving bots, never by nerfing**. A 50% mean winrate is *not* the metric;
lifting the weakest bots is. Vulture stays the untouched apex benchmark.

### Round history

| Round | Invented behaviour / focus | Measured effect |
|---|---|---|
| 1 | Zone-rect doctrine distribution (zone-edge runner, fort-march + howitzer, crenellated retreat) | turtle 24→79, edgerunner 20→71, kite 36→55; predators paid (striker 99→92, sentinel 66→57) |
| 2 | Floor-lift forensics: turret retrofit, shrinking dance floor, the plow, boredom plink, anti-air first, javelin shoulder-check | see §5; in progress at commit time |

## 5. Forensics catalogue (death classes → personality-true fixes)

Each entry: trace → mechanism → fix (the fix lives in `research/lab/bots.py`,
each expressed in the bot's own idiom).

- **Border-pin / corral** (rush/farmer vs Vulture, seed 285080862): a banked
  HP lead dies pinned at the border strip — flat C border penalty at the strip
  boundary + evasive dashes that re-pin. → *corral-escape overlay + capped dash
  landings* (Vulture) — noted as the residual death class.
- **Lintel wedge** (farmer, seed 690389849): naive pathing wedges the hull
  against a slab end-cap at (−7.30, −1.67); velocity zeroed by wall contact;
  frozen forever, bleeds out. → farmer's **the plow**: stuck-detect (> 0.6 s
  commanded motion, < 0.05 u displacement) → veer along the wall tangent,
  side alternating.
- **Fence starvation** (joker vs turtle/warden): both gun branches gated on
  `en.cd_da > 0.35` — a bait-punisher literally cannot fire at a mark that
  never dashes; 0 damage dealt all match. → joker's **boredom plink**: no bite
  in 8 s → civilian bracket-tempo + siege warhead.
- **Picket before the siege engine** (stonewall vs rush, seed 463270971): the
  t=0 picket burns the shield cooldown and the picket branch early-returns
  *before* the anti-missile check → 400 warhead opener at t=1.7. → stonewall's
  **anti-air first**: AA outranks the wall; pickets only under real pressure.
- **Stationary free kill** (dummy vs missilespam, seed 798721233): raw-bore
  aim, no lead, no fence, shield/missile tubes hardwired shut → 600 warhead
  while standing still. → dummy's **turret retrofit**: lead traverse, mount
  shiver, AA fence, howitzer — still never walks off its pad.
- **Dance that never closes** (dancer vs vice, seed 845507022): pure tangential
  strafe holds d≈13 all match (every fan fenced, 0 dealt) then the floor
  vanishes and the dancer bleeds pinned at x = −13.3. → dancer's **shrinking
  dance floor**: breathing ellipse (closes on the half-phase → point-blank
  bursts fences cannot reach) + steps off the rect edge are danced back in.
- **Charging into the javelin** (rush vs missilespam, seed 1046600570): closes
  INTO a converging guided warhead (600 at t=1.5) while the dash sits ready;
  blind dash-spam is never aligned with impact. → rush's **javelin
  shoulder-check**: the one dash is spent side-stepping terminal-approach
  steel; point-blank warheads holstered (unarmed missile = dud).

## 6. Repository layout (research additions)

```
research/
  README.md                 this synthesis
  lab/                      the research harness (all experiments ran here)
    lab.py                  headless binary-protocol client + view decoding
    botreg.py               agent registry (spec → instance)
    bots.py                 the 20-bot population + baseline archetypes
    vulture_lab.py          Vulture adapter (loads the C-scored policy)
    vulture_lab_old.py      pre-wedge brain adapter (cross-generational A/B)
    bots_holdout.py         held-out unseen-style opponents (overfit probe)
    roundrobin.py           deterministic RR tournament protocol (1260 jobs)
    debug_match.py          single-match step tracer (the forensics tool)
    guard_seeds.py          regression guard-seed set
    probe_missiles.py       missile-safety probe (emis_taken must stay 0)
    probe_quality.py, gap_probe.py, trace_losses.py, bench_*.py …
  snapshot_vulture_agent/   frozen copy of the live agent at this commit
  results/
    rr_v13.rows             raw round-robin v13 results (1260 rows)
    balance_v13.md          non-Vulture balance table + doctrine note
```

The live agent ships at `PythonAI/agents/vulture/` (with `vulture_old/` kept
as the A/B baseline); this research tree is the lab where it was made.

## 7. Reproducing

```bash
# one traced match (short dungeon)
cd research/lab && uv run --with numpy --with pyzmq --with pyarrow \
  python3 -c "import debug_match as dm; dm.run(seed=798721233, a='dummy', b='missilespam')"

# full round-robin (1260 jobs; workers ≤ 2, ONE batch at a time)
uv run --with numpy --with pyzmq --with pyarrow python3 roundrobin.py

# guard seeds + missile safety probe
uv run --with numpy --with pyzmq --with pyarrow python3 guard_seeds.py
uv run --with numpy --with pyzmq --with pyarrow python3 probe_missiles.py
```

Operational discipline that kept the box alive: kill stuck batches, clean
live orphaned Headless servers (`ps -eo pid,stat,comm | awk '$3=="Headless" &&
$2!~/Z/{print $1}' | xargs -r kill -9`), workers ≤ 2, one batch at a time,
repeated same-seed Errors across opponents = worker death → rerun solo.
