"""Play one match with detailed step logging for diagnosis."""
import sys
import numpy as np

sys.path.insert(0, "/workspace/lab")
from lab import Client, view_from_raw, DECISION_INTERVAL
from runner import swap_view
from botreg import import_bot


def run(seed=12345, side_right=False, a="Kestrel", b="rush", aparams=None, log=True):
    abot = import_bot((a, aparams or {}))
    bbot = import_bot((b, {}))
    c = Client()
    raw = c.reset(seed=seed, self_on_right=side_right)
    my_team = 1 if side_right else 0
    view = view_from_raw(raw, my_team)
    hist = []
    last_hp = 1000.0
    last_ehp = 1000.0
    while not (view["done"] or view["outcome"] != "Ongoing"):
        a_me = abot.act(view)
        a_en = bbot.act(swap_view(view))
        raw = c.step(a_me, a_en, DECISION_INTERVAL)
        view = view_from_raw(raw, my_team)
        dmg = last_hp - (view["self"]["hp"] if view["self"] else 0)
        edmg = last_ehp - (view["enemy"]["hp"] if view["enemy"] else 0)
        last_hp = view["self"]["hp"] if view["self"] else 0.0
        last_ehp = view["enemy"]["hp"] if view["enemy"] else 0.0
        hist.append((view["t"], a_me, a_en, dmg, edmg, view["self"], view["enemy"],
                     len([1 for o in view["bullet_owner"] if o == 1]), 
                     len([1 for o in view["missile_owner"] if o == 1])))
        if dmg or edmg or log:
            me, en = view["self"], view["enemy"]
            print(f"t={view['t']:5.2f} tk={dmg:6.1f} dt={edmg:6.1f} hp={last_hp:6.1f}/{last_ehp:6.1f} "
                  f"bul={hist[-1][7]} mis={hist[-1][8]} "
                  f"me=({me['x'] if me else 0:5.1f},{me['y'] if me else 0:5.1f}) en=({en['x'] if en else 0:5.1f},{en['y'] if en else 0:5.1f}) "
                  f"A=({a_me[0]:+.1f},{a_me[1]:+.1f})|({a_me[2]:+.1f},{a_me[3]:+.1f})|mg{int(a_me[4])}ms{int(a_me[5])}sh{int(a_me[6])}da{int(a_me[7])} "
                  f"cds={me['cd_mg']:.2f},{me['cd_ms']:.2f},{me['cd_sh']:.2f},{me['cd_da']:.2f}" if me else "dead")
    print("OUTCOME:", view["outcome"], "hp", last_hp, last_ehp, "frames", view["frame"])
    c.close()
    return hist


if __name__ == "__main__":
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 12345
    right = bool(int(sys.argv[2])) if len(sys.argv) > 2 else False
    run(seed=seed, side_right=right)
