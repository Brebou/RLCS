import sys
sys.path.insert(0, "/workspace/lab")
from runner import play_match
from botreg import import_bot
from vulture_lab import Vulture as VAdapt

cases = [("farmer", 226022224, [True]), ("rush", 297998264, [False]),
         ("farmer", 534929015, [True, False]), ("rush", 524014585, [True, False])]
for name, seed, sides in cases:
    for side in sides:
        vb2 = VAdapt(); eb = import_bot((name, {}))
        r = play_match(seed, side, vb2, eb)
        print(f"{name:8s} {seed} R={int(side)} {r['outcome']:7s} hp={r['hp_me']:.0f}/{r['hp_en']:.0f}", flush=True)
