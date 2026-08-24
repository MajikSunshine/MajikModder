#!/usr/bin/env python
"""
FS25 Unified Tool

- Majik_mapper (full, xml-only, remap, raw)
- PFK builder
- PMK builder
- PNK builder (v2)
- material_sync
"""

import os
import sys
import glob
import json
import hashlib
import argparse
import xml.etree.ElementTree as ET
import yaml
import re
from collections import defaultdict
import secrets

# =============================================================================
# CONFIG / PATHS
# =============================================================================

def detect_script_dirs():
    script_dir = __file__.replace("\\", "/")
    script_dir = script_dir.rsplit("/", 1)[0]

    mod_dir = script_dir.rsplit("/", 1)[0]
    mods_root = mod_dir.rsplit("/", 1)[0]

    mod_name = mod_dir.rsplit("/", 1)[1]

    main_i3d_dir      = f"{mod_dir}/{mod_name}"
    file_sync_dir     = f"{mod_dir}/file_sync"
    material_sync_dir = f"{mod_dir}/material_sync"
    node_sync_dir     = f"{mod_dir}/node_sync"
    i3d_maps_dir      = f"{mod_dir}/i3dMaps"
    local_yaml_dir    = f"{mod_dir}/_assets/YAML"
    global_yaml_dir   = f"{mods_root}/_assets/YAML"
    global_mats_dir   = f"{mods_root}/_assets/mats"

    return {
        "script_dir": script_dir,
        "mod_dir": mod_dir,
        "mods_root": mods_root,
        "mod_name": mod_name,
        "main_i3d_dir": main_i3d_dir,
        "file_sync_dir": file_sync_dir,
        "material_sync_dir": material_sync_dir,
        "node_sync_dir": node_sync_dir,
        "i3d_maps_dir": i3d_maps_dir,
        "local_yaml_dir": local_yaml_dir,
        "global_yaml_dir": global_yaml_dir,
        "global_mats_dir": global_mats_dir,
    }

PATHS = detect_script_dirs()

GLOBAL_PFK_PATH = f"{PATHS['global_yaml_dir']}/pfk_global.yaml"
GLOBAL_PMK_PATH = f"{PATHS['global_yaml_dir']}/pmk_global.yaml"
GLOBAL_PNK_PATH = f"{PATHS['global_yaml_dir']}/pnk_global.yaml"

LOCAL_PFK_PATH  = f"{PATHS['local_yaml_dir']}/pfk_local.yaml"
LOCAL_PMK_PATH  = f"{PATHS['local_yaml_dir']}/pmk_local.yaml"
LOCAL_PNK_PATH  = f"{PATHS['local_yaml_dir']}/pnk_local.yaml"

GIANTS_PMK_PATH = f"{PATHS['global_yaml_dir']}/pmk_giants.yaml"

mats = f"{PATHS['mod_dir']}/_assets/mats"

GLOBAL_PFK  = safe_load_registry(GLOBAL_PFK_PATH,  "PFKRegistry")
GLOBAL_PMK  = safe_load_registry(GLOBAL_PMK_PATH,  "PMKRegistry")
GLOBAL_PNK  = safe_load_registry(GLOBAL_PNK_PATH,  "PNKRegistry")

LOCAL_PFK   = safe_load_registry(LOCAL_PFK_PATH,   "PFKRegistry")
LOCAL_PMK   = safe_load_registry(LOCAL_PMK_PATH,   "PMKRegistry")
LOCAL_PNK   = safe_load_registry(LOCAL_PNK_PATH,   "PNKRegistry")

GIANTS_PMK  = safe_load_registry(GIANTS_PMK_PATH,  "PMKRegistry")

GAME_DATA_ROOT = "D:/portable/GIANTS Software/Farming Simulator 2025/data"

# =============================================================================
# SHARED UTILITIES
# =============================================================================

def load_yaml(path):
    if not os.path.isfile(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data

def save_yaml(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, sort_keys=False)

def safe_load_registry(path, key):
    """
    Loads a registry safely:
    - If file doesn't exist → return {}
    - If file is empty → return {}
    - If key doesn't exist → return {}
    - If YAML is malformed → return {}
    """
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        return {}

    data = load_yaml(path) or {}
    return data.get(key, {}) or {}

def sha1_file(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()

def pfk_from_sha1(sha1_hex):
    return sha1_hex[:4].upper()

def normalize_value(val):
    val = val.strip()
    if " " in val:
        parts = val.split()
        try:
            return [float(p) for p in parts]
        except ValueError:
            return val
    try:
        if "." in val:
            return float(val)
        return int(val)
    except ValueError:
        pass
    if val.lower() == "true":
        return True
    if val.lower() == "false":
        return False
    return val

def resolve_path(filename):
    """
    Resolve an I3D <File filename="..."> reference into an absolute filesystem path.
    This function follows the strict rules you established for path resolution:
    RULES:
    1. "$data/" paths always point into the base‑game data directory (GAME_DATA_ROOT).
       These are never mod-local and never rewritten.
    2. "$mats/" paths always point into the mod’s _assets/mats directory.
       This is your custom namespace for material sync assets.
    3. Absolute paths (starting with a drive letter or leading slash) are returned as-is.
       No normalization, no rewriting, no guessing.
    4. Everything else is treated as a mod-local relative path.
       These are resolved relative to the main I3D directory (PATHS["main_i3d_dir"]).
    NOTES:
    - Backslashes are normalized to forward slashes before processing.
    - This function does NOT check whether the returned path exists.
      Existence checks are handled by png_this() and the PFK builder.
    - This function does NOT attempt extension correction (.png/.dds/.xml).
      That is also handled by png_this().
    """

    global mats
    main_i3d_dir = PATHS["main_i3d_dir"]

    # Normalize slashes for consistency
    clean = filename.replace("\\", "/")

    # ------------------------------------------------------------------
    # 1. Base-game data path: "$data/"
    # ------------------------------------------------------------------
    if clean.startswith("$data/"):
        rel = clean[len("$data/"):]
        return f"{GAME_DATA_ROOT}/{rel}"

    # ------------------------------------------------------------------
    # 2. Mod material sync path: "$mats/"
    # ------------------------------------------------------------------
    if clean.startswith("$mats/"):
        rel = clean[len("$mats/"):]
        return f"{mats}/{rel}"

    # ------------------------------------------------------------------
    # 3. Absolute filesystem path (drive letter or leading slash)
    # ------------------------------------------------------------------
    if os.path.isabs(clean):
        return clean

    # ------------------------------------------------------------------
    # 4. Mod-local relative path (default case)
    # ------------------------------------------------------------------
    return f"{main_i3d_dir}/{clean}"

def find_main_i3d():
    main_i3d_dir = PATHS["main_i3d_dir"].replace("\\", "/")
    i3d_files = glob.glob(f"{main_i3d_dir}/*.i3d")
    if not i3d_files:
        raise RuntimeError("[ERROR] No main I3D found.")
    return i3d_files[0]

def find_i3d_files():
    files = []
    main_i3d_dir = PATHS["main_i3d_dir"].replace("\\", "/")
    file_sync_dir = PATHS["file_sync_dir"].replace("\\", "/")

    files.extend(glob.glob(f"{main_i3d_dir}/*.i3d"))
    files.extend(glob.glob(f"{file_sync_dir}/*.i3d"))

    return files

def parse_files_section(i3d_path):
    tree = ET.parse(i3d_path)
    root = tree.getroot()
    files_node = root.find("Files")

    results = []
    if files_node is None:
        return results

    for f in files_node:
        file_id = f.attrib.get("fileId")
        filename = f.attrib.get("filename")
        if file_id and filename:
            results.append((file_id, filename))
    return results

def png_this(abs_path, prefer_dds=False, prefer_i3d=False, force_dds=False):
    # XML fast-path
    if abs_path.lower().endswith(".xml"):
        if os.path.isfile(abs_path):
            return abs_path, sha1_file(abs_path).lower()
        return None, None

    # Split extension
    stem, ext = os.path.splitext(abs_path)

    png_path = stem + ".png"
    dds_path = stem + ".dds"

    png_sha = sha1_file(png_path).lower() if os.path.isfile(png_path) else None
    dds_sha = sha1_file(dds_path).lower() if os.path.isfile(dds_path) else None

    # Force DDS
    if force_dds and dds_sha:
        return dds_path, dds_sha

    # DDS wins if PNG missing
    if dds_sha and not png_sha:
        return dds_path, dds_sha

    # PNG wins if DDS missing
    if png_sha and not dds_sha:
        return png_path, png_sha

    # Both exist and match
    if png_sha and dds_sha and png_sha == dds_sha:
        return dds_path, dds_sha

    # Conflict
    if png_sha and dds_sha and png_sha != dds_sha:
        if prefer_dds:
            return dds_path, dds_sha
        if prefer_i3d:
            return (png_path, png_sha) if ext.lower() == ".png" else (dds_path, dds_sha)
        return None, None

    # Nothing found
    return None, None

def stem(path):
    """Return filename without extension (GIANTS-style)."""
    path = path.replace("\\", "/")
    filename = path.rsplit("/", 1)[-1]
    return filename.split(".", 1)[0].lower()

def lookup_pfk_stem_only(name_or_path, LOCAL_PFK, GLOBAL_PFK):
    """
    Lookup PFk by stem-only, preferring local PFk registry first,
    then falling back to global PFk registry.
    """

    clean = name_or_path.replace("\\", "/")
    target = clean.rsplit("/", 1)[-1].split(".", 1)[0].lower()

    # -------------------------------------------------------------
    # 1. LOCAL PFk lookup (mod-local assets)
    # -------------------------------------------------------------
    for PFK_KEY, PFK_INFO in LOCAL_PFK.items():
        for f in PFK_INFO.get("files", []):
            f_clean = f.replace("\\", "/")
            f_stem = f_clean.rsplit("/", 1)[-1].split(".", 1)[0].lower()
            if f_stem == target:
                return PFK_KEY

    # -------------------------------------------------------------
    # 2. GLOBAL PFk lookup (GIANTS + mod-local alternates)
    # -------------------------------------------------------------
    for PFK_KEY, PFK_INFO in GLOBAL_PFK.items():
        for f in PFK_INFO.get("files", []):
            f_clean = f.replace("\\", "/")
            f_stem = f_clean.rsplit("/", 1)[-1].split(".", 1)[0].lower()
            if f_stem == target:
                return PFK_KEY

    # -------------------------------------------------------------
    # No match
    # -------------------------------------------------------------
    return None

def lookup_pfk_by_base_filename(name_or_path, GLOBAL_PFK):
    clean = name_or_path.replace("\\", "/")
    base = clean.rsplit("/", 1)[-1].split(".", 1)[0].lower()

    for PFK_KEY, PFK_INFO in GLOBAL_PFK.items():
        for f in PFK_INFO.get("files", []):
            f_clean = f.replace("\\", "/")
            f_base = f_clean.rsplit("/", 1)[-1].split(".", 1)[0].lower()
            if f_base == base:
                return PFK_KEY

    return None

def lookup_pfk_by_path_no_ext(path, GLOBAL_PFK):
    clean = path.replace("\\", "/").lower()
    base_path = clean.rsplit(".", 1)[0]

    for PFK_KEY, PFK_INFO in GLOBAL_PFK.items():
        for f in PFK_INFO.get("files", []):
            f_clean = f.replace("\\", "/").lower()
            f_base = f_clean.rsplit(".", 1)[0]

            if f_base == base_path:
                return PFK_KEY

    return None

def lookup_pfk_by_sha(path, GLOBAL_PFK):
    _, sha1 = png_this(path)

    if not isinstance(sha1, str):
        print(f"[SHA WARN] Cannot compute SHA for '{path}'")
        return None

    for PFK_KEY, PFK_INFO in GLOBAL_PFK.items():
        pfk_sha = PFK_INFO.get("sha1")
        if isinstance(pfk_sha, str) and pfk_sha == sha1:
            return PFK_KEY

    return None

def extract_suffix(name: str):
    """
    Extracts a 4-hex-digit suffix from a name.
    Example: 'chrome__7D11' → '7D11'
    Example: 'leftFender_A3F9' → 'A3F9'
    """
    name = name.strip()
    m = re.search(r'([0-9A-Fa-f]{4})$', name)
    return m.group(1).upper() if m else None

def extract_core_name(name: str):
    """
    Removes Blender prefix, PMK/PNK suffix, and junk.
    Returns the descriptive core name.
    """
    name = name.strip()

    name = re.sub(r'^\d+(\.\d+)*[-_]', '', name)
    name = re.sub(r'[_-]{1,2}[0-9A-Fa-f]{4}$', '', name)

    return name.strip()

def resolve_identity(name: str, registry: dict):
    """
    Returns (identity_key, core_name).
    identity_key = PMK or PNK key.
    core_name = descriptive name without prefix/suffix.
    """

    suffix = extract_suffix(name)
    core = extract_core_name(name)

    # 1. Try suffix match
    if suffix and suffix in registry:
        return suffix, core

    # 2. Try core name match
    for key, info in registry.items():
        if info.get("materialName", "") == core or info.get("nodeName", "") == core:
            return key, core

    return None, core

def update_registry_name_if_changed(identity_key: str, core_name: str, registry: dict, name_field: str):
    """
    Updates registry[name_field] if modder changed descriptive name.
    name_field = 'materialName' or 'nodeName'
    """

    stored = registry[identity_key].get(name_field, "")
    if stored != core_name:
        registry[identity_key][name_field] = core_name
        print(f"[INFO] Updated registry {identity_key} {name_field} → '{core_name}'")

def load_pnk_registry():
    global GLOBAL_PNK

    if os.path.isfile(GLOBAL_PNK_PATH):
        GLOBAL_PNK = safe_load_registry(GLOBAL_PNK_PATH, "PNKRegistry")
        return GLOBAL_PNK

    GLOBAL_PNK = {}
    return GLOBAL_PNK

def load_pmk_registry():
    global GLOBAL_PMK

    if os.path.isfile(GLOBAL_PMK_PATH):
        GLOBAL_PMK = safe_load_registry(GLOBAL_PMK_PATH, "PMKRegistry")
        return GLOBAL_PMK

    GLOBAL_PMK = {}
    return GLOBAL_PMK

def read_i3d_element(i3d_path, element_name, path_string=None, record_flag=False):
    """
    Centralized I3D traversal engine.
    Returns:
        - nodes (list)
        - raw paths (list of lists)
        - optional records (list of dicts)

    Path formats supported:
        "0>5"
        "0>0|5"
        "0>x"
        "0>x-r"
        "0|x -r"   (terminal-friendly)
    """

    # ------------------------------------------------------------
    # Load XML
    # ------------------------------------------------------------
    tree = ET.parse(i3d_path)
    root = tree.getroot()

    # Find the requested element (Scene, Files, Materials, etc.)
    element = root.find(element_name)
    if element is None:
        return []

    # ------------------------------------------------------------
    # If no path is given, return the whole element
    # ------------------------------------------------------------
    if path_string is None:
        if record_flag:
            return [{"node": element, "path": []}]
        return [element]

    # ------------------------------------------------------------
    # Normalize path string
    # ------------------------------------------------------------
    ps = path_string.replace(" ", "")  # allow "x -r"

    recursive = False
    if ps.endswith("-r"):
        recursive = True
        ps = ps[:-2]  # strip "-r"

    # Split root prefix if present
    if ">" in ps:
        root_prefix, remainder = ps.split(">", 1)
    else:
        root_prefix, remainder = "0", ps

    # Split levels
    level_parts = remainder.split("|")

    # Convert levels into usable form
    parsed_levels = []
    for part in level_parts:
        if part == "x":
            parsed_levels.append("x")
        else:
            parsed_levels.append(int(part))

    # ------------------------------------------------------------
    # Navigate to starting node
    # ------------------------------------------------------------
    current_node = element
    start_level = parsed_levels[0]

    results = []          # list of nodes
    raw_paths = []        # list of raw paths

    # Helper: collect subtree if recursive
    def collect_subtree(node, base_path):
        stack = [(node, base_path)]
        while stack:
            n, p = stack.pop()
            results.append(n)
            raw_paths.append(p)
            for idx, child in enumerate(list(n)):
                stack.append((child, p + [idx]))

    # ------------------------------------------------------------
    # Case 1: wildcard at root level ("0>x")
    # ------------------------------------------------------------
    if start_level == "x":
        children = list(current_node)
        for idx, child in enumerate(children):
            base_path = [idx]
            results.append(child)
            raw_paths.append(base_path)

            if recursive:
                collect_subtree(child, base_path)

        # Return records if requested
        if record_flag:
            return [{"node": n, "path": p} for n, p in zip(results, raw_paths)]
        return results

    # ------------------------------------------------------------
    # Case 2: specific index at root level ("0>5")
    # ------------------------------------------------------------
    children = list(current_node)
    if start_level >= len(children):
        return []

    current_node = children[start_level]
    current_path = [start_level]

    # If only one level, return this node
    if len(parsed_levels) == 1:
        results.append(current_node)
        raw_paths.append(current_path)

        if recursive:
            collect_subtree(current_node, current_path)

        if record_flag:
            return [{"node": n, "path": p} for n, p in zip(results, raw_paths)]
        return results

    # ------------------------------------------------------------
    # Case 3: deeper levels ("0>0|5|2")
    # ------------------------------------------------------------
    for lvl in parsed_levels[1:]:
        if lvl == "x":
            # wildcard at deeper level
            children = list(current_node)
            for idx, child in enumerate(children):
                base_path = current_path + [idx]
                results.append(child)
                raw_paths.append(base_path)

                if recursive:
                    collect_subtree(child, base_path)
            break

        else:
            # specific index
            children = list(current_node)
            if lvl >= len(children):
                return []
            current_node = children[lvl]
            current_path.append(lvl)
    else:
        # final node reached
        results.append(current_node)
        raw_paths.append(current_path)

        if recursive:
            collect_subtree(current_node, current_path)

    # ------------------------------------------------------------
    # Return results
    # ------------------------------------------------------------
    if record_flag:
        return [{"node": n, "path": p} for n, p in zip(results, raw_paths)]
    return results

# =============================================================================
# PFK INGESTION ENGINE (Shared External Functions)
# =============================================================================

def pfk_lookup_or_create(sha, global_pfk):
    """
    Given a SHA1, return the correct PFk key.
    Handles collision resolution exactly like your existing logic.
    """
    # Existing PFk?
    for pfk, info in global_pfk.items():
        if info.get("sha1") == sha:
            return pfk

    # New PFk
    pfk = sha[:4].upper()
    i = 0
    while pfk in global_pfk and global_pfk[pfk].get("sha1") != sha:
        i += 1
        if i + 4 > len(sha):
            raise RuntimeError(f"PFK collision resolution failed for SHA {sha}")
        pfk = sha[i:i+4].upper()

    return pfk


def pfk_ingest_file(pfk, sha, logical_path, global_pfk, namespace):
    """
    Add logical_path to GLOBAL_PFK[pfk] using namespace rules.
    Namespace rules:
        $data → never overridden
        $mats → overrides mod paths
        $mods → future-safe, no overrides today
    """
    entry = global_pfk.setdefault(pfk, {"sha1": sha, "files": []})

    # Sanity check
    if entry["sha1"] != sha:
        raise RuntimeError(f"PFK {pfk} has conflicting SHA1 values!")

    existing = entry["files"]

    # $data never overridden
    if any(p.startswith("$data/") for p in existing):
        if logical_path not in existing:
            existing.append(logical_path)
        return

    # $mats overrides mod paths
    if namespace == "$mats":
        if any(p.startswith("mods/") or p.startswith("$mods/") for p in existing):
            entry["files"] = [logical_path]
            return

    # Default: append if not present
    if logical_path not in existing:
        existing.append(logical_path)


def hash_file(abs_path):
    """
    Compute SHA1 for a file. Return None on failure.
    """
    try:
        return sha1_file(abs_path)
    except Exception as e:
        print(f"[WARN] Failed to hash {abs_path}: {e}")
        return None


def hash_and_ingest(abs_path, logical_path, namespace, global_pfk):
    """
    Full ingestion pipeline:
        - hash file
        - lookup/create PFk
        - ingest into global registry
        - return PFk
    """
    sha = hash_file(abs_path)
    if sha is None:
        return None

    pfk = pfk_lookup_or_create(sha, global_pfk)
    pfk_ingest_file(pfk, sha, logical_path, global_pfk, namespace)
    return pfk


def walk_and_ingest(root, namespace, filter_rules, global_pfk):
    """
    Walk a directory, filter files, ingest all valid assets.
    filter_rules: function(fname, logical_path) → True/False
    """
    count = 0

    for root_dir, dirs, files in os.walk(root):
        for fname in files:
            abs_path = f"{root_dir}/{fname}"
            rel_path = abs_path[len(root)+1:]
            logical_path = f"{namespace}/{rel_path}"

            if not filter_rules(fname, logical_path):
                continue

            count += 1
            if count % 2000 == 0:
                print(f"[INFO] Processed {count} files...")

            hash_and_ingest(abs_path, logical_path, namespace, global_pfk)

    return count

# =============================================================================
# MAJIK_MAPPER
# =============================================================================

DEFAULT_CONFIG = {
    "exclude_if_contains": ["/", "\\", ">", "|", " ", "<", "=", ":"],
    "exclude_if_tag": ["i3dMapping", "l10n"],
    "exclude_if_attr": ["name", "title", "colorScale"],
    "max_length": 64
}

def load_config(config_path="config.json"):
    if not os.path.exists(config_path):
        return DEFAULT_CONFIG
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        print(f"Warning: Failed to load {config_path}: {e}")
        print("Using built-in default filter config.")
        return DEFAULT_CONFIG
    cfg = DEFAULT_CONFIG.copy()
    cfg.update({k: v for k, v in data.items() if k in cfg})
    return cfg

def walk(node, path, results):
    name = node.attrib.get("name")
    if name:
        results.append((name, list(path)))
    children = list(node)
    for i, child in enumerate(children):
        walk(child, path + [i], results)

def compact_path(path):
    if not path:
        return "0>"
    root = path[0]
    rest = path[1:]
    if not rest:
        return f"{root}>"
    return f'{root}>' + "|".join(str(i) for i in rest)

def generate_all_mappings(i3d_file):
    tree = ET.parse(i3d_file)
    root = tree.getroot()
    scene = root.find("Scene")
    if scene is None:
        raise ValueError("No <Scene> section found in .i3d file")
    results = []
    for comp_index, child in enumerate(list(scene)):
        walk(child, [comp_index], results)
    return results

def build_name_index(mappings):
    index = defaultdict(list)
    for name, path in mappings:
        index[name].append(path)
    return index

def autodetect_file(ext, search_dir=None):
    if search_dir is None:
        search_dir = os.getcwd()
    candidates = [f for f in os.listdir(search_dir) if f.lower().endswith(ext)]
    if not candidates:
        return None
    return candidates[0]

def run_raw_i3d_mode(i3d_file, output_file):
    tree = ET.parse(i3d_file)
    root = tree.getroot()
    scene = root.find("Scene")
    if scene is None:
        raise ValueError("No <Scene> section found in .i3d file")

    with open(output_file, "w", encoding="utf-8") as f:
        def raw_walk(node, path):
            name = node.attrib.get("name")
            if name:
                f.write(f'<i3dMapping id="{name}" node="{compact_path(path)}"/>\n')
            for i, child in enumerate(list(node)):
                raw_walk(child, path + [i])

        for comp_index, child in enumerate(list(scene)):
            raw_walk(child, [comp_index])

    print(f"Done. Mode=RAW_I3D. Output written to {output_file}")

def extract_xml_names_xml_only(xml_file, config):
    tree = ET.parse(xml_file)
    root = tree.getroot()

    names = set()
    exclude_if_contains = config.get("exclude_if_contains", [])
    exclude_if_tag = set(config.get("exclude_if_tag", []))
    exclude_if_attr = set(config.get("exclude_if_attr", []))
    max_length = config.get("max_length", 64)

    for elem in root.iter():
        tag_name = elem.tag
        if tag_name in exclude_if_tag:
            continue
        for attr_name, attr_val in elem.attrib.items():
            if attr_name in exclude_if_attr:
                continue
            val = attr_val.strip()
            if not val:
                continue
            if len(val) > max_length:
                continue
            if any(ch in val for ch in exclude_if_contains):
                continue
            names.add(val)
    return names

def extract_ids_from_i3d_mappings(xml_file):
    tree = ET.parse(xml_file)
    root = tree.getroot()
    ids = []
    for elem in root.iter("i3dMapping"):
        id_val = elem.attrib.get("id")
        if id_val:
            ids.append(id_val)
    return ids

def write_output(output_file, selected_name_to_paths, mode_label):
    flat = []
    for name, paths in selected_name_to_paths.items():
        for p in paths:
            flat.append((name, compact_path(p)))

    with open(output_file, "w", encoding="utf-8") as f:
        for name, path_str in flat:
            f.write(f'<i3dMapping id="{name}" node="{path_str}"/>\n')

        duplicates = {name: paths for name, paths in selected_name_to_paths.items() if len(paths) > 1}
        if duplicates:
            f.write("\n<!-- WARNING: Duplicate node names detected ({}) [{}] -->\n"
                    .format(mode_label, len(duplicates)))
            sorted_dupes = sorted(duplicates.items(), key=lambda item: len(item[1]))
            for name, paths in sorted_dupes:
                f.write(f'<!-- "{name}" appears {len(paths)} times: -->\n')
                for p in paths:
                    f.write(f'<!--     {compact_path(p)} -->\n')

def run_majik_mapper_mode(mode):
    i3d_maps_dir = PATHS["i3d_maps_dir"]
    os.makedirs(i3d_maps_dir, exist_ok=True)
    os.chdir(i3d_maps_dir)

    i3d_file = autodetect_file(".i3d", search_dir=i3d_maps_dir)
    xml_file = autodetect_file(".xml", search_dir=i3d_maps_dir)

    if not i3d_file:
        print("Error: No .i3d file found in i3dMaps/")
        return

    config = load_config("config.json")

    if mode == "raw":
        run_raw_i3d_mode(i3d_file, "i3d_mappings.raw.txt")
        return

    all_mappings = generate_all_mappings(i3d_file)
    name_index = build_name_index(all_mappings)
    selected = {}

    if mode == "full":
        selected = name_index
        mode_label = "FULL_I3D"

    elif mode == "xml-only":
        if not xml_file:
            print("Error: XML-only mode requires an XML file in i3dMaps/")
            return
        xml_names = extract_xml_names_xml_only(xml_file, config)
        for name in xml_names:
            if name in name_index:
                selected[name] = name_index[name]
        mode_label = "XML_ONLY"

    elif mode == "remap":
        if not xml_file:
            print("Error: XML-remap mode requires an XML file in i3dMaps/")
            return
        ids = extract_ids_from_i3d_mappings(xml_file)
        for id_name in ids:
            if id_name in name_index:
                selected[id_name] = name_index[id_name]
        mode_label = "XML_REMAP"

    else:
        print(f"Unknown Majik_mapper mode: {mode}")
        return

    output_file = f"i3d_mappings.{mode}.txt"
    write_output(output_file, selected, mode_label)
    print(f"Done. Mode={mode_label}. Output written to {output_file}")

def run_majik_mapper():
    i3d_maps_dir = PATHS["i3d_maps_dir"]
    os.makedirs(i3d_maps_dir, exist_ok=True)
    os.chdir(i3d_maps_dir)

    parser = argparse.ArgumentParser(
        description="GIANTS I3D mapping generator (compact paths, multi-mode, config-driven).")
    parser.add_argument("i3d", nargs="?", help="Path to .i3d file (optional, auto-detected if omitted).")
    parser.add_argument("--xml-only", nargs="?", const=True,
                        help="XML-only mode: map names referenced in XML (excluding existing <i3dMapping> entries). "
                             "Optionally pass XML path, otherwise auto-detected.")
    parser.add_argument("--remap", nargs="?", const=True,
                        help="XML-remap mode: remap only IDs already in <i3dMappings>. "
                             "Optionally pass XML path, otherwise auto-detected.")
    parser.add_argument("-o", "--output", help="Output file name (default: i3d_mappings.xml).")
    parser.add_argument("--config", help="Path to config.json (default: ./config.json).")
    parser.add_argument("--raw-i3d", action="store_true",
                        help="Raw I3D dump: write each node in DFS order with no duplicate grouping.")

    args = parser.parse_args([])

    mode_xml_only = args.xml_only is not None
    mode_remap = args.remap is not None

    if mode_xml_only and mode_remap:
        print("Error: --xml-only and --remap cannot be used together.")
        return

    config_path = args.config if args.config else "config.json"
    config = load_config(config_path)
    print(f"Using config: {config_path if os.path.exists(config_path) else 'built-in defaults'}")

    if args.i3d:
        i3d_file = args.i3d
    else:
        i3d_file = autodetect_file(".i3d", search_dir=i3d_maps_dir)
        if not i3d_file:
            print("Error: No .i3d files found in i3dMaps directory.")
            return
        print(f"Auto-detected .i3d file: {i3d_file}")

    xml_file = None
    if mode_xml_only:
        if isinstance(args.xml_only, str):
            xml_file = args.xml_only
        else:
            xml_file = autodetect_file(".xml", search_dir=i3d_maps_dir)
        if not xml_file:
            print("Error: XML-only mode requested but no .xml file specified or found.")
            return
        print(f"XML-only mode using XML file: {xml_file}")

    if mode_remap:
        if isinstance(args.remap, str):
            xml_file = args.remap
        else:
            xml_file = autodetect_file(".xml", search_dir=i3d_maps_dir)
        if not xml_file:
            print("Error: XML-remap mode requested but no .xml file specified or found.")
            return
        print(f"XML-remap mode using XML file: {xml_file}")

    output_file = args.output if args.output else "i3d_mappings.xml"

    if args.raw_i3d:
        run_raw_i3d_mode(i3d_file, output_file)
        return

    all_mappings = generate_all_mappings(i3d_file)
    name_index = build_name_index(all_mappings)
    selected_name_to_paths = {}

    if not mode_xml_only and not mode_remap:
        for name, paths in name_index.items():
            selected_name_to_paths[name] = paths
        mode_label = "FULL_I3D"

    elif mode_xml_only:
        xml_names = extract_xml_names_xml_only(xml_file, config)
        missing_in_i3d = []
        for name in sorted(xml_names):
            if name in name_index:
                selected_name_to_paths[name] = name_index[name]
            else:
                missing_in_i3d.append(name)
        mode_label = "XML_ONLY"
        if missing_in_i3d:
            print("Warning: The following XML-referenced names were not found in the I3D:")
            for n in missing_in_i3d:
                print(f"  - {n}")

    elif mode_remap:
        ids = extract_ids_from_i3d_mappings(xml_file)
        missing_in_i3d = []
        for id_name in ids:
            if id_name in name_index:
                selected_name_to_paths[id_name] = name_index[id_name]
            else:
                missing_in_i3d.append(id_name)
        mode_label = "XML_REMAP"
        if missing_in_i3d:
            print("Warning: The following IDs from <i3dMappings> were not found in the I3D:")
            for n in missing_in_i3d:
                print(f"  - {n}")

    write_output(output_file, selected_name_to_paths, mode_label)
    print(f"Done. Mode={mode_label}. Output written to {output_file}")

# =============================================================================
# PFK BUILDER (Clone Hunter)
# =============================================================================


# PFk lookup table for PMK builder
fileid_to_pfk = {}

def pfk_lookup(file_id):
    if file_id not in fileid_to_pfk:
        raise KeyError(f"Unknown fileId {file_id} in PMK builder")
    return fileid_to_pfk[file_id]

def build_pfks():
    global fileid_to_pfk
    global GLOBAL_PFK
    global LOCAL_PFK

    # Track whether we changed the global registry this run
    global_modified = False

    # Load GLOBAL_PFK fresh
    GLOBAL_PFK = safe_load_registry(GLOBAL_PFK_PATH, "PFKRegistry")
    global_pfk = GLOBAL_PFK

    # LOCAL PFk is always fresh
    LOCAL_PFK = {}

    i3d_files = find_i3d_files()
    print(f"[INFO] Found {len(i3d_files)} I3D file(s) to scan.")

    # Duplicate-hunter tables
    dupe_table = {}
    fileid_to_pfk = {}
    broken_files = []

    # -------------------------------------------------------------------------
    # SCAN ALL I3Ds
    # -------------------------------------------------------------------------
    for i3d_path in i3d_files:
        rel_i3d = os.path.relpath(i3d_path, PATHS["mod_dir"])
        print(f"[INFO] Scanning I3D: {rel_i3d}")

        # CENTRALIZED TRAVERSAL
        records = read_i3d_element(
            i3d_path,
            element_name="Files",
            path_string="0>x",
            record_flag=True
        )

        # Process each <File> node
        for rec in records:
            node = rec["node"]
            file_id = node.attrib.get("id", "").strip()
            fname   = node.attrib.get("filename", "").strip()

            # CRITICAL: malformed <File> entry
            if not file_id or not fname:
                print("************************************************************")
                print("***   ⚠️  MALFORMED <File> ENTRY — ACTION REQUIRED        ⚠️   ***")
                print("************************************************************")
                print(f"In I3D: {rel_i3d}")
                print("A <File> node is missing 'id' or 'filename'.")
                print("This indicates a corrupted or invalid I3D structure.")
                print("PFK generation cannot continue until this is fixed.")
                print("************************************************************")

                if global_modified:
                    save_yaml(GLOBAL_PFK_PATH, {"PFKRegistry": GLOBAL_PFK})
                    print(f"[INFO] Global PFk saved (progress preserved): {GLOBAL_PFK_PATH}")

                return

            # Resolve path
            abs_path = resolve_path(fname)
            mat_path, sha = png_this(abs_path)

            if sha is None:
                broken_files.append({
                    "fileId": file_id,
                    "filename": fname,
                    "i3d": rel_i3d,
                    "path": abs_path
                })
                print(f"[WARN] No PNG/DDS/XML found for '{fname}'")
                continue

            # IDENTICAL DUPLICATE DETECTION
            if sha in dupe_table:
                dupe_table[sha].append({
                    "fileId": file_id,
                    "filename": fname,
                    "i3d": rel_i3d,
                    "path": mat_path
                })
                print(f"[WARN] Duplicate detected: '{fname}' (fileId {file_id})")
                continue

            # FIRST TIME SEEING THIS FILE CONTENT
            dupe_table[sha] = [{
                "fileId": file_id,
                "filename": fname,
                "i3d": rel_i3d,
                "path": mat_path
            }]

            # -----------------------------------------------------------------
            # NEW SHARED INGESTION ENGINE
            # -----------------------------------------------------------------
            pfk = hash_and_ingest(
                abs_path=mat_path,
                logical_path=mat_path,
                namespace="$mods",
                global_pfk=global_pfk
            )

            if pfk is None:
                print(f"[ERROR] Failed to ingest '{fname}'")
                continue

            global_modified = True

            # LOCAL PFk ingestion
            local_entry = LOCAL_PFK.setdefault(pfk, {"sha1": sha, "files": []})
            if mat_path not in local_entry["files"]:
                local_entry["files"].append(mat_path)

            # fileId → PFk mapping
            fileid_to_pfk[file_id] = pfk

    # -------------------------------------------------------------------------
    # BUILD DUPLICATE REPORT
    # -------------------------------------------------------------------------
    has_dupes = False

    for sha, records in dupe_table.items():
        if len(records) > 1:
            if not has_dupes:
                print("\n\n****************************************")
                print("***      DUPLICATE FILES DETECTED    ***")
                print("****************************************\n")
                has_dupes = True

            print(f"Hash: {sha}")
            print("Files:")
            for f in records:
                print(f"  fileId={f['fileId']} in {f['i3d']}")
                print(f"    Path: {f['path']}")
            print("------------------------")

    # -------------------------------------------------------------------------
    # HANDLE DUPLICATES
    # -------------------------------------------------------------------------
    if has_dupes:
        print("************************************************************")
        print("***   ⚠️  CRITICAL DUPLICATE TEXTURES — ACTION REQUIRED  ⚠️   ***")
        print("************************************************************")
        print("These files are BIT-IDENTICAL.")
        print("This WILL corrupt PFk/PMK generation.")
        print("Resolve these duplicates BEFORE running PMK.")
        print("************************************************************")

        # Save global PFk if we changed it this run
        if global_modified:
            save_yaml(GLOBAL_PFK_PATH, {"PFKRegistry": GLOBAL_PFK})
            print(f"[INFO] Global PFk saved (progress preserved): {GLOBAL_PFK_PATH}")

        return  # <-- END THE PFK BUILD IMMEDIATELY
    
    # -------------------------------------------------------------------------
    # BROKEN FILE PATHS FOUND
    # -------------------------------------------------------------------------
    if broken_files:
        print("\n[ERROR] Broken file entries detected:")
        for b in broken_files:
            print(f"  fileId {b['fileId']} → '{b['filename']}' → {b['path']}")

        # Save global PFk if we changed it this run
        if global_modified:
            save_yaml(GLOBAL_PFK_PATH, {"PFKRegistry": GLOBAL_PFK})
            print(f"[INFO] Global PFk saved (progress preserved): {GLOBAL_PFK_PATH}")

        return

    # -------------------------------------------------------------------------
    # NO DUPES — CONFIRM CONTINUE
    # -------------------------------------------------------------------------
    print("\n[INFO] No duplicate textures detected.")
    print("[INFO] PFk registry is clean.\n")

    print("1. Continue to PMK build")
    print("2. End PFk build")

    choice = input("> ").strip()

    if choice != "1":
        print("[INFO] PFk build ended by user choice.")

        # Save global PFk if we changed it this run
        if global_modified:
            save_yaml(GLOBAL_PFK_PATH, {"PFKRegistry": GLOBAL_PFK})
            print(f"[INFO] Global PFk saved (progress preserved): {GLOBAL_PFK_PATH}")

        return  # <-- STOP BEFORE PMK BUILD

    # -------------------------------------------------------------------------
    # SAVE REGISTRIES (PFK IS CLEAN, USER CONTINUES)
    # -------------------------------------------------------------------------

    # --- REPAIR GLOBAL USING FINAL LOCAL PFk ---
    for pfk, info in LOCAL_PFK.items():
        if pfk not in GLOBAL_PFK:
            GLOBAL_PFK[pfk] = info
            global_modified = True
        else:
            g_files = GLOBAL_PFK[pfk].setdefault("files", [])
            for f in info.get("files", []):
                if f not in g_files:
                    g_files.append(f)
                    global_modified = True

    # Normalize all global PFk file lists
    for pfk, info in GLOBAL_PFK.items():
        files = info.get("files", [])
        clean = sorted(set(f.replace("\\", "/") for f in files))
        info["files"] = clean

    # Normalize local PFk file lists
    for pfk, info in LOCAL_PFK.items():
        files = info.get("files", [])
        clean = sorted(set(f.replace("\\", "/") for f in files))
        info["files"] = clean

    # Always save global PFk if modified
    if global_modified:
        save_yaml(GLOBAL_PFK_PATH, {"PFKRegistry": GLOBAL_PFK})
        print(f"[INFO] Global PFk saved: {GLOBAL_PFK_PATH}")
    else:
        print("[INFO] Global PFk unchanged; no save needed.")

    # Save local PFk only on a clean run (this branch is only reached when clean)
    save_yaml(LOCAL_PFK_PATH, {"PFKRegistry": LOCAL_PFK})
    print(f"[INFO] Local PFk saved:  {LOCAL_PFK_PATH}")

    # -------------------------------------------------------------------------
    # CONTINUE TO PMK BUILD
    # -------------------------------------------------------------------------
    build_pmks()

# =============================================================================
# PMK BUILDER
# =============================================================================

def build_pmk_identity(material_node, pfk_lookup_func):
    identity = {"parameters": {}}  # always present

    # Material tag parameters (XMK parameters)
    for attr, val in material_node.attrib.items():
        if attr in ("materialId", "name"):
            continue
        if attr == "customShaderId":
            identity["shader"] = pfk_lookup_func(val)
            continue
        identity["parameters"][attr] = normalize_value(val)

    # Child tags: textures + CustomParameter tags
    for child in material_node:
        if "fileId" in child.attrib:
            file_id = child.attrib["fileId"]
            pfk = pfk_lookup_func(file_id)
            tag = child.tag.lower()

            if tag == "texture":
                slot = "diffuse"
            elif tag == "normalmap":
                slot = "normal"
            elif tag == "glossmap":
                slot = "gloss"
            elif tag == "custommap":
                slot = child.attrib.get("name", "custom")
            else:
                slot = tag

            identity.setdefault("textures", {})[slot] = pfk
            continue

        if "value" in child.attrib:
            name = child.attrib.get("name")
            if name:
                identity["parameters"][name] = normalize_value(child.attrib["value"])
            continue

    return identity

def hash_pmk(identity_blob):
    serialized = json.dumps(identity_blob, sort_keys=True)
    sha = hashlib.sha1(serialized.encode("utf-8")).hexdigest()
    pmk = sha[0:4].upper()

    print(f"[PMK] SHA={sha} initial PMK={pmk}")

    i = 0
    while pmk in GLOBAL_PMK:
        existing_sha = GLOBAL_PMK[pmk]["sha1"]

        if existing_sha == sha:
            print(f"[PMK] DUPLICATE IDENTITY → Reusing PMK {pmk}")
            return pmk

        print(f"[PMK] COLLISION: PMK {pmk} already used by SHA {existing_sha}")
        i += 1

        if i + 4 > len(sha):
            raise RuntimeError(f"PMK collision resolution failed for SHA {sha}")

        pmk = sha[i:i+4].upper()
        print(f"[PMK] Trying next window → PMK={pmk}")

    print(f"[PMK] NEW PMK GENERATED → {pmk}")
    return pmk

def build_pmk_entry(material_node, identity_blob, pmk_hash, sha, i3d_path):
    entry = {
        "materialName": material_node.attrib.get("name", "UNKNOWN"),
        "sha1": sha,
    }
    # Shader immediately after sha1
    if "shader" in identity_blob:
        entry["shader"] = identity_blob["shader"]
    # Textures above parameters
    if "textures" in identity_blob and identity_blob["textures"]:
        entry["textures"] = identity_blob["textures"]
    # Parameters after textures
    if "parameters" in identity_blob and identity_blob["parameters"]:
        entry["parameters"] = identity_blob["parameters"]
    # File paths last
    entry["filePaths"] = [i3d_path]

    return entry

def process_material(material_node, pfk_lookup_func, i3d_path):
    identity = build_pmk_identity(material_node, pfk_lookup_func)

    # Abort if ANY texture PFk is missing
    if "textures" in identity:
        for slot, pfk in identity["textures"].items():
            if pfk == "????":
                print(f"[ERROR] PMK aborted: missing PFk for texture slot '{slot}' in material '{material_node.attrib.get('name')}'")
                return None, None

    # Abort if shader PFk is missing
    if identity.get("shader") == "????":
        print(f"[ERROR] PMK aborted: missing shader PFk in material '{material_node.attrib.get('name')}'")
        return None, None

    serialized = json.dumps(identity, sort_keys=True)
    sha = hashlib.sha1(serialized.encode("utf-8")).hexdigest()

    pmk_hash = hash_pmk(identity)
    entry = build_pmk_entry(material_node, identity, pmk_hash, sha, i3d_path)

    return pmk_hash, entry

def build_pmks():
    global GLOBAL_PMK
    global LOCAL_PMK
    global GIANTS_PMK

    print("[INFO] Building PMKs...")

    # ---------------------------------------------------------
    # LOCAL PMK SETUP (fresh every run)
    # ---------------------------------------------------------

    LOCAL_PMK = {}      # fresh, do NOT load old YAML
    pmk_registry = {}   # this run only

    i3d_files = find_i3d_files()

    # ---------------------------------------------------------
    # SCAN ALL I3Ds AND BUILD PMKs (CENTRALIZED TRAVERSAL)
    # ---------------------------------------------------------
    for i3d_path in i3d_files:

        records = read_i3d_element(
            i3d_path,
            element_name="Scene",
            path_string="0>x-r",     # full recursive scan
            record_flag=True
        )

        for rec in records:
            node = rec["node"]

            if node.tag != "Material":
                continue

            pmk_hash, entry = process_material(node, pfk_lookup, i3d_path)
            if pmk_hash is None:
                continue

            # This run only
            pmk_registry[pmk_hash] = entry

            # Local PMK (fresh)
            LOCAL_PMK[pmk_hash] = entry

            print(f"[INFO] PMK {pmk_hash} for material {entry['materialName']}")

    # ---------------------------------------------------------
    # SUMMARY
    # ---------------------------------------------------------
    print("\n================ PMK SUMMARY ================")

    total_materials = 0
    for i3d_path in i3d_files:
        records = read_i3d_element(
            i3d_path,
            element_name="Scene",
            path_string="0>x-r",
            record_flag=True
        )
        total_materials += sum(1 for r in records if r["node"].tag == "Material")

    total_pmks = len(pmk_registry)

    print(f"Total materials processed: {total_materials}")
    print(f"Total PMKs generated:      {total_pmks}")

    # ---------------------------------------------------------
    # DETECT DUPLICATE SHA1 IDENTITIES
    # ---------------------------------------------------------
    seen_sha = {}
    duplicate_sha = []

    for pmk, entry in pmk_registry.items():
        sha = entry["sha1"]
        if sha in seen_sha:
            duplicate_sha.append((sha, pmk, seen_sha[sha]))
        else:
            seen_sha[sha] = pmk

    # ---------------------------------------------------------
    # DETECT DUPLICATE PMK HASHES
    # ---------------------------------------------------------
    seen_pmk = set()
    duplicate_pmk = []

    for pmk in pmk_registry.keys():
        if pmk in seen_pmk:
            duplicate_pmk.append(pmk)
        else:
            seen_pmk.add(pmk)

    print("==============================================\n")

    # ---------------------------------------------------------
    # HANDLE DUPLICATES (FATAL ERROR)
    # ---------------------------------------------------------
    if duplicate_sha or duplicate_pmk:
        print("\n************************************************************")
        print("***   ⚠️  CRITICAL PMK DUPLICATES — ACTION REQUIRED  ⚠️   ***")
        print("************************************************************")
        if duplicate_sha:
            print("Duplicate SHA1 identities detected:")
            for sha, pmk1, pmk2 in duplicate_sha:
                print(f"SHA {sha} → PMKs {pmk1} and {pmk2}")
        if duplicate_pmk:
            print("\nDuplicate PMK hashes detected:")
            for pmk in duplicate_pmk:
                print(f"PMK {pmk} appears more than once.")
        print("\nPMK generation aborted. Fix these issues and rerun.")
        print("************************************************************\n")
        return

    # ---------------------------------------------------------
    # NO DUPES — MERGE LOCAL → GLOBAL
    # ---------------------------------------------------------
    for pmk_hash, entry in LOCAL_PMK.items():

        # 1. GIANTS PMK?  (skip logging globally)
        if pmk_hash in GIANTS_PMK:
            continue

        # 2. Already known mod material?  (skip logging globally)
        if pmk_hash in GLOBAL_PMK:
            g_paths = GLOBAL_PMK[pmk_hash].setdefault("filePaths", [])
            for p in entry.get("filePaths", []):
                if p not in g_paths:
                    g_paths.append(p)
            continue

        # 3. NEW mod-origin material → add to global PMK
        GLOBAL_PMK[pmk_hash] = entry

        # 4. Merge filePaths only (dedupe)
        paths = GLOBAL_PMK[pmk_hash].setdefault("filePaths", [])
        for p in entry.get("filePaths", []):
            if p not in paths:
                paths.append(p)

    # Normalize filePaths only
    for pmk, info in GLOBAL_PMK.items():
        paths = info.get("filePaths", [])
        if isinstance(paths, list):
            info["filePaths"] = sorted(set(p.replace("\\", "/") for p in paths))

    # ---------------------------------------------------------
    # SAVE REGISTRIES
    # ---------------------------------------------------------
    save_yaml(LOCAL_PMK_PATH, {"PMKRegistry": LOCAL_PMK})
    save_yaml(GLOBAL_PMK_PATH, {"PMKRegistry": GLOBAL_PMK})

    print(f"[INFO] Local PMK saved:  {LOCAL_PMK_PATH}")
    print(f"[INFO] Global PMK saved: {GLOBAL_PMK_PATH}")

def pmk_lookup(mid):
    # GLOBAL PMKs first (mod-origin)
    if mid in GLOBAL_PMK:
        return GLOBAL_PMK[mid]

    # GIANTS PMKs second (base-game)
    if mid in GIANTS_PMK:
        return GIANTS_PMK[mid]

    # Nothing found → fatal
    raise RuntimeError(f"Missing PMK for materialId {mid}")

# =============================================================================
# PNK builder v2
# =============================================================================

def build_pnks_v2():
    print("[INFO] Building PNK v2...")

    global GLOBAL_PNK
    global LOCAL_PNK
    global GLOBAL_PMK

    GLOBAL_PNK = safe_load_registry(GLOBAL_PNK_PATH, "PNKRegistry")
    LOCAL_PNK  = safe_load_registry(LOCAL_PNK_PATH, "PNKRegistry")
    GLOBAL_PMK = safe_load_registry(GLOBAL_PMK_PATH, "PMKRegistry")

    gpnk = GLOBAL_PNK
    lpnk = LOCAL_PNK

    main_i3d_dir = PATHS["main_i3d_dir"]
    i3d_files = glob.glob(os.path.join(main_i3d_dir, "*.i3d"))
    if not i3d_files:
        print("[ERROR] No main I3D found.")
        return

    i3d_path = i3d_files[0]

    # -------------------------------------------------------------------------
    # Pass 1: collect all nodes with their paths (centralized traversal)
    # -------------------------------------------------------------------------
    records = read_i3d_element(
        i3d_path,
        element_name="Scene",
        path_string="0>x-r",     # all children + recursive
        record_flag=True          # return node + raw path
    )

    # -------------------------------------------------------------------------
    # Pass 2: assign PNKs (short) + permanent IDs (long)
    # -------------------------------------------------------------------------
    path_to_pnk = {}
    pnk_report_lines = []

    for rec in records:
        node = rec["node"]
        path = rec["path"]

        name = node.attrib.get("name", "")
        path_str = compact_path(path)

        # Extract transform attributes (if present)
        translation = node.attrib.get("translation")
        rotation    = node.attrib.get("rotation")
        scale       = node.attrib.get("scale")

        # Collect all other attributes except name, materialIds, and transforms
        misc_attrs = {}
        for attr, val in node.attrib.items():
            if attr in ("name", "materialIds", "translation", "rotation", "scale"):
                continue
            misc_attrs[attr] = val

        mat_ids = node.attrib.get("materialIds", "")
        if mat_ids.strip():
            raw_list = mat_ids.split(",")
            slot_count = len(raw_list)

            pmks = []
            for mid in raw_list:
                mid = mid.strip()
                pmk = pmk_lookup(mid)
                pmks.append(pmk)
        else:
            slot_count = 0
            pmks = []

        existing_pnk = None
        for pnk_key, entry in gpnk.items():
            if entry.get("name") == name and entry.get("path") == path_str:
                existing_pnk = pnk_key
                break

        if existing_pnk:
            pnk = existing_pnk
            id40 = gpnk[pnk]["id"]
        else:
            id40 = secrets.token_hex(20).upper()   # permanent 160-bit ID
            pnk = id40[:4]                         # short label

            i = 0
            while pnk in gpnk:
                i += 1
                pnk = id40[i:i+4]

        entry = {
            "id": id40,
            "name": name,
            "type": node.tag,
            "path": path_str,
        }

        # Preferred ordering
        if translation: entry["translation"] = translation
        if rotation:    entry["rotation"]    = rotation
        if scale:       entry["scale"]       = scale

        # Miscellaneous attributes
        for k, v in misc_attrs.items():
            entry[k] = v

        # Material info
        entry["slotCount"] = slot_count
        entry["materials"] = pmks

        gpnk[pnk] = entry
        lpnk[pnk] = entry

        path_to_pnk[tuple(path)] = pnk
        pnk_report_lines.append(f"{pnk}  {name}  {path_str}  slots={slot_count}")

    # -------------------------------------------------------------------------
    # Pass 3: fill parent/children PNK references
    # -------------------------------------------------------------------------
    for rec in records:
        path = rec["path"]
        this_pnk = path_to_pnk[tuple(path)]

        # Parent PNK
        parent_pnk = None
        if path:
            parent_pnk = path_to_pnk.get(tuple(path[:-1]))

        # Children PNKs
        children_pnks = []
        for child_rec in records:
            child_path = child_rec["path"]
            if child_path[:-1] == path:
                child_pnk = path_to_pnk[tuple(child_path)]
                children_pnks.append(child_pnk)

        # Update entry
        entry = gpnk[this_pnk]
        entry["parent"] = parent_pnk
        entry["children"] = children_pnks

        lpnk[this_pnk]["parent"]   = parent_pnk
        lpnk[this_pnk]["children"] = children_pnks

    # -------------------------------------------------------------------------
    # Save registries and report
    # -------------------------------------------------------------------------
    save_yaml(GLOBAL_PNK_PATH, {"PNKRegistry": GLOBAL_PNK})
    save_yaml(LOCAL_PNK_PATH,  {"PNKRegistry": LOCAL_PNK})

    report_path = os.path.join(PATHS["node_sync_dir"], "pnk_report_v2.txt")
    os.makedirs(PATHS["node_sync_dir"], exist_ok=True)
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("\n".join(pnk_report_lines))

    print(f"[INFO] Local PNK v2 saved:  {LOCAL_PNK_PATH}")
    print(f"[INFO] Global PNK v2 saved: {GLOBAL_PNK_PATH}")
    print(f"[INFO] Report written:      {report_path}")

# =============================================================================
# MATERIAL_SYNC (Modernized but same purpose)
# =============================================================================

OLD_FILE = os.path.join(PATHS["material_sync_dir"], "old.i3d")
NEW_FILE = os.path.join(PATHS["material_sync_dir"], "new.i3d")
OUT_FILE = os.path.join(PATHS["material_sync_dir"], "patched.i3d")

def extract_alpha_core(name: str) -> str:
    """
    Extracts the alphabetic core of a Shape name.
    Modernized to be more robust and predictable.
    Example:
        'leftFender_A3F9' → 'leftFender'
        'chrome__7D11'    → 'chrome'
        'panel.001'       → 'panel'
    """
    # Remove Blender numeric suffixes
    name = re.sub(r'\.\d+$', '', name)

    # Remove PMK/PNK suffixes
    name = re.sub(r'[_-]{1,2}[0-9A-Fa-f]{4}$', '', name)

    # Extract alphabetic core
    m = re.search(r'[A-Za-z][A-Za-z0-9_]*', name)
    return m.group(0) if m else name


def build_material_map(old_path: str) -> dict:
    """
    Reads old.i3d and builds:
        core_name → materialIds
    Modernized to use XML parsing instead of regex.
    """
    materials_by_core = {}

    try:
        tree = ET.parse(old_path)
    except Exception as e:
        print(f"[ERROR] Failed to parse old I3D '{old_path}': {e}")
        return materials_by_core

    root = tree.getroot()
    scene = root.find("Scene")
    if scene is None:
        print("[ERROR] old.i3d has no <Scene> section.")
        return materials_by_core

    for shp in scene.iter("Shape"):
        raw_name = shp.attrib.get("name", "").strip()
        mat_ids  = shp.attrib.get("materialIds", "").strip()

        if not raw_name or not mat_ids:
            continue

        core = extract_alpha_core(raw_name)
        materials_by_core[core] = mat_ids

    return materials_by_core


def patch_new_file(new_path: str, out_path: str, materials_by_core: dict):
    """
    Reads new.i3d and rewrites materialIds based on core-name matches.
    Modernized for clarity and safety.
    """
    try:
        tree = ET.parse(new_path)
    except Exception as e:
        print(f"[ERROR] Failed to parse new I3D '{new_path}': {e}")
        return

    root = tree.getroot()
    scene = root.find("Scene")
    if scene is None:
        print("[ERROR] new.i3d has no <Scene> section.")
        return

    patched_count = 0
    skipped_count = 0

    for shp in scene.iter("Shape"):
        raw_name = shp.attrib.get("name", "").strip()
        if not raw_name:
            skipped_count += 1
            continue

        core = extract_alpha_core(raw_name)
        if core in materials_by_core:
            old_mat_ids = materials_by_core[core]
            shp.set("materialIds", old_mat_ids)
            patched_count += 1
        else:
            skipped_count += 1

    # Save patched file
    tree.write(out_path, encoding="utf-8", xml_declaration=True)

    print(f"[INFO] Shapes patched: {patched_count}")
    print(f"[INFO] Shapes skipped: {skipped_count}")
    print(f"[INFO] Output written to: {out_path}")


def run_material_sync():
    """
    Modernized wrapper:
        - Reads old.i3d
        - Reads new.i3d
        - Copies materialIds based on core-name matches
        - Prints summary
    Purpose unchanged.
    """
    print("\n=== MATERIAL SYNC (Modernized) ===")

    if not os.path.isfile(OLD_FILE):
        print(f"[ERROR] Missing old.i3d: {OLD_FILE}")
        return

    if not os.path.isfile(NEW_FILE):
        print(f"[ERROR] Missing new.i3d: {NEW_FILE}")
        return

    print(f"[INFO] Building material map from: {OLD_FILE}")
    materials_by_core = build_material_map(OLD_FILE)
    print(f"[INFO] Found {len(materials_by_core)} core-name mappings.")

    print(f"[INFO] Patching: {NEW_FILE} → {OUT_FILE}")
    patch_new_file(NEW_FILE, OUT_FILE, materials_by_core)

    # Summary of materials referenced
    material_set = set()

    try:
        tree = ET.parse(OUT_FILE)
        root = tree.getroot()
        scene = root.find("Scene")

        if scene is not None:
            for shp in scene.iter("Shape"):
                mat_ids = shp.attrib.get("materialIds", "")
                if mat_ids:
                    for mid in mat_ids.split(","):
                        mid = mid.strip()
                        if mid:
                            material_set.add(mid)
    except Exception as e:
        print(f"[WARN] Failed to summarize patched I3D: {e}")

    print("\nMaterials referenced in patched.i3d:")
    for mid in sorted(material_set, key=lambda x: int(x)):
        print(mid)

    print(f"\nTotal materials: {len(material_set)}\n")

# =============================================================================
# NODE_SYNC (Modernized but same purpose)
# =============================================================================

def run_node_sync():
    """
    Modernized Node Sync:
        - Reads main I3D
        - Reads XML (same directory as I3D)
        - Ensures XML node references match renamed PNK identities
        - Purpose unchanged: synchronize node names between XML and I3D
    """
    print("\n=== NODE SYNC (Modernized) ===")

    global GLOBAL_PNK

    # Load PNK registry fresh
    GLOBAL_PNK = safe_load_registry(GLOBAL_PNK_PATH, "PNKRegistry")
    PNK_REGISTRY = GLOBAL_PNK

    # ---------------------------------------------------------
    # Locate main I3D and XML
    # ---------------------------------------------------------
    main_i3d = find_main_i3d()
    xml_path = main_i3d.replace(".i3d", ".xml")

    if not os.path.isfile(xml_path):
        print(f"[ERROR] XML file not found: {xml_path}")
        return

    # ---------------------------------------------------------
    # Parse I3D
    # ---------------------------------------------------------
    try:
        i3d_tree = ET.parse(main_i3d)
        i3d_root = i3d_tree.getroot()
    except Exception as e:
        print(f"[ERROR] Failed to parse I3D '{main_i3d}': {e}")
        return

    scene = i3d_root.find("Scene")
    if scene is None:
        print("[ERROR] I3D has no <Scene> section.")
        return

    # ---------------------------------------------------------
    # Parse XML
    # ---------------------------------------------------------
    try:
        xml_tree = ET.parse(xml_path)
        xml_root = xml_tree.getroot()
    except Exception as e:
        print(f"[ERROR] Failed to parse XML '{xml_path}': {e}")
        return

    # ---------------------------------------------------------
    # Build I3D node map: core_name → full_name_with_PNK
    # ---------------------------------------------------------
    i3d_node_map = {}

    for shp in scene.iter("Shape"):
        raw_name = shp.attrib.get("name", "").strip()
        if not raw_name:
            continue

        identity_key, core_name = resolve_identity(raw_name, PNK_REGISTRY)

        if identity_key:
            i3d_node_map[core_name] = raw_name
        else:
            # Node has no PNK identity — still map core name
            core = extract_core_name(raw_name)
            i3d_node_map[core] = raw_name

    # ---------------------------------------------------------
    # Sync XML references
    # ---------------------------------------------------------
    updated_count = 0
    skipped_count = 0

    for elem in xml_root.iter():
        # Only sync attributes that reference node names
        for attr_name, attr_val in list(elem.attrib.items()):
            if not isinstance(attr_val, str):
                continue

            raw = attr_val.strip()
            if not raw:
                continue

            core = extract_core_name(raw)

            if core in i3d_node_map:
                new_name = i3d_node_map[core]
                if new_name != raw:
                    elem.set(attr_name, new_name)
                    updated_count += 1
            else:
                skipped_count += 1

    # ---------------------------------------------------------
    # Save updated XML
    # ---------------------------------------------------------
    xml_tree.write(xml_path, encoding="utf-8", xml_declaration=True)

    print(f"[INFO] XML node references updated: {updated_count}")
    print(f"[INFO] XML node references skipped: {skipped_count}")
    print(f"[INFO] Node sync complete: {xml_path}\n")

# =============================================================================
# GLOBAL PFK BUILDERS (GIANTS data + mats)
# =============================================================================

def scan_giants_data_folder():
    global GLOBAL_PFK

    print("\n=== SCAN GIANTS DATA FOLDER (GLOBAL PFK BUILDER) ===")

    data_root = GAME_DATA_ROOT
    if not os.path.isdir(data_root):
        print(f"[ERROR] GAME_DATA_ROOT does not exist: {data_root}")
        return

    # Load existing global registry
    GLOBAL_PFK = safe_load_registry(GLOBAL_PFK_PATH, "PFKRegistry")
    global_pfk = GLOBAL_PFK

    print(f"[INFO] Traversing GIANTS data folder: {data_root}")

    # ---------------------------------------------------------
    # FILTER RULE FOR $data
    # ---------------------------------------------------------
    def data_filter(fname, logical_path):
        lower = fname.lower()
        return (
            lower.endswith((".dds", ".png")) or
            (lower.endswith(".xml") and "/shaders/" in logical_path.lower())
        )

    # ---------------------------------------------------------
    # USE SHARED INGESTION ENGINE
    # ---------------------------------------------------------
    count = walk_and_ingest(
        root=data_root,
        namespace="$data",
        filter_rules=data_filter,
        global_pfk=global_pfk
    )

    # ---------------------------------------------------------
    # SAVE UPDATED GLOBAL REGISTRY
    # ---------------------------------------------------------
    save_yaml(GLOBAL_PFK_PATH, {"PFKRegistry": global_pfk})

    print(f"[INFO] Global PFk updated: {GLOBAL_PFK_PATH}")
    print(f"[INFO] Total files processed: {count}")
    print("[DONE] GIANTS data folder scan complete.\n")

def scan_mats_folder():
    global GLOBAL_PFK

    print("\n=== SCAN CUSTOM MATS FOLDER (GLOBAL PFK BUILDER) ===")

    mats_root = PATHS["global_mats_dir"]
    if not os.path.isdir(mats_root):
        print(f"[ERROR] Mats folder does not exist: {os.path.abspath(mats_root)}")
        return

    # Load existing global registry
    GLOBAL_PFK = safe_load_registry(GLOBAL_PFK_PATH, "PFKRegistry")
    global_pfk = GLOBAL_PFK

    print(f"[INFO] Traversing mats folder: {mats_root}")

    # ---------------------------------------------------------
    # FILTER RULE FOR $mats
    # ---------------------------------------------------------
    def mats_filter(fname, logical_path):
        return fname.lower().endswith((".dds", ".png"))

    # ---------------------------------------------------------
    # USE SHARED INGESTION ENGINE
    # ---------------------------------------------------------
    count = walk_and_ingest(
        root=mats_root,
        namespace="$mats",
        filter_rules=mats_filter,
        global_pfk=global_pfk
    )

    # ---------------------------------------------------------
    # SAVE UPDATED GLOBAL REGISTRY
    # ---------------------------------------------------------
    save_yaml(GLOBAL_PFK_PATH, {"PFKRegistry": global_pfk})

    print(f"[INFO] Mats PFk updated: {GLOBAL_PFK_PATH}")
    print(f"[INFO] Total files processed: {count}")
    print("[DONE] Mats folder scan complete.\n")

# =============================================================================
# GIANTS PMK GLOBAL BUILDER
# =============================================================================

def build_giants_pmks():
    """
    Scan GIANTS $data I3Ds, resolve fileIds to PFks using global PFK,
    build PMKs, and write pmk_giants.yaml (PMKRegistry).
    """
    print("\n=== BUILD GIANTS PMK GLOBAL ===")

    data_root = GAME_DATA_ROOT
    if not os.path.isdir(data_root):
        print(f"[ERROR] GAME_DATA_ROOT does not exist: {data_root}")
        return

    # Load global PFK registry
    global_pfk = safe_load_registry(GLOBAL_PFK_PATH, "PFKRegistry")
    if not global_pfk:
        print(f"[FATAL] Global PFKRegistry missing or empty: {GLOBAL_PFK_PATH}")
        print("[FATAL] Cannot continue GIANTS scan without global PFKs.")
        return

    # Load or create GIANTS PMK registry
    giants_pmk_reg = load_yaml(GIANTS_PMK_PATH)
    if "PMKRegistry" not in giants_pmk_reg:
        giants_pmk_reg["PMKRegistry"] = {}
    giants_pmk = giants_pmk_reg["PMKRegistry"]

    # Collect all GIANTS I3D files
    giants_i3d_files = []
    for root_dir, dirs, files in os.walk(data_root):
        for fname in files:
            if fname.lower().endswith(".i3d"):
                giants_i3d_files.append(f"{root_dir}/{fname}")

    print(f"[INFO] Found {len(giants_i3d_files)} GIANTS I3D file(s).")

    total_materials = 0
    total_pmks = 0

    # -------------------------------------------------------------------------
    # SCAN EACH GIANTS I3D
    # -------------------------------------------------------------------------
    for i3d_path in giants_i3d_files:
        rel_i3d = os.path.relpath(i3d_path, data_root)
        print(f"[INFO] Scanning GIANTS I3D: $data/{rel_i3d}")

        # Parse <Files> section
        file_entries = parse_files_section(i3d_path)
        fileid_to_pfk_local = {}

        # ---------------------------------------------------------------------
        # RESOLVE FILEIDs → PFKs USING SHARED INGESTION ENGINE
        # ---------------------------------------------------------------------
        for file_id, fname in file_entries:

            abs_path = resolve_path(fname)
            lookup_path = abs_path

            # NEW LOGIC: shared ingestion engine
            sha = hash_file(lookup_path)
            if sha is None:
                print(f"[WARN] Cannot hash '{fname}' in $data/{rel_i3d}")
                continue

            pfk = pfk_lookup_or_create(sha, global_pfk)
            if pfk is None:
                print(f"[WARN] No PFk for '{fname}' in $data/{rel_i3d}")
                continue

            fileid_to_pfk_local[file_id] = pfk

        # Safe PFk lookup for PMK builder
        def safe_pfk_lookup(fid):
            return fileid_to_pfk_local.get(fid, "????")

        # ---------------------------------------------------------------------
        # BUILD PMKs FOR THIS I3D
        # ---------------------------------------------------------------------
        tree = ET.parse(i3d_path)
        root = tree.getroot()

        for mat in root.iter("Material"):
            total_materials += 1

            pmk_hash, entry = process_material(mat, safe_pfk_lookup, i3d_path)
            if pmk_hash is None:
                continue

            # Existing GIANTS PMK?
            if pmk_hash in giants_pmk:
                existing_sha = giants_pmk[pmk_hash].get("sha1")
                if existing_sha == entry["sha1"]:
                    paths = giants_pmk[pmk_hash].setdefault("filePaths", [])
                    if i3d_path not in paths:
                        paths.append(i3d_path)

                    print(f"[INFO] GIANTS PMK {pmk_hash} already exists for {entry['materialName']} — added path: {i3d_path}")
                    continue

            # NEW GIANTS PMK
            giants_pmk[pmk_hash] = entry
            total_pmks += 1
            print(f"[INFO] GIANTS PMK {pmk_hash} for material {entry['materialName']}")

    # -------------------------------------------------------------------------
    # SUMMARY
    # -------------------------------------------------------------------------
    print("\n================ GIANTS PMK SUMMARY ================")
    print(f"Total GIANTS materials scanned: {total_materials}")
    print(f"Total GIANTS PMKs added:       {total_pmks}")
    print("====================================================\n")

    # Save GIANTS PMK registry
    save_yaml(GIANTS_PMK_PATH, giants_pmk_reg)
    print(f"[INFO] GIANTS PMK saved: {GIANTS_PMK_PATH}")

# =============================================================================
# SCAN GAME MODS FOLDER (ZIP + FOLDER MODS)
# =============================================================================

import zipfile

def scan_mods_folder():
    """
    Scans the game's mods directory:
        - Folder mods
        - ZIP mods
    Extracts DDS/PNG/XML files and ingests them into GLOBAL_PFK
    using the shared PFK ingestion engine.
    Logical paths use: $mods/<modName>/<internalPath>
    """
    global GLOBAL_PFK

    mods_root = PATHS["mods_root"]
    if not os.path.isdir(mods_root):
        print(f"[ERROR] Mods root does not exist: {mods_root}")
        return

    print("\n=== SCAN GAME MODS FOLDER (GLOBAL PFK BUILDER) ===")
    print(f"[INFO] Scanning mods directory: {mods_root}")

    # Load global registry fresh
    GLOBAL_PFK = safe_load_registry(GLOBAL_PFK_PATH, "PFKRegistry")
    global_pfk = GLOBAL_PFK

    total_files = 0

    # ---------------------------------------------------------
    # Helper: ingest a single file (folder or zip)
    # ---------------------------------------------------------
    def ingest_mod_file(mod_name, internal_path, abs_path):
        nonlocal total_files

        logical_path = f"$mods/{mod_name}/{internal_path}"

        # Only ingest DDS/PNG/XML
        lower = internal_path.lower()
        if not (
            lower.endswith(".dds") or
            lower.endswith(".png") or
            lower.endswith(".xml")
        ):
            return

        pfk = hash_and_ingest(
            abs_path=abs_path,
            logical_path=logical_path,
            namespace="$mods",
            global_pfk=global_pfk
        )

        if pfk is not None:
            total_files += 1

    # ---------------------------------------------------------
    # PASS 1: Folder mods
    # ---------------------------------------------------------
    for entry in os.listdir(mods_root):
        mod_path = os.path.join(mods_root, entry)

        # Skip non-folders
        if not os.path.isdir(mod_path):
            continue

        mod_name = entry
        print(f"[INFO] Folder mod detected: {mod_name}")

        for root_dir, dirs, files in os.walk(mod_path):
            for fname in files:
                abs_path = os.path.join(root_dir, fname)
                internal_path = abs_path[len(mod_path)+1:].replace("\\", "/")
                ingest_mod_file(mod_name, internal_path, abs_path)

    # ---------------------------------------------------------
    # PASS 2: ZIP mods
    # ---------------------------------------------------------
    for entry in os.listdir(mods_root):
        if not entry.lower().endswith(".zip"):
            continue

        zip_path = os.path.join(mods_root, entry)
        mod_name = entry.rsplit(".", 1)[0]

        print(f"[INFO] ZIP mod detected: {entry}")

        try:
            with zipfile.ZipFile(zip_path, "r") as z:
                for internal_path in z.namelist():
                    lower = internal_path.lower()

                    if not (
                        lower.endswith(".dds") or
                        lower.endswith(".png") or
                        lower.endswith(".xml")
                    ):
                        continue

                    # Extract file to memory
                    try:
                        data = z.read(internal_path)
                    except Exception as e:
                        print(f"[WARN] Failed to read '{internal_path}' in {entry}: {e}")
                        continue

                    # Write to temp file for hashing
                    temp_path = os.path.join(PATHS["script_dir"], "_temp_modfile")
                    with open(temp_path, "wb") as f:
                        f.write(data)

                    ingest_mod_file(mod_name, internal_path, temp_path)

        except Exception as e:
            print(f"[ERROR] Failed to open ZIP mod '{entry}': {e}")
            continue

    # ---------------------------------------------------------
    # SAVE UPDATED GLOBAL REGISTRY
    # ---------------------------------------------------------
    save_yaml(GLOBAL_PFK_PATH, {"PFKRegistry": global_pfk})

    print(f"[INFO] Mods PFk updated: {GLOBAL_PFK_PATH}")
    print(f"[INFO] Total mod-origin files processed: {total_files}")
    print("[DONE] Mods folder scan complete.\n")

# =============================================================================
# I3D SUMMARY TOOL
# =============================================================================

def summarize_i3d_human(i3d_path):
    print(f"\n=== I3D SUMMARY (Human View): {i3d_path} ===\n")

    # Load global PFk registry fresh
    global GLOBAL_PFK
    GLOBAL_PFK = safe_load_registry(GLOBAL_PFK_PATH, "PFKRegistry")
    PFK_REGISTRY = GLOBAL_PFK

    tree = ET.parse(i3d_path)
    root = tree.getroot()

    # ------------------------------------------------------------
    # FILES SECTION
    # ------------------------------------------------------------
    print("<Files>")

    file_entries = parse_files_section(i3d_path)

    for file_id, fname in file_entries:
        abs_path = resolve_path(fname)

        # NEW LOGIC: shared ingestion engine for SHA→PFK
        sha = hash_file(abs_path)
        if sha is None:
            pfk = "????"
        else:
            pfk = pfk_lookup_or_create(sha, PFK_REGISTRY)

        print(f"  {file_id} → {pfk}")

    print("</Files>\n")

    # ------------------------------------------------------------
    # MATERIALS SECTION
    # ------------------------------------------------------------
    print("<Materials>")

    for mat in root.iter("Material"):
        mat_name = mat.attrib.get("name", "").strip()
        mat_id   = mat.attrib.get("materialId", "").strip()

        # PMK suffix detection (unchanged)
        pmk = "????"
        if "__" in mat_name:
            suffix = mat_name.split("__")[-1]
            if len(suffix) == 4 and suffix.isalnum():
                pmk = suffix.upper()

        print(f"  {mat_name}, {mat_id}, {pmk}")

    print("</Materials>\n")

    # ------------------------------------------------------------
    # SCENE SECTION
    # ------------------------------------------------------------
    print("<Scene>")

    scene = root.find("Scene")
    if scene is None:
        print("  [ERROR] No <Scene> found.")
        return

    def walk_scene(node, path):
        name = node.attrib.get("name", "")
        mat_ids = node.attrib.get("materialIds", "")

        if mat_ids:
            pmks = []
            for mid in mat_ids.split(","):
                mid = mid.strip()

                # NEW LOGIC: resolve PMK via SHA→PFK→PMK chain
                pmk = "????"
                mat_node = root.find(f".//Material[@id='{mid}']")
                if mat_node is not None:
                    mat_name = mat_node.attrib.get("name", "")
                    if "__" in mat_name:
                        suffix = mat_name.split("__")[-1]
                        if len(suffix) == 4 and suffix.isalnum():
                            pmk = suffix.upper()

                pmks.append(pmk)

            pmk_list = ", ".join(pmks)
            print(f"  {name}, {pmk_list}")
        else:
            print(f"  {name}, ()")

        for i, child in enumerate(list(node)):
            walk_scene(child, path + [i])

    walk_scene(scene, [])

    print("</Scene>\n")

# =============================================================================
# PATH / MATERIAL ID REWRITE TOOLS
# =============================================================================

def rewrite_material_ids(i3d_in: str, i3d_out: str, pmk_registry: dict):
    """
    Modernized materialId rewrite:
        - Reads an I3D file where materialIds may contain PMK suffixes (4 hex digits)
        - Replaces PMK suffixes with actual materialId integers from pmk_registry
        - Writes corrected I3D file
    Purpose unchanged.
    """

    print("\n=== MATERIAL ID REWRITE (Modernized) ===")
    print(f"[INFO] Input:  {i3d_in}")
    print(f"[INFO] Output: {i3d_out}")

    # ---------------------------------------------------------
    # Load and parse input I3D
    # ---------------------------------------------------------
    try:
        tree = ET.parse(i3d_in)
        root = tree.getroot()
    except Exception as e:
        print(f"[ERROR] Failed to parse I3D '{i3d_in}': {e}")
        return

    scene = root.find("Scene")
    if scene is None:
        print("[ERROR] I3D has no <Scene> section.")
        return

    updated_count = 0
    skipped_count = 0

    # ---------------------------------------------------------
    # Process each Shape node
    # ---------------------------------------------------------
    for shp in scene.iter("Shape"):
        raw_ids = shp.attrib.get("materialIds", "").strip()
        if not raw_ids:
            skipped_count += 1
            continue

        parts = [p.strip() for p in raw_ids.split(",") if p.strip()]
        resolved = []

        for p in parts:
            # PMK suffix? (4 hex digits)
            if len(p) == 4 and all(c in "0123456789ABCDEFabcdef" for c in p):
                if p in pmk_registry:
                    resolved.append(str(pmk_registry[p]["materialId"]))
                else:
                    print(f"[WARN] Unknown PMK '{p}' — leaving unchanged.")
                    resolved.append(p)
            else:
                # Already a materialId or something else
                resolved.append(p)

        new_ids = ",".join(resolved)

        if new_ids != raw_ids:
            shp.set("materialIds", new_ids)
            updated_count += 1
        else:
            skipped_count += 1

    # ---------------------------------------------------------
    # Save updated I3D
    # ---------------------------------------------------------
    try:
        tree.write(i3d_out, encoding="utf-8", xml_declaration=True)
    except Exception as e:
        print(f"[ERROR] Failed to write output I3D '{i3d_out}': {e}")
        return

    print(f"[INFO] Shapes updated: {updated_count}")
    print(f"[INFO] Shapes skipped: {skipped_count}")
    print(f"[INFO] Material ID rewrite complete.\n")

def rewrite_i3d_paths(i3d_path):
    """
    Rewrites <Files> entries inside an I3D using canonical PFk paths.
    - $data paths remain $data
    - $mats paths are rewritten to textures/ (GE-friendly cheat)
    - mod-local canonical paths remain unchanged
    Uses the shared PFK ingestion engine for SHA→PFK identity.
    """
    global GLOBAL_PFK

    # Load global PFk registry fresh
    GLOBAL_PFK = safe_load_registry(GLOBAL_PFK_PATH, "PFKRegistry")
    PFK_REGISTRY = GLOBAL_PFK

    # ---------------------------------------------------------
    # Parse I3D
    # ---------------------------------------------------------
    try:
        tree = ET.parse(i3d_path)
    except Exception as e:
        print(f"[ERROR] Failed to parse I3D '{i3d_path}': {e}")
        return

    root = tree.getroot()
    files_node = root.find("Files")

    if files_node is None:
        print(f"[ERROR] I3D has no <Files> section: {i3d_path}")
        return

    # ---------------------------------------------------------
    # Process each <File> entry
    # ---------------------------------------------------------
    for file_node in files_node:
        i3d_files_filename = file_node.attrib.get("filename")

        # Resolve to full filesystem path
        resolved_full_path = resolve_path(i3d_files_filename)
        if resolved_full_path is None:
            print(f"[WARN] Cannot resolve '{i3d_files_filename}' — skipping.")
            continue

        # -----------------------------------------------------
        # NEW LOGIC: use shared ingestion engine for SHA→PFK
        # -----------------------------------------------------
        sha = hash_file(resolved_full_path)
        if sha is None:
            print(f"[WARN] Cannot hash '{resolved_full_path}' — skipping.")
            continue

        pfk_key = pfk_lookup_or_create(sha, PFK_REGISTRY)
        pfk_info = PFK_REGISTRY.get(pfk_key)
        if not pfk_info:
            print(f"[WARN] No PFk entry for SHA {sha} — skipping.")
            continue

        # Canonical PFk path
        canonical_pfks_path = pfk_info.get("files", [None])[0]
        if canonical_pfks_path is None:
            print(f"[WARN] PFk {pfk_key} has no canonical path — skipping.")
            continue

        # -----------------------------------------------------
        # GE compatibility rewrite for $mats → textures/
        # -----------------------------------------------------
        if canonical_pfks_path.startswith("$mats/"):
            i3d_rewrite_path = "textures/" + canonical_pfks_path.split("/", 1)[1]
        else:
            i3d_rewrite_path = canonical_pfks_path

        # Apply rewrite
        file_node.set("filename", i3d_rewrite_path)

    # ---------------------------------------------------------
    # Save updated I3D
    # ---------------------------------------------------------
    tree.write(i3d_path)
    print(f"[OK] Rewrote paths in main I3D: {i3d_path}")

# -------------------------------------------------------------------------
# REPAIR I3D PATHS (STANDALONE TOOL)
# -------------------------------------------------------------------------

def repair_i3d_paths(i3d_path):
    """
    Modernized path repair:
        - Reads <Files> entries inside an I3D
        - Resolves each filename to a real file on disk
        - Computes SHA1
        - Uses shared ingestion engine to resolve PFk identity
        - Rewrites filename to canonical PFk path
        - Preserves GE compatibility ($mats → textures/)
    Purpose unchanged.
    """

    global GLOBAL_PFK

    print(f"\n=== REPAIR I3D PATHS (Modernized): {i3d_path} ===")

    # Load global PFk registry fresh
    GLOBAL_PFK = safe_load_registry(GLOBAL_PFK_PATH, "PFKRegistry")
    PFK_REGISTRY = GLOBAL_PFK

    # ---------------------------------------------------------
    # Parse I3D
    # ---------------------------------------------------------
    try:
        tree = ET.parse(i3d_path)
        root = tree.getroot()
    except Exception as e:
        print(f"[ERROR] Failed to parse I3D '{i3d_path}': {e}")
        return

    files_node = root.find("Files")
    if files_node is None:
        print(f"[ERROR] I3D has no <Files> section: {i3d_path}")
        return

    updated_count = 0
    skipped_count = 0

    # ---------------------------------------------------------
    # Process each <File> entry
    # ---------------------------------------------------------
    for file_node in files_node:
        raw_filename = file_node.attrib.get("filename", "").strip()
        if not raw_filename:
            skipped_count += 1
            continue

        # Resolve to full filesystem path
        resolved_full_path = resolve_path(raw_filename)
        if resolved_full_path is None:
            print(f"[WARN] Cannot resolve '{raw_filename}' — skipping.")
            skipped_count += 1
            continue

        # Compute SHA1
        sha = hash_file(resolved_full_path)
        if sha is None:
            print(f"[WARN] Cannot hash '{resolved_full_path}' — skipping.")
            skipped_count += 1
            continue

        # PFk identity resolution
        pfk_key = pfk_lookup_or_create(sha, PFK_REGISTRY)
        pfk_info = PFK_REGISTRY.get(pfk_key)

        if not pfk_info:
            print(f"[WARN] No PFk entry for SHA {sha} — skipping.")
            skipped_count += 1
            continue

        # Canonical PFk path
        canonical_path = pfk_info.get("files", [None])[0]
        if canonical_path is None:
            print(f"[WARN] PFk {pfk_key} has no canonical path — skipping.")
            skipped_count += 1
            continue

        # GE compatibility rewrite for $mats → textures/
        if canonical_path.startswith("$mats/"):
            new_filename = "textures/" + canonical_path.split("/", 1)[1]
        else:
            new_filename = canonical_path

        # Apply rewrite
        if new_filename != raw_filename:
            file_node.set("filename", new_filename)
            updated_count += 1
        else:
            skipped_count += 1

    # ---------------------------------------------------------
    # Save updated I3D
    # ---------------------------------------------------------
    try:
        tree.write(i3d_path, encoding="utf-8", xml_declaration=True)
    except Exception as e:
        print(f"[ERROR] Failed to write updated I3D '{i3d_path}': {e}")
        return

    print(f"[INFO] Paths updated: {updated_count}")
    print(f"[INFO] Paths skipped: {skipped_count}")
    print(f"[DONE] Path repair complete.\n")

def check_filename_uniqueness():
    """
    Reports filenames that map to multiple PFKs.
    Uses GLOBAL_PFK only.
    Rewritten to use normalized canonical paths and consistent ingestion rules.
    """
    global GLOBAL_PFK

    # Load fresh registry
    GLOBAL_PFK = safe_load_registry(GLOBAL_PFK_PATH, "PFKRegistry")
    PFK_REGISTRY = GLOBAL_PFK

    print("\n=== FILENAME DUPLICATE LOCATION REPORT (PFK-based) ===")

    # filename → { pfk → [paths...] }
    filename_map = {}

    # -------------------------------------------------------------
    # PASS 1: Build filename → PFK mapping
    # -------------------------------------------------------------
    for pfk_key, pfk_info in PFK_REGISTRY.items():
        for p in pfk_info.get("files", []):
            p_clean = p.replace("\\", "/")
            filename = p_clean.rsplit("/", 1)[-1]

            filename_map.setdefault(filename, {})
            filename_map[filename].setdefault(pfk_key, []).append(p_clean)

    # -------------------------------------------------------------
    # PASS 2: Identify collisions
    # -------------------------------------------------------------
    collisions = [
        (filename, pfk_dict)
        for filename, pfk_dict in filename_map.items()
        if len(pfk_dict) > 1
    ]

    print(f"Total filenames with multiple PFKs: {len(collisions)}\n")

    # Sort by severity (most PFKs first)
    collisions.sort(key=lambda x: len(x[1]), reverse=True)

    # -------------------------------------------------------------
    # PASS 3: Print report
    # -------------------------------------------------------------
    for filename, pfk_dict in collisions:
        print(f"{filename} ({len(pfk_dict)} PFKs):")
        for pfk_key, paths in pfk_dict.items():
            print(f"  PFK {pfk_key}:")
            for p in paths:
                print(f"    {p}")
        print()

def report_pathname_uniqueness():
    """
    Checks whether any full canonical pathname maps to multiple PFKs.
    This should never happen because canonical paths must be unique.
    Uses GLOBAL_PFK only.
    Rewritten for consistency with the shared ingestion engine.
    """
    global GLOBAL_PFK

    # Load fresh registry
    GLOBAL_PFK = safe_load_registry(GLOBAL_PFK_PATH, "PFKRegistry")
    PFK_REGISTRY = GLOBAL_PFK

    print("\n=== PATHNAME UNIQUENESS REPORT (PFK-based) ===")

    # path → {pfk1, pfk2, ...}
    pathname_map = {}

    # -------------------------------------------------------------
    # PASS 1: Build path → PFK mapping
    # -------------------------------------------------------------
    for pfk_key, pfk_info in PFK_REGISTRY.items():
        for p in pfk_info.get("files", []):
            p_clean = p.replace("\\", "/")

            if p_clean not in pathname_map:
                pathname_map[p_clean] = set()

            pathname_map[p_clean].add(pfk_key)

    # -------------------------------------------------------------
    # PASS 2: Identify collisions
    # -------------------------------------------------------------
    collisions = [
        (path, pfk_set)
        for path, pfk_set in pathname_map.items()
        if len(pfk_set) > 1
    ]

    print(f"Total pathnames checked: {len(pathname_map)}")
    print(f"Pathnames with multiple PFKs: {len(collisions)}\n")

    # Sort by severity (most PFKs first)
    collisions.sort(key=lambda x: len(x[1]), reverse=True)

    # -------------------------------------------------------------
    # PASS 3: Print report
    # -------------------------------------------------------------
    if collisions:
        print("--- COLLISIONS DETECTED ---")
        for path, pfk_set in collisions:
            print(f"{path}: {pfk_set}")
    else:
        print("All pathnames map to exactly one PFK. No collisions.")

# =============================================================================
# PMK/PNK-BASED RENAMERS
# =============================================================================

def rename_materials_with_pmk():
    print("\n=== MATERIAL RENAME USING PMK SUFFIX ===")

    global GLOBAL_PMK

    # Load PMK registry fresh
    GLOBAL_PMK = safe_load_registry(GLOBAL_PMK_PATH, "PMKRegistry")
    PMK_REGISTRY = GLOBAL_PMK

    main_i3d = find_main_i3d()
    tree = ET.parse(main_i3d)
    root = tree.getroot()

    materials = root.findall(".//Material")

    renamed_count = 0
    skipped_count = 0

    for mat in materials:
        raw_name = mat.get("name", "").strip()
        if not raw_name:
            skipped_count += 1
            continue

        # Resolve identity using modern helper
        identity_key, core_name = resolve_identity(raw_name, PMK_REGISTRY)

        if not identity_key:
            print(f"[WARN] No PMK identity for '{raw_name}'")
            skipped_count += 1
            continue

        # Update registry descriptive name if changed
        update_registry_name_if_changed(
            identity_key,
            core_name,
            PMK_REGISTRY,
            "materialName"
        )

        # Build new deterministic name
        new_name = f"{core_name}__{identity_key}"

        # Apply rename
        mat.set("name", new_name)
        renamed_count += 1

    # Save updated I3D
    tree.write(main_i3d, encoding="utf-8", xml_declaration=True)

    # Save updated PMK registry
    save_yaml(GLOBAL_PMK_PATH, {"PMKRegistry": PMK_REGISTRY})

    print(f"[INFO] Materials renamed: {renamed_count}")
    print(f"[INFO] Materials skipped: {skipped_count}")
    print(f"[INFO] PMK registry updated: {GLOBAL_PMK_PATH}")
    print("[DONE] Material rename complete.\n")

def rename_nodes_with_pnk():
    print("\n=== NODE RENAME USING PNK SUFFIX ===")

    global GLOBAL_PNK

    # Load PNK registry fresh
    GLOBAL_PNK = safe_load_registry(GLOBAL_PNK_PATH, "PNKRegistry")
    PNK_REGISTRY = GLOBAL_PNK

    main_i3d = find_main_i3d()
    tree = ET.parse(main_i3d)
    root = tree.getroot()

    shapes = root.findall(".//Shape")

    renamed_count = 0
    skipped_count = 0

    for shp in shapes:
        raw_name = shp.get("name", "").strip()
        if not raw_name:
            skipped_count += 1
            continue

        # Resolve identity using modern helper
        identity_key, core_name = resolve_identity(raw_name, PNK_REGISTRY)

        if not identity_key:
            print(f"[WARN] No PNK identity for '{raw_name}'")
            skipped_count += 1
            continue

        # Update registry descriptive name if changed
        update_registry_name_if_changed(
            identity_key,
            core_name,
            PNK_REGISTRY,
            "nodeName"
        )

        # Build new deterministic name
        new_name = f"{core_name}_{identity_key}"

        # Apply rename
        shp.set("name", new_name)
        renamed_count += 1

    # Save updated I3D
    tree.write(main_i3d, encoding="utf-8", xml_declaration=True)

    # Save updated PNK registry
    save_yaml(GLOBAL_PNK_PATH, {"PNKRegistry": PNK_REGISTRY})

    print(f"[INFO] Nodes renamed: {renamed_count}")
    print(f"[INFO] Nodes skipped: {skipped_count}")
    print(f"[INFO] PNK registry updated: {GLOBAL_PNK_PATH}")
    print("[DONE] Node rename complete.\n")

# =============================================================================
# MENU / MAIN
# =============================================================================

# -------------------------------------------------------------------------
# MENU OPTION DESCRIPTIONS
# -------------------------------------------------------------------------

# 1. Majik_mapper (FULL I3D)
#    Runs Majik_mapper in full mode. Parses the entire I3D, walks all nodes,
#    generates compact GIANTS-style paths, and rewrites <i3dMappings>.
#    This is the full deterministic mapping pass.

# 2. Majik_mapper (XML-only)
#    Processes only XML references outside <i3dMappings>. Generates mappings
#    for new systems without touching existing ones. No geometry parsing.

# 3. Majik_mapper (XML-remap)
#    Reads your existing <i3dMappings> block and regenerates ONLY those
#    mappings. This is the “I moved stuff in GE — update my mappings” mode.

# 4. Majik_mapper (RAW dump)
#    Dumps every node in DFS order with no grouping, no filtering, and no
#    duplicate detection. Pure forensic I3D tree output.

# 5. Clone Hunter (PFK Builder)
#    Scans all I3Ds, fingerprints every DDS/PNG file, assigns PFK identities,
#    canonicalizes paths, detects duplicates, and updates the PFk registry.

# 6. Build PMKs
#    Generates PMK (material fingerprint) entries for the mod. Requires a
#    canonical PFK registry. PMKs identify materials by content, not name.

# 7. Build PNKs v2
#    Generates PNK identity entries for nodes using the v2 pipeline. This is
#    the modern, stable node-identity system replacing legacy logic.

# 8. Material Sync
#    Syncs material definitions between I3D and XML. Ensures consistent
#    naming, shader usage, texture references, and parameter blocks.

# 9. Node Sync
#    Syncs node names and hierarchy between I3D and XML. Ensures XML
#    references match the actual I3D structure after renaming or refactors.

# 10. Rename Materials Using PMK Suffix
#     Renames materials in the I3D using PMK suffixes (coreName__PMK).
#     Enforces deterministic material identity across the mod.

# 11. Rename Nodes Using PNK Suffix
#     Renames nodes in the I3D using PNK suffixes (coreName_PNK).
#     Enforces deterministic node identity across the mod.

# 12. Mat-Man GIANTS $data chomper (PFK Global Builder)
#     Scans the GIANTS $data folder, fingerprints all DDS/PNG files, and
#     updates the global PFk registry. Detects duplicates and canonical paths.

# 13. Scan Mats Folder (update global PFk)
#     Scans your custom $mats folder, fingerprints files, and updates the
#     global PFk registry. Useful for mod-specific material libraries.

# 14. Build GIANTS PMKs (Global GIANTS Material Fingerprint)
#     Builds PMKs for GIANTS materials using the global PFk registry.
#     Legacy support for GIANTS assets; still useful for reference.

# 15. Summarize I3D (Human View)
#     Prints a human-readable summary of the I3D: materials, textures,
#     PFK identities, and resolved canonical paths. Great for debugging.

# 16. Repair I3D <Files filename="..."> values
#     Rewrites <File filename="..."> entries using canonical PFK paths.
#     Converts $mats → textures/ for Giants Editor compatibility.

# 17. Check dupes by file name
#     Reports duplicate PFk/PNK/PMK entries that share the same filename.

# 18. Check dupes by path
#     Reports duplicate PFk/PNK/PMK entries that share the same canonical path.

# 19. Exit
#     Quit the tool.

def menu():
    while True:
        print("\n=== FS25 Unified Tool ===")
        print("1. Majik_mapper (FULL I3D)")
        print("2. Majik_mapper (XML-only)")
        print("3. Majik_mapper (XML-remap)")
        print("4. Majik_mapper (RAW dump)")
        print("5. Clone Hunter (PFK Builder)")
        print("6. Build PMKs")
        print("7. Build PNKs v2")
        print("8. Material Sync")
        print("9. Node Sync")
        print("10. Rename Materials Using PMK Suffix")
        print("11. Rename Nodes Using PNK Suffix")
        print("12. Mat-Man GIANTS $data chomper (PFK Global Builder)")
        print("13. Scan Mats Folder (update global PFk)")
        print("14. Build GIANTS PMKs (Global GIANTS Material Fingerprint)")
        print("15. Summarize I3D (Human View)")
        print("16. Repair I3D <Files filename=\"...\"> values")
        print("17. Check dupes by file name")
        print("18. Check dupes by path")
        print("19. Exit")

        choice = input("Select option: ").strip()

        try:
            if choice == "1":
                run_majik_mapper_mode("full")
            elif choice == "2":
                run_majik_mapper_mode("xml-only")
            elif choice == "3":
                run_majik_mapper_mode("remap")
            elif choice == "4":
                run_majik_mapper_mode("raw")
            elif choice == "5":
                build_pfks()
            elif choice == "6":
                build_pmks()
            elif choice == "7":
                build_pnks_v2()
            elif choice == "8":
                run_material_sync()
            elif choice == "9":
                run_node_sync()
            elif choice == "10":
                rename_materials_with_pmk()
            elif choice == "11":
                rename_nodes_with_pnk()
            elif choice == "12":
                scan_giants_data_folder()
            elif choice == "13":
                scan_mats_folder()
            elif choice == "14":
                build_giants_pmks()
            elif choice == "15":
                i3d_files = find_i3d_files()
                if not i3d_files:
                    print("[ERROR] No I3D files found.")
                else:
                    summarize_i3d_human(i3d_files[0])
            elif choice == "16":
                print("[INFO] Repairing I3D paths...")
                repair_i3d_paths()
                print("[INFO] I3D path repair complete.")
            elif choice == "17":
                check_filename_uniqueness()
            elif choice == "18":
                report_pathname_uniqueness()
            elif choice == "19":
                break
            else:
                print("Invalid option.")
        except Exception as e:
            print(f"[ERROR] {e}")

if __name__ == "__main__":
    menu()