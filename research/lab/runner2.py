"""Fast parallel match runner: ONE pool for a whole batch.

Why: run_series forks a fresh pool per series — every worker re-imports
PythonAI and re-spawns its Headless per group (~7 s x ~40 series per full
sweep, plus the teardown that leaks orphaned Headless processes).  Profiled
(box, 5 cores): a 4-frame sim step costs ~0.64 ms ZMQ RTT + ~0.31 ms bots,
so the sim itself was never the bottleneck — batch scaffolding was.

Usage:
    from runner2 import run_matrix
    jobs = [(specA, specB, seed, right), ...]   # spec = ("name", params)
    results = run_matrix(jobs, workers=4)       # aligned with jobs
"""
import os
import sys
import time
import signal
import numpy as np
import multiprocessing as mp

sys.path.insert(0, "/workspace/lab")
from runner import play_match  # reuses the cached-Client match loop

_BOTS = {}


def _alarm(sig, frame):
    raise TimeoutError("job wall timeout (bot loop?)")


def _bot(spec):
    key = (spec[0], repr(sorted((spec[1] or {}).items())))
    if key not in _BOTS:
        from botreg import import_bot
        _BOTS[key] = import_bot(spec)
    return _BOTS[key]


def _job(job):
    specA, specB, seed, right = job
    signal.signal(signal.SIGALRM, _alarm)
    signal.alarm(60)  # hard cap: a hung bot must not freeze the pool
    try:
        r = play_match(seed, right, _bot(specA), _bot(specB))
    except Exception as e:  # worker-level safety net (play_match has its own)
        r = dict(seed=seed, right=right, outcome="Error", hp_me=0, hp_en=0,
                 frames=0, dealt=0, taken=0, err=str(e)[:120])
    finally:
        signal.alarm(0)
    r["specA"], r["specB"] = specA[0], specB[0]
    return r


def _init():
    global _BOTS
    _BOTS = {}


def run_matrix(jobs, workers=4, progress=False):
    """jobs: list of (specA, specB, seed, right). Returns results aligned.

    CRITICAL: alignment must follow JOB order.  The old progress path used
    imap_unordered + enumerate, which assigns the i-th COMPLETED result to
    slot i - every progress=True batch silently shuffled match results
    across job metadata (the "phantom row" plague).  imap() preserves
    submission order while still streaming for progress.
    """
    ctx = mp.get_context("fork")
    with ctx.Pool(workers, initializer=_init) as pool:
        if not progress:
            return list(pool.map(_job, jobs, chunksize=1))
        out = []
        done = 0
        t0 = time.time()
        for r in pool.imap(_job, jobs, chunksize=1):
            out.append(r)
            done += 1
            if done % 40 == 0:
                print(f"  [{done}/{len(jobs)} {time.time()-t0:.0f}s]",
                      file=sys.stderr, flush=True)
        return out


def series_jobs(spec_a, spec_b, n, seed0, split_sides=True):
    """Same seeded job generation as runner.run_series."""
    jobs = []
    rng = np.random.RandomState(seed0)
    for i in range(n):
        seed = int(rng.randint(1, 2 ** 30))
        right = bool(rng.randint(2)) if split_sides else False
        jobs.append((spec_a, spec_b, seed, right))
    return jobs


def run_series(spec_a, spec_b, n=40, workers=4, seed0=12345, split_sides=True,
               _matrix=None):
    """Drop-in for runner.run_series when a matrix pool already exists."""
    jobs = series_jobs(spec_a, spec_b, n, seed0, split_sides)
    results = _matrix(jobs, workers) if _matrix else run_matrix(jobs, workers)
    return results


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", default="Vulture")
    ap.add_argument("--b", default="rush")
    ap.add_argument("--n", type=int, default=6)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--seed0", type=int, default=888001)
    args = ap.parse_args()
    t0 = time.time()
    res = run_series((args.a, {}), (args.b, {}), n=args.n,
                     workers=args.workers, seed0=args.seed0)
    from runner import summarize
    print(summarize(res, args.a, args.b))
    print(f"wall {time.time()-t0:.1f}s")
