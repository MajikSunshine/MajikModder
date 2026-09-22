# _local_regs.py
# Loads local registries for MajikModder V2

import os
from _env import LOCAL_YAML, MOD_NAME
from _yaml import load_yaml, save_yaml

path = f"{LOCAL_YAML}/mm_local.yaml"

# Auto-create file if missing
if not os.path.isfile(path):
    save_yaml(path, {
        f"{MOD_NAME}_PFKreg": {},
        f"{MOD_NAME}_PMKreg": {},
        f"{MOD_NAME}_PSKreg": {}
    })

_local = load_yaml(path)

# Auto-heal missing keys
if f"{MOD_NAME}_PFKreg" not in _local:
    _local[f"{MOD_NAME}_PFKreg"] = {}
if f"{MOD_NAME}_PMKreg" not in _local:
    _local[f"{MOD_NAME}_PMKreg"] = {}
if f"{MOD_NAME}_PSKreg" not in _local:
    _local[f"{MOD_NAME}_PSKreg"] = {}

LOCAL_PFK = _local[f"{MOD_NAME}_PFKreg"]
LOCAL_PMK = _local[f"{MOD_NAME}_PMKreg"]
LOCAL_PSK = _local[f"{MOD_NAME}_PSKreg"]

