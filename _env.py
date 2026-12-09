# _env.py
# Environment + config for MajikModder V2

import os
import json
import copy
from  _global_regs import load_global_regs
from  _mod_regs import load_mod_regs
from _registry import Registry

# ---------- helpers ----------

def mm_root(global_path):
    return os.path.join(global_path, "mm")

def mm_config_path(global_path):
    return os.path.join(mm_root(global_path), "config.json")

def mm_global_yaml(global_path):
    return os.path.join(mm_root(global_path), "global.yaml")

def mm_mats_root(global_path):
    return os.path.join(mm_root(global_path), "mats")


# ---------- config ----------

def load_config(global_path):
    cfg_path = mm_config_path(global_path)
    if not os.path.exists(cfg_path):
        os.makedirs(mm_root(global_path), exist_ok=True)
        return {}
    with open(cfg_path, "r", encoding="utf-8") as f:
        try:
            return json.load(f)
        except Exception:
            return {}

def save_config(global_path, config):
    os.makedirs(mm_root(global_path), exist_ok=True)
    with open(mm_config_path(global_path), "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)


# ---------- game detection ----------

import re
import os

def detect_game_root():
    log = os.path.expanduser(
        r"~/Documents/My Games/FarmingSimulator2025/updater/updater.00.log"
    )
    log = os.path.realpath(log)
    if not os.path.exists(log):
        return None

    pattern = re.compile(r"[A-Z]:\\.*?FarmingSimulator2025\.exe")

    last_path = None

    with open(log, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            m = pattern.search(line)
            if m:
                full_path = m.group(0)
                last_path = os.path.dirname(full_path)

    return last_path

def detect_game_env(game_root):
    data = os.path.join(game_root, "data")
    exe  = os.path.join(game_root, "FarmingSimulator2025.exe")

    # Resolve the actual FS25 user folder (junction or real)
    mods = os.path.realpath(
        os.path.expanduser(
            r"~/Documents/My Games/FarmingSimulator2025/mods"
        )
    )
    return {
        "GAME_ROOT": game_root,
        "DATA": data,
        "MODS": mods,
        "GAME_EXE": exe,
    }

# ---------- mod env ----------

def init_mod_env(engine):
    global_path = engine.env["GLOBALS"]
    workspace_root = engine.env["MAIN_ROOT"]
    mod_name = engine.env["MOD_NAME"]
    mod_root = os.path.join(workspace_root, mod_name)
    print(f"init_mod_env: mod_root - {mod_root}")
    mod_mm = os.path.join(mod_root, "_mm")
    mod_repo = os.path.join(mod_root, mod_name)

    os.makedirs(mod_mm, exist_ok=True)
    os.makedirs(mod_repo, exist_ok=True)
    os.makedirs(os.path.join(mod_mm, "file_sync"), exist_ok=True)
    os.makedirs(os.path.join(mod_mm, "material_sync"), exist_ok=True)
    os.makedirs(os.path.join(mod_mm, "node_sync"), exist_ok=True)
    os.makedirs(os.path.join(mod_mm, "i3dMaps"), exist_ok=True)

    os.makedirs(mm_root(global_path), exist_ok=True)
    os.makedirs(mm_mats_root(global_path), exist_ok=True)

    mod_yaml = os.path.join(mod_mm, "mod.yaml")
    global_yaml = mm_global_yaml(global_path)

    if not os.path.exists(mod_yaml):
        with open(mod_yaml, "w", encoding="utf-8") as f:
            f.write("{}\n")
    if not os.path.exists(global_yaml):
        with open(global_yaml, "w", encoding="utf-8") as f:
            f.write("{}\n")

    if engine.registry is None:
        engine.registry = Registry()
    # reload only mod registries
    engine.registry.MOD_PFK, engine.registry.MOD_PMK, engine.registry.MOD_PSK = \
        load_mod_regs(mod_yaml, mod_name)
    return {
        "MOD_NAME": mod_name,
        "MOD_ROOT": engine.resolve_path(mod_root)[0],
        "MOD_MM": engine.resolve_path(mod_mm)[0],
        "MOD_REPO": engine.resolve_path(mod_repo)[0],
        "FILE_SYNC": engine.resolve_path(os.path.join(mod_mm, "file_sync"))[0],
        "MATERIAL_SYNC": engine.resolve_path(os.path.join(mod_mm, "material_sync"))[0],
        "NODE_SYNC": engine.resolve_path(os.path.join(mod_mm, "node_sync"))[0],
        "I3D_MAPS": engine.resolve_path(os.path.join(mod_mm, "i3dMaps"))[0],
        "MOD_YAML": engine.resolve_path(mod_yaml)[0],
        "MM_ROOT": engine.resolve_path(mm_root(global_path))[0],
        "GLOBAL_YAML": engine.resolve_path(global_yaml)[0],
        "MATS": engine.resolve_path(mm_mats_root(global_path))[0],
        "START_DIR": engine.resolve_path(mod_repo)[0],
    }

# ---------- startup ----------

def startup(ui):
    ui.load()
    global_path = ui.engine.env["GLOBALS"]
    config = load_config(global_path)
    print("startup")
    # 1. Check UI text box first (allows manual override), fallback to config
    # DATA
    ui_data_dir = ui.setGameDataDirectory.text().strip()
    storedDataDir = ui_data_dir if ui_data_dir else config.get("gameDataDirectory", "")
    ui.engine.env["DATA"] = ui.engine.resolve_path(storedDataDir)[0]
    print(ui.engine.env["DATA"] )
    # MODS
    ui_mods_dir = ui.setGameModsDirectory.text().strip()
    storedModsDir = ui_mods_dir if ui_mods_dir else config.get("gameModsDirectory", "")
    ui.engine.env["MODS"] = ui.engine.resolve_path(storedModsDir)[0]
    print(ui.engine.env["MODS"])
    # MAIN_ROOT
    storedMainWorkingDir = config.get("currentMainDirectory")
    if not storedMainWorkingDir:
        storedMainWorkingDir = ui.setMainWorkingDirectory.text().strip()
    ui.engine.env["MAIN_ROOT"] = ui.engine.resolve_path(storedMainWorkingDir)[0]
    print(ui.engine.env["MAIN_ROOT"])
    # MOD_NAME
    storedModName = config.get("currentModName")
    if not storedModName:
        storedModName = ui.setCurrentModName.text().strip()
    ui.engine.env["MOD_NAME"] = storedModName

    storedGameExe = config.get("gameProgramExe")
    ui.engine.env["GAME_EXE"] = ui.engine.resolve_path(storedGameExe)[0]
    print(ui.engine.env["GAME_EXE"])
    # 2. Auto-detection takes highest priority if successful
    game_root = detect_game_root()
    if game_root is not None:
        game_env = detect_game_env(game_root)
        ui.engine.env["GAME_ROOT"] = ui.engine.resolve_path(game_env["GAME_ROOT"])[0]
        ui.engine.env["DATA"] = ui.engine.resolve_path(game_env["DATA"])[0]
        ui.engine.env["MODS"] = ui.engine.resolve_path(game_env["MODS"])[0]
        ui.engine.env["GAME_EXE"] = ui.engine.resolve_path(game_env["GAME_EXE"])[0]

    # Sync back to UI text boxes
    ui.setGameDataDirectory.setText(ui.engine.env["DATA"])
    ui.setGameModsDirectory.setText(ui.engine.env["MODS"])
    ui.setMainWorkingDirectory.setText(ui.engine.env["MAIN_ROOT"])
    ui.setCurrentModName.setText(storedModName)

    # Save resolved state back to config
    config["gameRootDirectory"] = ui.engine.env.get("GAME_ROOT", "")
    config["gameDataDirectory"] = ui.engine.env["DATA"]
    config["gameModsDirectory"] = ui.engine.env["MODS"]
    config["gameProgramExe"] = ui.engine.env.get("GAME_EXE", "")
    config["currentModName"] = storedModName
    save_config(global_path, config)

    if not ui.engine.env["DATA"] or not ui.engine.env["MODS"] or not storedModName:
        return
    x = init_mod_env(ui.engine)
    print(x)
    # merge envs without overwriting existing keys
    ui.engine.env |= x
    # load registries
    engine = ui.engine
    if engine.registry is None:
        engine.registry = Registry()
    engine.registry.GLOBAL_PFK, engine.registry.GLOBAL_PMK, engine.registry.GLOBAL_PSK = \
        load_global_regs(ui.engine.env["GLOBAL_YAML"])
    engine.registry.MOD_PFK, engine.registry.MOD_PMK, engine.registry.MOD_PSK = \
        load_mod_regs(ui.engine.env["MOD_YAML"], ui.engine.env["MOD_NAME"])
    print(ui.engine.env["MOD_NAME"])
    # engine.registry.LOCAL_PFK = copy.deepcopy(engine.registry.MOD_PFK)
    # engine.registry.LOCAL_PMK = copy.deepcopy(engine.registry.MOD_PMK)
    # engine.registry.LOCAL_PSK = copy.deepcopy(engine.registry.MOD_PSK)
    engine.registry.LOCAL_PFK = {}
    engine.registry.LOCAL_PMK = {}
    engine.registry.LOCAL_PSK = {}
    # ui.MajikTreeWidget.populate_from_psk()
    ui.run_flag = True
    print(f"ui.run_flage = {ui.run_flag}")
