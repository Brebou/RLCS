"""Vulture lab adapter: bridges /workspace/lab views to the Vulture policy."""
import sys
import os
import math
import numpy as np

sys.path.insert(0, "/workspace/automathon/PythonAI/agents/vulture_old")
import importlib.util as _ilu  # noqa: E402
_spec = _ilu.spec_from_file_location(
    "policy_vulture_old", "/workspace/automathon/PythonAI/agents/vulture_old/policy.py")
policy = _ilu.module_from_spec(_spec)
sys.modules["policy_vulture_old"] = policy
_spec.loader.exec_module(policy)

if "VULTURE_MEM" not in os.environ:
    os.environ["VULTURE_MEM"] = "/tmp/vulture_mem_%d.json" % os.getpid()


def _stop():
    return np.zeros(8)


class Vulture:
    """Same act(v) contract as the other lab bots."""

    def __init__(self, mem_path=None):
        self.brain = policy.Vulture(mem_path=mem_path)
        self._done_reported = False

    def act(self, v):
        me, en = v["self"], v["enemy"]
        if me is None or en is None or v["done"]:
            if not self._done_reported and me is not None:
                self._done_reported = True
            return _stop()
        ebullets = [b[:4].tolist() for b, o in
                    zip(v["bullets"], v["bullet_owner"]) if o == 1]
        mbullets = [b[:4].tolist() for b, o in
                    zip(v["bullets"], v["bullet_owner"]) if o == 0]
        emissiles, mmissiles = [], []
        # UNARMED warheads stay in: the engine exposes a missile ~1 decision
        # before it arms - that frame is the ONLY warning a close launch
        # gives (traced rush 101000404: EM visible at d=1.09 armed=0, impact
        # 400 one decision later; the old armed-filter made us decision-blind
        # and every close warhead landed with the fence unraised)
        for m, o in zip(v["missiles"], v["missile_owner"]):
            (emissiles if o == 1 else mmissiles).append(m[:4].tolist())

        obb = []
        for w in v["walls"]:
            r = w[4]
            obb.append([w[0], w[1], w[2], w[3], math.cos(r), math.sin(r), 0.0])
        for s, o in zip(v["shields"], v["shield_owner"]):
            r = s[4]
            obb.append([s[0], s[1], s[2], s[3], math.cos(r), math.sin(r),
                        1.0 if o == 1 else 2.0])

        view = dict(
            frame=v["frame"], t=v["t"],
            me=me, en=en,
            ebullets=ebullets, mbullets=mbullets,
            emissiles=emissiles, mmissiles=mmissiles,
            obb=obb,
            zhx=v["zone"][0], zhy=v["zone"][1],
            outcome=v["outcome"],
        )
        a = self.brain.decide(view)
        out = np.zeros(8)
        out[0], out[1], out[2], out[3] = a[0], a[1], a[2], a[3]
        out[4], out[5], out[6], out[7] = a[4], a[5], a[6], a[7]
        return out
