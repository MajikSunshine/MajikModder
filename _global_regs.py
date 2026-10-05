# _global_regs.py
# Global registry loader for MajikModder V2

import os
from _yaml import load_yaml, save_yaml

def load_global_regs(global_yaml_path):
    # Auto-create file if missing
    if not os.path.isfile(global_yaml_path):
        save_yaml(global_yaml_path, {
            "PFKreg": {},
            "PMKreg": {},
            "PSKreg": {}
        })

    data = load_yaml(global_yaml_path)

    # Auto-heal missing keys
    if "PFKreg" not in data:
        data["PFKreg"] = {}
    if "PMKreg" not in data:
        data["PMKreg"] = {}
    if "PSKreg" not in data:
        data["PSKreg"] = {}

    return data["PFKreg"], data["PMKreg"], data["PSKreg"]
