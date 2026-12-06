import sys
sys.path.insert(0, "/workspace/lab")
from runner import play_match
from botreg import import_bot
from vulture_lab import Vulture as VAdapt

for name in ["sentinel", "striker", "stonewall", "harasser", "edgerunner", "feinter"]:
    r = play_match(770001, False, VAdapt(), import_bot((name, {})))
    print(f"{name:11s} {r['outcome']:7s} hp={r['hp_me']:.0f}/{r['hp_en']:.0f}", flush=True)
