# _global_regs.py
# Loads global registries for MajikModder V2

import os
from _env import GLOBAL_YAML
from _yaml import load_yaml, save_yaml

path = f"{GLOBAL_YAML}/mm_global.yaml"

# Auto-create file if missing
if not os.path.isfile(path):
    save_yaml(path, {
        "PFKreg": {},
        "PMKreg": {},
        "PSKreg": {}
    })

_global = load_yaml(path)

# Auto-heal missing keys
if "PFKreg" not in _global:
    _global["PFKreg"] = {}
if "PMKreg" not in _global:
    _global["PMKreg"] = {}
if "PSKreg" not in _global:
    _global["PSKreg"] = {}

GLOBAL_PFK = _global["PFKreg"]
GLOBAL_PMK = _global["PMKreg"]
GLOBAL_PSK = _global["PSKreg"]

