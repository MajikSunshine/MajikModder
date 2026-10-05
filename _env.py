# _env.py
# Environment + config for MajikModder V2

import os
import json
from  _global_regs import load_global_regs
from  _local_regs import load_local_regs
from _registry import Registry

# ---------- helpers ----------

def mm_root(root):
    return os.path.join(root, "mm")

def mm_config_path(root):
    return os.path.join(mm_root(root), "config.json")

def mm_global_yaml(root):
    return os.path.join(mm_root(root), "global.yaml")

def mm_mats_root(root):
    return os.path.join(mm_root(root), "mats")


# ---------- config ----------

def load_config(root):
    cfg_path = mm_config_path(root)
    if not os.path.exists(cfg_path):
        os.makedirs(mm_root(root), exist_ok=True)
        return {}
    with open(cfg_path, "r", encoding="utf-8") as f:
        try:
            return json.load(f)
        except Exception:
            return {}

def save_config(root, config):
    os.makedirs(mm_root(root), exist_ok=True)
    with open(mm_config_path(root), "w", encoding="utf-8") as f:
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

def init_mod_env(root, mod_name, engine):
    
    mod_root = os.path.join(root, mod_name)
    print(f"init_mod_env: mod_root - {mod_root}")
    local_mm = os.path.join(mod_root, "_mm")
    local_repo = os.path.join(mod_root, mod_name)

    os.makedirs(local_mm, exist_ok=True)
    os.makedirs(local_repo, exist_ok=True)
    os.makedirs(os.path.join(local_mm, "file_sync"), exist_ok=True)
    os.makedirs(os.path.join(local_mm, "material_sync"), exist_ok=True)
    os.makedirs(os.path.join(local_mm, "node_sync"), exist_ok=True)
    os.makedirs(os.path.join(local_mm, "i3dMaps"), exist_ok=True)

    os.makedirs(mm_root(root), exist_ok=True)
    os.makedirs(mm_mats_root(root), exist_ok=True)

    local_yaml = os.path.join(local_mm, "local.yaml")
    global_yaml = mm_global_yaml(root)

    if not os.path.exists(local_yaml):
        with open(local_yaml, "w", encoding="utf-8") as f:
            f.write("{}\n")
    if not os.path.exists(global_yaml):
        with open(global_yaml, "w", encoding="utf-8") as f:
            f.write("{}\n")

    if engine.registry is None:
        engine.registry = Registry()
    # reload only local registries
    engine.registry.LOCAL_PFK, engine.registry.LOCAL_PMK, engine.registry.LOCAL_PSK = \
        load_local_regs(local_yaml, mod_name)
    return {
        "MOD_NAME": mod_name,
        "MOD_ROOT": mod_root,
        "LOCAL_MM": local_mm,
        "LOCAL_REPO": local_repo,
        "FILE_SYNC": os.path.join(local_mm, "file_sync"),
        "MATERIAL_SYNC": os.path.join(local_mm, "material_sync"),
        "NODE_SYNC": os.path.join(local_mm, "node_sync"),
        "I3D_MAPS": os.path.join(local_mm, "i3dMaps"),
        "LOCAL_YAML": local_yaml,
        "MM_ROOT": mm_root(root),
        "GLOBAL_YAML": global_yaml,
        "MATS": mm_mats_root(root),
        "START_DIR": local_repo,
    }

# ---------- startup ----------

def startup(root, version, ui):
    ui.load()
    ui.engine.env["VERSION"] = version
    config = load_config(root)
    storedRootDir = config.get("gameRootDirectory")
    ui.engine.env["GAME_ROOT"] = storedRootDir
    # DATA
    storedDataDir = config.get("gameDataDirectory")
    if not storedDataDir:
        storedDataDir = ui.setGameDataDirectory.text().strip()
    ui.engine.env["DATA"] = storedDataDir
    # MODS
    storedModsDir = config.get("gameModsDirectory")
    if not storedModsDir:
        storedModsDir = ui.setGameModsDirectory.text().strip()
    ui.engine.env["MODS"] = storedModsDir
    # MOD_NAME
    storedModName = config.get("currentModName")
    if not storedModName:
        storedModName = ui.setCurrentModName.text().strip()
    ui.engine.env["MOD_NAME"] = storedModName
    storedGameExe = config.get("gameProgramExe")
    ui.engine.env["GAME_EXE"] = storedGameExe
    game_root = detect_game_root()
    if game_root is not None:
        game_env = detect_game_env(game_root)
        detectedGameDir = game_env["GAME_ROOT"]
        detectedDataDir = game_env["DATA"]
        detectedModsDir = game_env["MODS"]
        detectedGameExe = game_env["GAME_EXE"]
        ui.engine.env["GAME_ROOT"] = detectedGameDir
        ui.engine.env["DATA"] = detectedDataDir
        ui.engine.env["MODS"] = detectedModsDir
        ui.engine.env["GAME_EXE"] = detectedGameExe
    ui.setGameDataDirectory.setText(ui.engine.env["DATA"])
    ui.setGameModsDirectory.setText(ui.engine.env["MODS"])
    ui.setMainWorkingDirectory.setText(root)
    ui.setCurrentModName.setText(storedModName)
    config["gameRootDirectory"] = ui.engine.env["GAME_ROOT"]
    config["gameDataDirectory"] = ui.engine.env["DATA"]
    config["gameModsDirectory"] = ui.engine.env["MODS"]
    config["gameProgramExe"] = ui.engine.env["GAME_EXE"]
    config["currentModName"] = storedModName
    save_config(root, config)
    if not ui.engine.env["DATA"]:
        return
    if not ui.engine.env["MODS"]:
        return
    if not storedModName:
        return
    x = init_mod_env(root, storedModName, ui.engine)
    # merge envs without overwriting existing keys
    ui.engine.env |= x
    # load registries
    engine = ui.engine
    if engine.registry is None:
        engine.registry = Registry()
    engine.registry.GLOBAL_PFK, engine.registry.GLOBAL_PMK, engine.registry.GLOBAL_PSK = \
        load_global_regs(ui.engine.env["GLOBAL_YAML"])
    engine.registry.LOCAL_PFK, engine.registry.LOCAL_PMK, engine.registry.LOCAL_PSK = \
        load_local_regs(ui.engine.env["LOCAL_YAML"], ui.engine.env["MOD_NAME"])
    print(ui.engine.env["MOD_NAME"])
    ui.MajikTreeWidget.populate_from_psk()
    ui.run_flag = True
    print(f"ui.run_flage = {ui.run_flag}")
