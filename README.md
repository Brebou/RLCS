# RLCS — Recursive self-improving bot population on Automathon 1.0.0

This repository holds the full research output of a 15+ hour hackathon run on
[Automathon 1.0.0](https://github.com/antorchn/automathon): a fixed-point,
60 Hz deterministic 1-v-1 tank duel (bullets, guided warheads, shields, dashes,
a shrinking zone, inner-wall corridors).

## What is here

- **`PythonAI/agents/vulture/`** — **Vulture**, our competition agent:
  hierarchical C-scored heuristics (24-direction geometric core at 0.98 µs/frame),
  trace-hardened overlay stack, missile/dash ladders, optional C forward-model
  planner (`vulture_fm.c`, knob-gated).
- **`research/lab/`** — the whole research lab: bot population (`bots.py`),
  round-robin harness, match tracer, registries, experiments.
- **`research/results/`** — round-by-round research notes with measurements
  (rounds 1–6, FM planner, fence-cracker, dash pricing, Middle flagship).
- **`research/snapshot_vulture_agent/`** — frozen tournament snapshot of Vulture.
- **`game/`**, `PythonAI/` — the original Automathon engine and Python AI scaffold
  (engine docs: `DEMARRAGE.md`, `README.old.md`).

## Headline results (full round-robin, 22 bots x 3 seeds x both sides)

| Bot | Record | Note |
|---|---|---|
| **Middle** | **124/126** | synthesis flagship: Vulture's full stack + C forward-model planner always on |
| Vulture | 122/126 | perfect vs the rest of the pool; loses only the planner race to Middle |
| striker / feinter | 93 / 84 | best of the raised population |
| ... | ... | 20 distinct personalities, floor lifted every round |
| dummy | 13/126 | untouched control |

## Method (the open loop)

Never stop improving the **whole population**, never nerf the top, no adversarial
tuning, no collapse (personality-fitted fixes only), every round: forensics on
field data -> a new globally-correct principle -> measure with an honest
distribution. See `research/results/` for every decision and its numbers.

---
