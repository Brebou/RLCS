import sys, os
sys.path.insert(0, "/workspace/lab")
from runner import play_match
from botreg import import_bot
from vulture_lab import Vulture as VAdapt

for name in ["joker", "tumbler", "warden", "cross", "mirror"]:
    r = play_match(880001, False, VAdapt(), import_bot((name, {})))
    print(f"{name:8s} {r['outcome']:7s} hp={r['hp_me']:.0f}/{r['hp_en']:.0f} t={r.get('frames',0)}", flush=True)
