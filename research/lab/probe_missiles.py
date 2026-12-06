"""Missile-defense probe: damage taken from enemy missiles across matchups."""
import sys, os, math
sys.path.insert(0, "/workspace/lab")
from lab import Client, view_from_raw, DECISION_INTERVAL
from runner import swap_view
from vulture_lab import Vulture as VAdapt
from botreg import import_bot

os.environ.setdefault("VULTURE_NO_MEM", "1")

def run_one(name, seed, right):
    c = Client()
    my_team = 1 if right else 0
    view = view_from_raw(c.reset(seed=seed, self_on_right=right), my_team)
    vb, eb = VAdapt(), import_bot((name, {}))
    vb.act(view); eb.act(swap_view(view))
    st = dict(ems=0, ems_taken=0.0, efan=0, efan_taken=0.0, knife=0.0,
              stray=0.0, unattr=0.0, bleed=0.0, taken=0.0, okaz=0.0, t_end=0.0)
    pend_en = []
    prev_e = (view["self"], view["enemy"])
    mhp, ehp = view["self"]["hp"], view["enemy"]["hp"]
    prev_dist, prev_ecd_ms = 99.0, view["enemy"]["cd_ms"]
    fleeting = []
    step = 0
    while not (view["done"] or view["outcome"] != "Ongoing") and step < 4200:
        step += 1
        me, en = view["self"], view["enemy"]
        if me is None or en is None:
            break
        act = vb.act(view)
        eact = eb.act(swap_view(view))
        t = view["t"]
        raw = c.step(act, eact, DECISION_INTERVAL)
        view = view_from_raw(raw, my_team)
        if view["self"] is None or view["enemy"] is None:
            break
        t2 = view["t"]
        me2, en2 = view["self"], view["enemy"]
        if prev_ecd_ms <= 1.0 and en2["cd_ms"] > 5.0:
            fleeting.append((t2 - DECISION_INTERVAL / 60.0, 0.0))
        fleeting = [p for p in fleeting if t2 - p[0] <= 3.5]
        # wars: enemy missile fires >> ems; drops attribution
        new_mhp, new_ehp = me2["hp"], en2["hp"]
        d_me, d_en = new_mhp - mhp, new_ehp - ehp
        mhp, ehp = new_mhp, new_ehp
        if d_me < 0:
            drop = -d_me
            st["taken"] += drop
            zx, zy = view["zone"]
            if (abs(me2["x"]) > zx or abs(me2["y"]) > zy) and t2 > 10.0:
                st["bleed"] += drop
            elif prev_dist < 2.5:
                st["knife"] += drop
            else:
                got = None
                for p in reversed(fleeting):
                    if p[0] < t2 <= p[0] + 3.5:
                        got = p; break
                if got is None:
                    # could be enemy fan: check enemy MG cd jump
                    st["unattr"] += drop
                else:
                    st["ems_taken"] += drop
        st["t_end"] = t2
        prev_dist = math.hypot(en2["x"] - me2["x"], en2["y"] - me2["y"])
        prev_ecd_ms = en2["cd_ms"]
    out = view["outcome"]
    c.close()
    return out, mhp, ehp, st

if __name__ == "__main__":
    for name, seed, right in [("striker", 770001, False), ("striker", 900813479, True),
                              ("harasser", 73971900, True), ("harasser", 786113964, False),
                              ("cross", 888001, False), ("joker", 888001, False),
                              ("tumbler", 6102462, False)]:
        out, mhp, ehp, st = run_one(name, seed, right)
        print(f"{name:9s} {seed} {out:5s} hp={mhp:5.0f}/{ehp:5.0f} "
              f"emis_taken={st['ems_taken']:5.0f} knife={st['knife']:5.0f} "
              f"stray/unattr={st['unattr']:6.0f} bleed={st['bleed']:6.0f} TATKEN={st['taken']:6.0f}",
              flush=True)
    os.system("pkill -9 -f 'Headles[s] tcp'")
