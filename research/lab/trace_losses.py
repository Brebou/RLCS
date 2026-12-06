import sys
sys.path.insert(0, "/workspace/lab")
from debug_match import run

print("== harasser 786113964 R=0 ==", flush=True)
run(786113964, False, a="Vulture", b="harasser", log=False)
print("== harasser 73971900 R=1 ==", flush=True)
run(73971900, True, a="Vulture", b="harasser", log=False)
print("== striker 900813479 R=1 ==", flush=True)
run(900813479, True, a="Vulture", b="striker", log=False)
