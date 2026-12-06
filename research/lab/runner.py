"""Parallel match runner: bot factories -> win rates."""
import os
import sys
import time
import json
import numpy as np
import multiprocessing as mp

sys.path.insert(0, "/workspace/lab")
from lab import Client, view_from_raw, DECISION_INTERVAL

_STOP = None


def swap_view(v):
    """View from the other ship's perspective."""
    w = dict(v)
    w["self"], w["enemy"] = v["enemy"], v["self"]
    w["dealt"], w["taken"] = v["taken"], v["dealt"]
    bl = v["bullets"]
    w["bullet_owner"] = 1 - v["bullet_owner"] if len(v["bullet_owner"]) else v["bullet_owner"]
    w["missile_owner"] = 1 - v["missile_owner"] if len(v["missile_owner"]) else v["missile_owner"]
    w["shield_owner"] = 1 - v["shield_owner"] if len(v["shield_owner"]) else v["shield_owner"]
    return w


class _ClientBox:
    def __init__(self):
        self.client = None

    def get(self):
        if self.client is None:
            self.client = Client()
        return self.client

    def restart(self):
        try:
            if self.client is not None:
                self.client.close()
        except Exception:
            pass
        self.client = None

    def all(self):
        if self.client is not None:
            self.client.close()
        self.client = None


_BOX = None


def play_match(seed, side_right, botA, botB, max_steps=1150):
    """botA = 'me'. Returns dict with outcome from A's perspective."""
    global _BOX
    if _BOX is None:
        _BOX = _ClientBox()
    # per-match bot reset: the worker pool caches instances, so persistent
    # state (fire histograms, spray rng, posture counters) leaked across
    # games and a seed's verdict depended on worker scheduling (measured:
    # 2 W/L flips in 8 replayed seeds).  Bots exposing reset_match rewind
    # to fresh-instance state; same seed = same match again.
    for _b in (botA, botB):
        _r = getattr(_b, "reset_match", None)
        if callable(_r):
            _r()
    for attempt in range(3):
        try:
            c = _BOX.get()
            c.drain()  # discard stale queued replies before reset
            raw = c.reset(seed=seed, self_on_right=side_right)
            my_team = 1 if side_right else 0
            dealt_tot = 0.0
            taken_tot = 0.0
            frames = 0
            view = view_from_raw(raw, my_team)
            # DIRTY-RESET GUARD: a worker whose server was poisoned by an
            # earlier alarm/timeout can get a reset that answers with stale
            # match state - the bogus match then runs to a phantom verdict
            # (RR rows recorded 0/1000 losses that solo replays win
            # deterministically).  A clean reset starts at frame 0 with
            # full hulls; anything else is retried on a fresh server.
            if view["frame"] != 0 or (view["self"] and
                                      abs(view["self"]["hp"] - 1000.0) > 1.0):
                raise RuntimeError("dirty reset (stale server state)")
            last_frame = 0
            res = None
            while frames < max_steps * DECISION_INTERVAL:
                a_me = botA.act(view)
                a_en = botB.act(swap_view(view))
                raw = c.step(a_me, a_en, DECISION_INTERVAL)
                view = view_from_raw(raw, my_team)
                # STREAM-CONTINUITY GUARD: each step must advance exactly
                # DECISION_INTERVAL frames.  A lazy-pirate reconnect after a
                # timeout leaves a stale reply queued; consuming it here
                # (instead of at reset, where the dirty guard can miss it)
                # replays the tail of an OLD match as this match's verdict.
                # Exception: the server may return a SHORT final step when
                # the match resolves mid-step (e.g. 2244->2245) - allowed
                # only when the match has actually ended.
                if view["frame"] != last_frame + DECISION_INTERVAL:
                    short = 0 < view["frame"] - last_frame < DECISION_INTERVAL
                    ended = (view["outcome"] != "Ongoing"
                             or view["self"] is None or view["enemy"] is None
                             or view["self"]["hp"] <= 0.0
                             or view["enemy"]["hp"] <= 0.0)
                    if not (short and ended):
                        raise RuntimeError(
                            f"stream discontinuity {last_frame}->{view['frame']}")
                last_frame = view["frame"]
                frames = view["frame"]
                dealt_tot += view["dealt"]
                taken_tot += view["taken"]
                if view["done"] or view["outcome"] != "Ongoing":
                    break
            hp_me = view["self"]["hp"] if view["self"] else 0.0
            hp_en = view["enemy"]["hp"] if view["enemy"] else 0.0
            return dict(seed=seed, right=side_right, outcome=view["outcome"], hp_me=hp_me, hp_en=hp_en,
                        frames=frames, dealt=dealt_tot, taken=taken_tot)
        except (TimeoutError, RuntimeError, OSError, Exception) as e:
            _BOX.restart()
            time.sleep(0.5 + attempt)
            if attempt == 2:
                return dict(seed=seed, right=side_right, outcome="Error", hp_me=0, hp_en=0, frames=0,
                            dealt=0, taken=0, err=str(e)[:120])
    return None


def _init(botspec_a, botspec_b):
    from botreg import import_bot
    global _BOT_A, _BOT_B
    _BOT_A = import_bot(botspec_a)
    _BOT_B = import_bot(botspec_b)
    global _BOX
    _BOX = None


def _job(job):
    seed, right = job
    r = play_match(seed, right, _BOT_A, _BOT_B)
    return r


def run_series(botspec_a, botspec_b, n=40, workers=4, seed0=12345, split_sides=True, density=None):
    jobs = []
    rng = np.random.RandomState(seed0)
    for i in range(n):
        seed = int(rng.randint(1, 2 ** 30))
        right = bool(rng.randint(2)) if split_sides else False
        jobs.append((seed, right))
    ctx = mp.get_context("fork")
    with ctx.Pool(workers, initializer=_init, initargs=(botspec_a, botspec_b)) as pool:
        results = pool.map(_job, jobs, chunksize=1)
    return results


def summarize(results, name_a, name_b):
    wins = sum(1 for r in results if r["outcome"] == "Win")
    losses = sum(1 for r in results if r["outcome"] == "Loss")
    draws = sum(1 for r in results if r["outcome"] == "Draw")
    errs = sum(1 for r in results if r["outcome"] == "Error")
    valid = len(results) - errs
    margin = np.mean([r["hp_me"] - r["hp_en"] for r in results if r["outcome"] != "Error"])
    fa = np.mean([r["frames"] for r in results if r["outcome"] != "Error"]) / 60.0
    return dict(name_a=name_a, name_b=name_b, n=valid, wins=wins, losses=losses, draws=draws, errs=errs,
                win_rate=wins / max(valid, 1), hp_margin=float(margin), avg_len_s=float(fa))


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", default="Kestrel")
    ap.add_argument("--b", default="rush")
    ap.add_argument("--n", type=int, default=24)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--params", default="")
    args = ap.parse_args()
    spec_a = (args.a, json.loads(args.params)) if args.params else (args.a, {})
    t0 = time.time()
    res = run_series(spec_a, (args.b, {}), n=args.n, workers=args.workers)
    dt = time.time() - t0
    s = summarize(res, args.a, args.b)
    print(json.dumps(s, indent=None))
    print(f"{dt:.1f}s  ({len(res)/dt:.2f} matches/s)")
    for r in res[:5]:
        print(r["seed"], "R" if r["right"] else "L", r["outcome"], round(r["hp_me"], 1), round(r["hp_en"], 1), round(r["frames"] / 60.0, 1))
