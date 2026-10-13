# _mod_regs.py
# mod registry loader for MajikModder V2

import os
from _yaml import load_yaml, save_yaml

def load_mod_regs(mod_yaml_path, mod_name):
    # Auto-create file if missing
    if not os.path.isfile(mod_yaml_path):
        save_yaml(mod_yaml_path, {
            f"{mod_name}_PFKreg": {},
            f"{mod_name}_PMKreg": {},
            f"{mod_name}_PSKreg": {}
        })

    data = load_yaml(mod_yaml_path)

    # Auto-heal missing keys
    pfk_key = f"{mod_name}_PFKreg"
    pmk_key = f"{mod_name}_PMKreg"
    psk_key = f"{mod_name}_PSKreg"

    if pfk_key not in data:
        data[pfk_key] = {}
    if pmk_key not in data:
        data[pmk_key] = {}
    if psk_key not in data:
        data[psk_key] = {}

    return data[pfk_key], data[pmk_key], data[psk_key]
