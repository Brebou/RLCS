"""Bot registry loader."""
import importlib


def import_bot(spec):
    name, params = spec
    mod = importlib.import_module("bots")
    if hasattr(mod, name):
        cls = getattr(mod, name)
        return cls(**params)
    base = mod.ALL_BASELINES.get(name)
    if base is not None:
        return base()
    raise ValueError(f"Unknown bot {name}")
