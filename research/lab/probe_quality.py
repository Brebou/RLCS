"""Quality probe: fan hit-rate, missile yield, knife damage, stray bullets.

Run:  VULTURE_NO_MEM=1 /workspace/venv/bin/python probe_quality.py
"""
import sys, os, math
sys.path.insert(0, "/workspace/lab")
from lab import Client, view_from_raw, DECISION_INTERVAL
from runner import swap_view
from vulture_lab import Vulture as VAdapt
from botreg import import_bot

os.environ.setdefault("VULTURE_NO_MEM", "1")

FAN_W = 0.90   # s: bullet flight + scatter window for a 10-bullet fan
MS_W = 3.2     # s: missile flight + arming + detonation window


def run_one(name, seed, right, vbot, ebot):
    c = Client()
    my_team = 1 if right else 0
    view = view_from_raw(c.reset(seed=seed, self_on_right=right), my_team)
    vbot.act(view); ebot.act(swap_view(view))  # warm-up

    st = dict(fan=0, fan_hit=0, fan_total=0, fan_miss=0, fan_dmg=0.0,
              fan_t_d=0.0, fan_t_n=0,
              ms=0, ms_dmg=0.0, ms_direct=0, efan=0, efan_taken=0.0,
              knife=0.0, stray=0.0, ems=0, ems_taken=0.0,
              bleed=0.0, bleed_en=0.0, unattr_en=0.0, t_end=0.0)
    pend_mine, pend_en = [], []

    prev_mcds = (view["self"]["cd_mg"], view["self"]["cd_ms"])
    prev_ecds = (view["enemy"]["cd_mg"], view["enemy"]["cd_ms"])
    mhp, ehp = view["self"]["hp"], view["enemy"]["hp"]
    prev_act = None
    prev_dist = 99.0

    step = 0
    while not (view["done"] or view["outcome"] != "Ongoing") and step < 4200:
        step += 1
        me = view["self"]; en = view["enemy"]
        if me is None or en is None:
            break
        t = view["t"]
        dist = math.hypot(en["x"] - me["x"], en["y"] - me["y"])

        act = vbot.act(view)
        eact = ebot.act(swap_view(view))
        raw = c.step(act, eact, DECISION_INTERVAL)
        view = view_from_raw(raw, my_team)
        if view["self"] is None or view["enemy"] is None:
            break
        t2 = view["t"]

        px, exp = [], []
        for p in pend_mine:
            (px if t2 - p[0] <= MS_W else exp).append(p)
        for p in exp:
            if p[1] == "fan":
                if p[2] >= 60.0: st["fan_hit"] += 1
                else: st["fan_miss"] += 1
        pend_mine = px
        pend_en = [p for p in pend_en if t2 - p[0] <= MS_W]

        # --- our fires ---
        cd_m, cd_s = view["self"]["cd_mg"], view["self"]["cd_ms"]
        if act[4] > 0 and (prev_act is None or prev_act[4] <= 0):
            pend_mine.append([t, "fan", 0.0])
            st["fan"] += 1
            st["fan_t_d"] += dist; st["fan_t_n"] += 1
        if act[5] > 0 and (prev_act is None or prev_act[5] <= 0):
            pend_mine.append([t, "ms", 0.0])
            st["ms"] += 1
        prev_mcds = (cd_m, cd_s)

        # --- enemy fires (cd jump detection) ---
        prev_ecds = (en["cd_mg"], en["cd_ms"])
        if prev_ecds[0] <= 1.5 and view["enemy"]["cd_mg"] > 1.9:
            pend_en.append([t, "fan", 0.0])
            st["efan"] += 1
        if prev_ecds[1] <= 1.0 and view["enemy"]["cd_ms"] > 5.0:
            pend_en.append([t, "ms", 0.0])
            st["ems"] += 1

        # --- damage attribution ---
        new_ehp, new_mhp = view["enemy"]["hp"], view["self"]["hp"]
        d_en, d_me = new_ehp - ehp, new_mhp - mhp
        ehp, mhp = new_ehp, new_mhp
        zx, zy = view["zone"]

        if d_en < 0:
            drop = -d_en
            eno = view["enemy"]
            if (abs(eno["x"]) > zx or abs(eno["y"]) > zy) and t2 > 10.0:
                st["bleed_en"] += drop
            got = None
            for p in reversed(pend_mine):
                w = MS_W if p[1] == "ms" else FAN_W
                if p[0] < t2 <= p[0] + w:
                    got = p; break
            if got is None:
                st["unattr_en"] += drop
            elif got[1] == "fan":
                st["fan_dmg"] += drop
                got[2] += drop
            else:
                st["ms_dmg"] += drop
                if drop >= 300.0: st["ms_direct"] += 1
                got[2] += drop

        if d_me < 0:
            drop = -d_me
            meno = view["self"]
            if (abs(meno["x"]) > zx or abs(meno["y"]) > zy) and t2 > 10.0:
                st["bleed"] += drop
            elif prev_dist < 2.5:
                st["knife"] += drop
            else:
                got = None
                for p in reversed(pend_en):
                    w = MS_W if p[1] == "ms" else FAN_W
                    if p[0] < t2 <= p[0] + w:
                        got = p; break
                if got is None:
                    st["stray"] += drop
                elif got[1] == "fan":
                    st["efan_taken"] += drop
                else:
                    st["ems_taken"] += drop
        prev_dist = dist
        if prev_act is None:
            prev_act = act.copy()
        else:
            prev_act[:] = act

    out = view["outcome"]
    c.close()
    return out, mhp, ehp, st

def report(name, seed, right):
    vbot = VAdapt(); ebot = import_bot((name, {}))
    out, hpm, hpe, st = run_one(name, seed, right, vbot, ebot)
    rate = st["fan_hit"] / max(st["fan"], 1); miss = st["fan_miss"]
    print(f"{name:11s} seed={seed} R={int(right)} {out:9s} hp={hpm:5.0f}/{hpe:5.0f} "
          f"fans={st['fan']:2d} hits={st['fan_hit']:2d} miss={st['fan_miss']:2d} rate={rate:.2f} "
          f"fandmg={st['fan_dmg']:5.0f} dmg/fan={st['fan_dmg']/max(st['fan'],1):4.0f} "
          f"fansD={st['fan_t_d']/max(st['fan_t_n'],1):4.1f} "
          f"miss={st['ms']} msdmg={st['ms_dmg']:4.0f} dir600={st['ms_direct']} "
          f"| EFan={st['efan']:2d} takenFan={st['efan_taken']:5.0f} "
          f"knife={st['knife']:5.0f} stray={st['stray']:5.0f} "
          f"EMis={st['ems']} emTk={st['ems_taken']:4.0f} "
          f"bleed={st['bleed']:5.0f}/{st['bleed_en']:5.0f} unattrEn={st['unattr_en']:5.0f} t={st['t_end']:.1f}",
          flush=True)


if __name__ == "__main__":
    cases = []
    for name, seeds, rights in (("farmer", (9152744, 9152736, 9152740), (False, False, True)),
                                ("rush", (424243, 424244, 424250), (True, False, True)),
                                ("missilespam", (424246, 424251, 424252), (False, True, False)),
                                ("dancer", (424247, 424253, 424254), (False, True, False)),
                                ("ghost", (424249, 424255, 424256), (False, True, False))):
        for s, r in zip(seeds, rights):
            cases.append((name, s, r))
    for name, seed, right in cases:
        report(name, seed, right)
    os.system("pkill -9 -f 'Headless tcp'")
