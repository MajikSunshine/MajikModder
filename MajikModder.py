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
import zipfile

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

def load_yaml(path):
    if not os.path.isfile(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data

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
GAME_MODS_ROOT = "D:/portable/GIANTS Software/My_Games/FarmingSimulator2025/mods"
# PFk lookup table for PMK builder
fileid_to_pfk = {}

# =============================================================================
# SHARED UTILITIES
# =============================================================================

def save_yaml(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, sort_keys=False)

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

def resolve_path(fname):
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

    clean = fname.replace("\\", "/").strip()# Case: broken relative path (contains ../)
    if "../" in fname:
        namespace = f"$broken/{fname}"
        return None, namespace

    # ------------------------------------------------------------
    # Case 1: $data tag
    # ------------------------------------------------------------
    if clean.startswith("$data/"):
        rel = clean[len("$data/"):]
        abs_path = os.path.join(GAME_DATA_ROOT, rel)
        return abs_path, clean

    # ------------------------------------------------------------
    # Case 2: $mods tag
    # ------------------------------------------------------------
    if clean.startswith("$mods/"):
        parts = clean.split("/")
        modname = parts[1]
        internal_path = "/".join(parts[2:])
        abs_path = f"{GAME_MODS_ROOT}/{modname}.zip/{internal_path}"
        return abs_path, clean

    # ------------------------------------------------------------
    # Case 3: $mats tag
    # ------------------------------------------------------------
    if clean.startswith("$mats/"):
        rel = clean[len("$mats/"):]
        abs_path = os.path.join(PATHS["global_mats_dir"], rel)
        return abs_path, clean

    # ------------------------------------------------------------
    # Case 4: $local tag
    # ------------------------------------------------------------
    if clean.startswith("$local/"):
        rel = clean[len("$local/"):]
        abs_path = os.path.join(PATHS["mod_dir"], rel)
        return abs_path, clean

    # ------------------------------------------------------------
    # Case 5: $data path
    # ------------------------------------------------------------
    if clean.startswith(GAME_DATA_ROOT):
        rel = clean[len(GAME_DATA_ROOT):].lstrip("/\\")
        namespace = f"$data/{rel}"
        return clean, namespace

    # ------------------------------------------------------------
    # Case 6: $mats path
    # ------------------------------------------------------------
    if clean.startswith(PATHS["global_mats_dir"]):
        rel = clean[len(PATHS["global_mats_dir"]):].lstrip("/\\")
        namespace = f"$mats/{rel}"
        return clean, namespace

    # ------------------------------------------------------------
    # Case 7: $mods path
    # ------------------------------------------------------------
    if clean.startswith(GAME_MODS_ROOT):
        parts = clean[len(GAME_MODS_ROOT):].strip("/\\").split("/")
        modname = parts[0]
        internal = "/".join(parts[1:])
        namespace = f"$mods/{modname}/{internal}"
        return clean, namespace

    # ------------------------------------------------------------
    # Case 8: $local path
    # ------------------------------------------------------------
    if os.path.isabs(clean):
        rel = os.path.relpath(clean, PATHS["mod_dir"])
        rel = rel.replace("\\", "/")
        namespace = f"$local/{rel}"
        return clean, namespace

    # ------------------------------------------------------------
    # Case 9: catch-all (unknown / unsupported / malformed)
    # ------------------------------------------------------------
    namespace = f"$broken/{clean}"
    return None, namespace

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

    # ------------------------------------------------------------------
    #  Mod file tag: "$mods/"
    # ------------------------------------------------------------------
    if abs_path.startswith("$mods/"):
        pfk = lookup_pfk_by_path(abs_path)
        return abs_path if pfk else None

    # ------------------------------------------------------------------
    #  file extension ".xml"
    # ------------------------------------------------------------------
   
    if abs_path.lower().endswith(".xml"):
        return abs_path if os.path.isfile(abs_path) else None

    stem, ext = os.path.splitext(abs_path)

    png_path = stem + ".png"
    dds_path = stem + ".dds"

    png_size = os.path.getsize(png_path) if os.path.isfile(png_path) else None
    dds_size = os.path.getsize(dds_path) if os.path.isfile(dds_path) else None

    # Force DDS
    if force_dds and dds_size:
        return dds_path

    # DDS wins if PNG missing
    if dds_size and not png_size:
        return dds_path

    # PNG wins if DDS missing
    if png_size and not dds_size:
        return png_path

    # Both exist and match size
    if png_size and dds_size and png_size == dds_size:
        return dds_path

    # Conflict
    if png_size and dds_size and png_size != dds_size:
        if prefer_dds:
            return dds_path
        if prefer_i3d:
            return png_path if ext.lower() == ".png" else dds_path
        return None

    # Nothing found
    return None

def stem(path):
    """Return filename without extension (GIANTS-style)."""
    path = path.replace("\\", "/")
    filename = path.rsplit("/", 1)[-1]
    return filename.split(".", 1)[0].lower()

def lookup_pfk_stem_only(name_or_path):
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

def lookup_pfk_by_path(path):

    for pfk_key, pfk_info in GLOBAL_PFK.items():
        for f in pfk_info.get("files", []):
            if f == logical_path:
                return pfk_key

    return None

def lookup_sha_from_pfk(pfk_key):

    info = GLOBAL_PFK.get(pfk_key)
    if info is None:
        return None

    return info.get("sha1")

def lookup_sha_from_logical_path(logical_path):

    # Find the PFK that contains this logical path
    for pfk_key, pfk_info in GLOBAL_PFK.items():
        if logical_path in pfk_info.get("files", []):
            return pfk_info.get("sha1")

    return None

def lookup_pfk_by_path_no_ext(path):
    clean = path.replace("\\", "/").lower()
    base_path = clean.rsplit(".", 1)[0]

    for PFK_KEY, PFK_INFO in GLOBAL_PFK.items():
        for f in PFK_INFO.get("files", []):
            f_clean = f.replace("\\", "/").lower()
            f_base = f_clean.rsplit(".", 1)[0]

            if f_base == base_path:
                return PFK_KEY

    return None

def lookup_pfk_by_sha(sha1):
    if not isinstance(sha1, str):
        return None

    return next(
        (pfk_key for pfk_key, pfk_info in GLOBAL_PFK.items()
         if pfk_info.get("sha1") == sha1),
        None
    )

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

def resolve_identity(name, registry):
    if registry == "PNK":
        registry = GLOBAL_PNK
    elif registry == "PMK":
        registry = GLOBAL_PMK
    elif registry == "PFK":
        registry = GLOBAL_PFK
    else:
        raise ValueError("Unknown registry type")

    suffix = extract_suffix(name)
    core   = extract_core_name(name)

    # 1. Try suffix match
    if suffix and suffix in registry:
        return suffix, core

    # 2. Try core name match
    for key, info in registry.items():
        if info.get("materialName") == core or info.get("nodeName") == core:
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

def load_pfk_registry():
    global GLOBAL_PFK

    if os.path.isfile(GLOBAL_PFK_PATH):
        GLOBAL_PFK = safe_load_registry(GLOBAL_PFK_PATH, "PFKRegistry")
        return GLOBAL_PFK

    GLOBAL_PFK = {}
    return GLOBAL_PFK

def load_pmk_registry():
    global GLOBAL_PMK

    if os.path.isfile(GLOBAL_PMK_PATH):
        GLOBAL_PMK = safe_load_registry(GLOBAL_PMK_PATH, "PMKRegistry")
        return GLOBAL_PMK

    GLOBAL_PMK = {}
    return GLOBAL_PMK

def load_pnk_registry():
    global GLOBAL_PNK

    if os.path.isfile(GLOBAL_PNK_PATH):
        GLOBAL_PNK = safe_load_registry(GLOBAL_PNK_PATH, "PNKRegistry")
        return GLOBAL_PNK

    GLOBAL_PNK = {}
    return GLOBAL_PNK

if source_path.startswith("$mods/"):
    parts = source_path.split("/")
    modname = parts[1]
    internal_path = "/".join(parts[2:])  # MajikTruck.i3d or prefabs/engine.i3d

    zip_path = f"{GAME_MODS_ROOT}/{modname}.zip"
    zip_file = zipfile.ZipFile(zip_path, "r")

    return zip_file.read(internal_path).decode("utf-8")

def load_i3d_blob(source_path):
    """
    Loads an I3D file from:
        - filesystem (.i3d)
        - zip archive (.zip containing .i3d)
        - namespace: $mods/<modname>/<internal_path>
    Returns:
        i3d_blob (XML text)
    """

    # ------------------------------------------------------------
    # Case 1: $local/<relpath> namespace
    # ------------------------------------------------------------
    if source_path.startswith("$local/"):
        rel = source_path[len("$local/"):]
        abs_path = os.path.join(PATHS["mod_dir"], rel)
        with open(abs_path, "r", encoding="utf-8") as f:
            return f.read()

    # ------------------------------------------------------------
    # Case 4: namespace ($mods/<modname>/<internal_path>)
    # ------------------------------------------------------------
    if source_path.startswith("$mods/"):
        parts = source_path.split("/")
        modname = parts[1]
        internal_path = "/".join(parts[2:])  # MajikTruck.i3d or prefabs/engine.i3d

        zip_path = f"{GAME_MODS_ROOT}/{modname}.zip"
        zip_file = zipfile.ZipFile(zip_path, "r")

        return zip_file.read(internal_path).decode("utf-8")

    # ------------------------------------------------------------
    # Case 1: direct .i3d file on disk
    # ------------------------------------------------------------
    if source_path.lower().endswith(".i3d"):
        with open(source_path, "r", encoding="utf-8") as f:
            return f.read()

    # ------------------------------------------------------------
    # Case 2: .zip archive containing .i3d
    # ------------------------------------------------------------
    if source_path.lower().endswith(".zip"):
        zip_file = zipfile.ZipFile(source_path, "r")

        # Find the first .i3d inside the zip
        for name in zip_file.namelist():
            if name.lower().endswith(".i3d"):
                return zip_file.read(name).decode("utf-8")

        raise ValueError(f"No .i3d found inside zip: {source_path}")

    # ------------------------------------------------------------
    # Unknown format
    # ------------------------------------------------------------
    raise ValueError(f"Unsupported I3D source: {source_path}")

def read_i3d_element(i3d_blob, element_name, path_string=None, record_flag=False):
    """
    Unified I3D reader.
    i3d_blob      → XML text (string)
    element_name  → "Materials", "Files", "Scene", etc.
    path_string   → traversal instructions (optional)
    record_flag   → return raw child-index paths (optional)
    """

    # ------------------------------------------------------------
    # Load XML from string (CORRECT)
    # ------------------------------------------------------------
    root = ET.fromstring(i3d_blob)

    # Extract <i3D name="...">
    i3d_name = root.attrib.get("name", "unknown.i3d")

    # Find the requested element
    element = root.find(element_name)
    if element is None:
        return [], i3d_name

    # ------------------------------------------------------------
    # If no path is given, return the whole element
    # ------------------------------------------------------------
    if path_string is None:
        if record_flag:
            return [{"element": element, "path": []}], i3d_name
        return [element], i3d_name

    # ------------------------------------------------------------
    # Normalize path string
    # ------------------------------------------------------------
    ps = path_string.replace(" ", "")
    recursive = ps.endswith("-r")
    if recursive:
        ps = ps[:-2]

    # Split root prefix
    if ">" in ps:
        _, remainder = ps.split(">", 1)
    else:
        remainder = ps

    # Parse levels
    levels = []
    for part in remainder.split("|"):
        levels.append(part if part == "x" else int(part))

    # ------------------------------------------------------------
    # Traversal engine
    # ------------------------------------------------------------
    results = []
    raw_paths = []

    def collect(node, path):
        results.append(node)
        raw_paths.append(path)
        if recursive:
            for idx, child in enumerate(list(node)):
                collect(child, path + [idx])

    # Start at element
    current = element
    path = []

    # Walk levels
    for lvl in levels:
        children = list(current)

        if lvl == "x":
            # wildcard: expand all children
            for idx, child in enumerate(children):
                collect(child, path + [idx])
            break

        # numeric index
        if lvl >= len(children):
            return [], i3d_name

        current = children[lvl]
        path.append(lvl)

    else:
        # final node reached
        collect(current, path)

    # ------------------------------------------------------------
    # Return results
    # ------------------------------------------------------------
    if record_flag:
        return [{"element": n, "path": p} for n, p in zip(results, raw_paths)], i3d_name

    return results, i3d_name

# =============================================================================
# PFK INGESTION ENGINE (Shared External Functions)
# =============================================================================

# --------------------------------------------------------------
# 3. Sort by authority ($data → $mats → $mods → $local)
# --------------------------------------------------------------
def authority_key(ns):
    if ns.startswith("$data/"):
        return 0
    if ns.startswith("$mats/"):
        return 1
    if ns.startswith("$mods/"):
        return 2
    if ns.startswith("$local/"):
        return 3
    return 4  # unknown / fallback

def pfk_lookup_or_create(sha):
    """
    Given a SHA1, return the correct PFk key.
    Handles collision resolution exactly like your existing logic.
    """
    pfk_is_new = False
    # Existing PFk?
    for pfk, info in GLOBAL_PFK.items():
        if info.get("sha1") == sha:
            return pfk, pfk_is_new
    # New PFk
    pfk_is_new = True
    pfk = sha[:4].upper()
    i = 0
    while pfk in GLOBAL_PFK and GLOBAL_PFK[pfk].get("sha1") != sha:
        i += 1
        if i + 4 > len(sha):
            raise RuntimeError(f"PFK collision resolution failed for SHA {sha}")
        pfk = sha[i:i+4].upper()
    return pfk, pfk_is_new

def pfk_ingest_file(pfk, sha, namespace):
    """
    Ingest a file into the PFK registry.

    RULES (your actual desired behavior):
    ------------------------------------
    • Always keep ALL namespaces ($data, $mats, $mods, $local).
    • $data is highest authority, but does NOT erase anything.
    • $mats is second authority, but does NOT erase anything.
    • $mods is lowest authority.
    • Entries are kept and sorted by authority.
    • Nothing is ever deleted — visibility is the goal.
    """

    # --------------------------------------------------------------
    # 1. Create or fetch the registry entry
    # --------------------------------------------------------------
    entry = GLOBAL_PFK.setdefault(pfk, {"sha1": sha, "source": []})
    # Sanity check
    if entry["sha1"] != sha:
        raise RuntimeError(f"PFK {pfk} has conflicting SHA1 values!")
    source = entry["source"]

    # --------------------------------------------------------------
    # 2. Append if not already present
    # --------------------------------------------------------------
    if namespace not in source:
        source.append(namespace)

    # --------------------------------------------------------------
    # 3. Sort by authority ($data → $mats → $mods → $local)
    # --------------------------------------------------------------
    source.sort(key=authority_key)

def hash_file(abs_path):
    """
    Compute SHA1 for a file. Return None on failure.
    """
    try:
        return sha1_file(abs_path)
    except Exception as e:
        print(f"[WARN] Failed to hash {abs_path}: {e}")
        return None

def hash_and_ingest(abs_path=None, namespace=None, raw_data=None, tag=None):
    """
    Hash a file either from disk (abs_path) or from raw bytes (raw_data),
    then ingest it into the PFK registry.
    """

    # ---------------------------------------------------------
    # 1. Compute SHA1
    # ---------------------------------------------------------
    if raw_data is not None:
        sha = hashlib.sha1(raw_data).hexdigest()
    elif abs_path is not None:
        resolved_path, _ = resolve_path(abs_path)
        abs_path = png_this(resolved_path)
        if abs_path is not None:
            sha = hash_file(abs_path)
            if sha is None:
                return None, None
    else:
        raise RuntimeError("hash_and_ingest() requires either abs_path or raw_data")
    if abs_path is None:
        return None, None

    # ---------------------------------------------------------
    # 2. Lookup or create PFK entry
    # ---------------------------------------------------------
    pfk, pfk_is_new = pfk_lookup_or_create(sha)
    if pfk is None:
        return sha, None

    # ---------------------------------------------------------
    # 3. Ingest logical path using the ingestion engine
    # ---------------------------------------------------------
    pfk_ingest_file(
        pfk=pfk,
        sha=sha,
        namespace=namespace
    )
    return sha, pfk

def iterate_files(root):
    """
    Yield (abs_path, data) for either a directory or a ZIP archive.
    abs_path:
        - real filesystem path for directories
        - fake path under GAME_MODS_ROOT for ZIP archives
    data:
        - None for filesystem files
        - raw bytes for ZIP archive files
    """

    # ---------------------------------------------------------
    # CASE A: Directory
    # ---------------------------------------------------------
    if os.path.isdir(root):
        for root_dir, dirs, files in os.walk(root):
            for fname in files:
                full_path = f"{root_dir}/{fname}"
                yield full_path, None
        return

    # ---------------------------------------------------------
    # CASE B: ZIP archive
    # ---------------------------------------------------------
    if root.lower().endswith(".zip"):
        modname = os.path.basename(root).rsplit(".", 1)[0]

        try:
            with zipfile.ZipFile(root, "r") as z:
                for internal_path in z.namelist():
                    # Fake abs_path so resolve_path Case 7 can parse it
                    fake_abs = f"{GAME_MODS_ROOT}/{modname}/{internal_path}"

                    try:
                        data = z.read(internal_path)
                    except:
                        continue

                    yield fake_abs, data

        except:
            return


def walk_and_ingest(root, filter_rules):
    """
    Unified ingestion for directories and ZIP archives.
    filter_rules: function(fname, namespace) → True/False
    """

    count = 0

    for abs_path, data in iterate_files(root):

        # ---------------------------------------------------------
        # Resolve namespace
        # ---------------------------------------------------------
        clean, namespace = resolve_path(abs_path)

        fname = os.path.basename(clean)

        # ---------------------------------------------------------
        # Apply filter
        # ---------------------------------------------------------
        if not filter_rules(fname, namespace):
            continue

        # ---------------------------------------------------------
        # Compute SHA
        # ---------------------------------------------------------

        if data is not None:
            try:
                sha = hashlib.sha1(data).hexdigest()
            except Exception as e:
                print(f"[WARN] SHA computation failed for ZIP entry: {clean} ({e})")
                continue
        else:
            try:
                with open(clean, "rb") as f:
                    sha = hashlib.sha1(f.read()).hexdigest()
            except Exception as e:
                print(f"[WARN] Failed to read file for SHA: {clean} ({e})")
                continue

        # ---------------------------------------------------------
        # Lookup or create PFK
        # ---------------------------------------------------------
        pfk, pfk_is_new = pfk_lookup_or_create(sha, global_pfk)

        # ---------------------------------------------------------
        # Ingest file
        # ---------------------------------------------------------
        pfk_ingest_file(pfk, sha, namespace)

        count += 1
        if count % 2000 == 0:
            print(f"[INFO] Processed {count} files...")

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

def pfk_lookup(file_id):
    if file_id not in fileid_to_pfk:
        raise KeyError(f"Unknown fileId {file_id} in PMK builder")
    return fileid_to_pfk[file_id]

def build_pfks():
    global fileid_to_pfk
    global GLOBAL_PFK
    global LOCAL_PFK
    # LOCAL PFk is always fresh
    LOCAL_PFK = {}
    # PFk lookup table for PMK builder
    fileid_to_pfk = {}
    # Track whether we changed the global registry this run
    global_modified = False
    # Duplicate-hunter tables
    dupe_table = {}
    broken_files = []
    i3d_files = find_i3d_files()
    print(f"[INFO] Found {len(i3d_files)} I3D file(s) to scan.")

    # -------------------------------------------------------------------------
    # SCAN ALL I3Ds
    # -------------------------------------------------------------------------
    for i3d_path in i3d_files:
        i3d_blob = load_i3d_blob(i3d_path)
        records, i3d_name = read_i3d_element(
            i3d_blob,
            element_name="Files",
            path_string="0>x",
            record_flag=True
        )
        for rec in records:
            node = rec["node"]
            file_id = node.attrib.get("id", "").strip()
            fname   = node.attrib.get("filename", "").strip()

            # ------------------------------------------------------------
            # MALFORMED ENTRY
            # ------------------------------------------------------------
            if not file_id or not fname:
                print("************************************************************")
                print("***   ⚠️  MALFORMED <File> ENTRY — ACTION REQUIRED        ⚠️   ***")
                print("************************************************************")
                print(f"In I3D: {rel_i3d}")
                print("Missing 'id' or 'filename'. Cannot continue.")
                print("************************************************************")

                if global_modified:
                    save_yaml(GLOBAL_PFK_PATH, {"PFKRegistry": GLOBAL_PFK})
                return

            # ------------------------------------------------------------
            # RESOLVE PATH → (abs_path, namespace, real_filename)
            # ------------------------------------------------------------
            abs_path, namespace = resolve_path(fname)
            if namespace.startswith("$broken/"):
                broken_files.append({
                    "fileId": file_id,
                    "filename": fname,
                    "i3d": rel_i3d,
                    "path": "<broken relative path>"
                })
                print(f"[WARN] Broken relative path '{fname}' in I3D: {rel_i3d}")
                continue

            # ------------------------------------------------------------
            # 1. Namespace lookup for $mods, $data, $mats
            # ------------------------------------------------------------
            ns_root = namespace.split("/", 1)[0]

            if ns_root in ("$mods", "$data", "$mats"):
                pfk = None
                sha = None

                for key, info in GLOBAL_PFK.items():
                    if namespace in info.get("files", []):
                        pfk = key
                        sha = info.get("sha1")
                        break

                if pfk is None:
                    broken_files.append({
                        "fileId": file_id,
                        "filename": fname,
                        "i3d": rel_i3d,
                        "path": "<does not resolve to file>"
                    })
                    print(f"[WARN] {ns_root} entry '{fname}' not found in GLOBAL_PFK")
                    continue

                # Mirror PFk identity into LOCAL_PFK
                local_entry = LOCAL_PFK.setdefault(pfk, {"sha1": sha, "files": []})
                if namespace not in local_entry["files"]:
                    local_entry["files"].append(namespace)

                fileid_to_pfk[file_id] = pfk
                continue

            # ------------------------------------------------------------
            # 2. BROKEN FILE — cannot resolve
            # ------------------------------------------------------------
            if namespace == "<broken>" or abs_path is None:
                broken_files.append({
                    "fileId": file_id,
                    "filename": fname,
                    "i3d": rel_i3d,
                    "path": abs_path
                })
                print(f"[WARN] Broken file entry: '{fname}'")
                continue

            # ------------------------------------------------------------
            # 3. REAL FILE ($local or $data)
            # ------------------------------------------------------------
            mat_path = png_this(abs_path)
            if mat_path is None:
                broken_files.append({
                    "fileId": file_id,
                    "filename": fname,
                    "i3d": rel_i3d,
                    "path": abs_path
                })
                print(f"[WARN] No PNG/DDS/XML found for '{fname}'")
                continue

            # ------------------------------------------------------------
            # INGEST REAL FILE FIRST
            # ------------------------------------------------------------
            sha, pfk = hash_and_ingest(
                abs_path=mat_path,
                logical_path=fname,
                namespace=namespace
            )
            if pfk is None:
                print(f"[ERROR] Failed to ingest '{fname}'")
                continue

            # ------------------------------------------------------------
            # DUPLICATE DETECTION (correct place)
            # ------------------------------------------------------------
            if sha in dupe_table:
                dupe_table[sha].append({
                    "fileId": file_id,
                    "filename": fname,
                    "i3d": rel_i3d,
                    "path": mat_path
                })
                print(f"[WARN] Duplicate detected: '{fname}' (fileId {file_id})")
            else:
                dupe_table[sha] = [{
                    "fileId": file_id,
                    "filename": fname,
                    "i3d": rel_i3d,
                    "path": mat_path
                }]
            global_modified = True

            # ------------------------------------------------------------
            # LOCAL PFk ingestion
            # ------------------------------------------------------------
            local_entry = LOCAL_PFK.setdefault(pfk, {"sha1": sha, "files": []})
            if mat_path not in local_entry["files"]:
                local_entry["files"].append(mat_path)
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
    # MERGE LOCAL PFk INTO GLOBAL (ALWAYS MERGE VALID ENTRIES)
    # -------------------------------------------------------------------------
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

    # -------------------------------------------------------------------------
    # MERGE DUPLICATE filename= ENTRIES (THESE ARE VALID PATHS)
    # -------------------------------------------------------------------------
    for sha, records in dupe_table.items():
        if sha in GLOBAL_PFK:
            g_files = GLOBAL_PFK[sha].setdefault("files", [])
            for r in records:
                path = r["path"]
                if path not in g_files:
                    g_files.append(path)
                    global_modified = True

    # -------------------------------------------------------------------------
    # HANDLE DUPLICATES
    # -------------------------------------------------------------------------
    fatal_error = False
    if has_dupes:
        fatal_error = True
        print("************************************************************")
        print("***   ⚠️  CRITICAL DUPLICATE TEXTURES — ACTION REQUIRED  ⚠️   ***")
        print("************************************************************")
        print("These files are BIT-IDENTICAL.")
        print("This WILL corrupt PFk/PMK generation.")
        print("Resolve these duplicates BEFORE running PMK.")
        print("************************************************************")

    # -------------------------------------------------------------------------
    # BROKEN FILE PATHS FOUND
    # -------------------------------------------------------------------------
    if broken_files:
        fatal_error = True
        print("\n[ERROR] Broken file entries detected:")
        for b in broken_files:
            print(f"  fileId {b['fileId']} → '{b['filename']}' → {b['path']}")

    # -------------------------------------------------------------------------
    # FATAL VALIDATION EXIT
    # -------------------------------------------------------------------------
    if fatal_error:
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

def get_i3d_origin(i3d_path):
    p = i3d_path.replace("\\", "/").lower()

    data_root = GAME_DATA_ROOT.replace("\\", "/").lower()
    mods_root = GAME_MODS_ROOT.replace("\\", "/").lower()
    mats_root = mats.replace("\\", "/").lower()

    # 1. GIANTS base-game data
    if p.startswith(data_root):
        return "$data"

    # 2. Your own canonical mats directory
    if p.startswith(mats_root):
        return "$mats"

    # 3. Game mods directory → $mods/<modname>
    if p.startswith(mods_root):
        parts = p[len(mods_root):].strip("/").split("/")
        if parts:
            modname = parts[0]
            return f"$mods/{modname}"
        return "$mods/unknown"

    # 4. Everything else
    return "$external"

def build_pmk_identity(material_element, pfk_lookup_func):
    identity = {"parameters": {}}  # always present
    # Material tag parameters (XMK parameters)
    for attr, val in material_element.attrib.items():
        if attr in ("materialId", "name"):
            continue
        if attr == "customShaderId":
            identity["shader"] = pfk_lookup_func(val)
            continue
        identity["parameters"][attr] = normalize_value(val)

    # Child tags: textures + CustomParameter tags
    for child in material_element:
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
            return sha, pmk, False
        print(f"[PMK] COLLISION: PMK {pmk} already used by SHA {existing_sha}")
        i += 1
        if i + 4 > len(sha):
            raise RuntimeError(f"PMK collision resolution failed for SHA {sha}")
        pmk = sha[i:i+4].upper()
        print(f"[PMK] Trying next window → PMK={pmk}")
    print(f"[PMK] NEW PMK GENERATED → {pmk}")
    return sha, pmk, True

def build_pmk_entry(material_element, identity_blob, pmk, sha, namespace):
    return {
        "materialName": material_element.attrib.get("name", "UNKNOWN"),
        "sha1": sha,
        "source": namespace,
        "shader": identity_blob.get("shader"),
        "textures": identity_blob.get("textures"),
        "parameters": identity_blob.get("parameters")
    }

def process_material(material_element, pfk_lookup_func, namespace):
    identity = build_pmk_identity(material_element, pfk_lookup_func)
    # Abort if ANY texture PFk is missing
    if "textures" in identity:
        for slot, pfk in identity["textures"].items():
            if pfk.startswith("????"):
                print(f"[ERROR] PMK aborted: missing PFk for texture slot '{slot}' in material '{material_element.attrib.get('name')}'")
                return None, None
    # Abort if shader PFk is missing
    if identity.get("shader", "").startswith("????"):
        print(f"[ERROR] PMK aborted: missing shader PFk in material '{material_element.attrib.get('name')}'")
        return None, None
    serialized = json.dumps(identity, sort_keys=True)
    sha, pmk, is_new = hash_pmk(identity)
    if not is_new:
        # Existing PMK → reuse global entry
        entry = GLOBAL_PMK[pmk]
        # Ensure source is a list
        if isinstance(entry["source"], str):
            entry["source"] = [entry["source"]]
        # Append namespace if new
        if namespace not in entry["source"]:
            entry["source"].append(namespace)
            entry["source"].sort(key=authority_key)
        return pmk, is_new

    entry = build_pmk_entry(
        material_element,
        identity,
        pmk,
        sha,
        namespace
    )
    GLOBAL_PMK[pmk] = entry
    return pmk, is_new

def build_pmks():
    global GLOBAL_PMK
    global LOCAL_PMK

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
    total_materials = 0
    for i3d_path in i3d_files:
        i3d_path, namespace = resolve_path(i3d_path)
        i3d_blob = load_i3d_blob(i3d_path)
        records, i3d_name = read_i3d_element(
            i3d_blob,
            element_name="Materials",
            path_string="0>x"
        )

        for rec in records:
            material = rec["element"]
            if material.tag != "Material":
                continue
            total_materials += 1
            pmk, entry = process_material(material, pfk_lookup, namespace)
            if pmk is None:
                continue
            # This run only
            pmk_registry[pmk] = entry
            # Local PMK (fresh)
            LOCAL_PMK[pmk] = entry

            print(f"[INFO] PMK {pmk} for material {entry['materialName']}")

    # ---------------------------------------------------------
    # SUMMARY
    # ---------------------------------------------------------
    print("\n================ PMK SUMMARY ================")

    print(f"Total materials processed: {total_materials}")
    print(f"Total PMKs generated:      {len(pmk_registry)}")
    # ---------------------------------------------------------
    # SAVE REGISTRIES
    # ---------------------------------------------------------
    save_yaml(GLOBAL_PMK_PATH, {"PMKRegistry": GLOBAL_PMK})
    print(f"[INFO] Global PMK saved: {GLOBAL_PMK_PATH}")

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
    if duplicate_pmk:
        print("\n************************************************************")
        print("***   ⚠️  CRITICAL PMK DUPLICATES — ACTION REQUIRED  ⚠️   ***")
        print("************************************************************")
        if duplicate_pmk:
            print("\nDuplicate PMK hashes detected:")
            for pmk in duplicate_pmk:
                print(f"PMK {pmk} appears more than once.")
        print("\nPMK generation aborted. Fix these issues and rerun.")
        print("************************************************************\n")
        return

    # ---------------------------------------------------------
    # NO DUPES , SAVE LOCAL REGISTRIES
    # ---------------------------------------------------------
    save_yaml(LOCAL_PMK_PATH, {"PMKRegistry": LOCAL_PMK})
    print(f"[INFO] Local PMK saved:  {LOCAL_PMK_PATH}")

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

    main_i3d_dir = PATHS["main_i3d_dir"]
    i3d_files = glob.glob(os.path.join(main_i3d_dir, "*.i3d"))
    if not i3d_files:
        print("[ERROR] No main I3D found.")
        return
    i3d_path = i3d_files[0]
    namespace = "$data"

    # -------------------------------------------------------------------------
    # Pass 1: collect all nodes with their paths (centralized traversal)
    # -------------------------------------------------------------------------
    i3d_blob, namespace, i3d_name = load_i3d(i3d_path, namespace)
    records = read_i3d_element(
        i3d_blob,
        namespace,
        i3d_name,
        element_name="Scene",
        path_string="0>x-r",    # all children + recursive
        record_flag=True        # return node + raw path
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
        for pnk_key, entry in GLOBAL_PNK.items():
            if entry.get("name") == name and entry.get("path") == path_str:
                existing_pnk = pnk_key
                break
        if existing_pnk:
            pnk = existing_pnk
            id40 = GLOBAL_PNK[pnk]["id"]
        else:
            id40 = secrets.token_hex(20).upper()   # permanent 160-bit ID
            pnk = id40[:4]                         # short label
            i = 0
            while pnk in GLOBAL_PNK:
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
        GLOBAL_PNK[pnk] = entry
        LOCAL_PNK[pnk] = entry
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
        entry = GLOBAL_PNK[this_pnk]
        entry["parent"] = parent_pnk
        entry["children"] = children_pnks
        LOCAL_PNK[this_pnk]["parent"]   = parent_pnk
        LOCAL_PNK[this_pnk]["children"] = children_pnks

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
        identity_key, core_name = resolve_identity(raw_name, "PNK")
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
    print(f"[INFO] Traversing GIANTS data folder: {data_root}")

    # ---------------------------------------------------------
    # FILTER RULE FOR $data
    # ---------------------------------------------------------
    def data_filter(fname, namespace):
        lower = fname.lower()
        return (
            lower.endswith((".dds", ".png")) or
            (lower.endswith(".xml") and namespace.lower().startswith("$data/shaders/"))
        )

    # ---------------------------------------------------------
    # USE SHARED INGESTION ENGINE
    # ---------------------------------------------------------
    count = walk_and_ingest(
        root=data_root,
        filter_rules=data_filter
    )

    # ---------------------------------------------------------
    # SAVE UPDATED GLOBAL REGISTRY
    # ---------------------------------------------------------
    save_yaml(GLOBAL_PFK_PATH, {"PFKRegistry": GLOBAL_PFK})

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
    print(f"[INFO] Traversing mats folder: {mats_root}")

    # ---------------------------------------------------------
    # FILTER RULE FOR $mats
    # ---------------------------------------------------------
    def mats_filter(fname, namespace):
        return fname.lower().endswith((".dds", ".png"))

    # ---------------------------------------------------------
    # USE SHARED INGESTION ENGINE
    # ---------------------------------------------------------
    count = walk_and_ingest(
        root=mats_root,
        filter_rules=mats_filter
    )

    # ---------------------------------------------------------
    # SAVE UPDATED GLOBAL REGISTRY
    # ---------------------------------------------------------
    save_yaml(GLOBAL_PFK_PATH, {"PFKRegistry": GLOBAL_PFK})

    print(f"[INFO] Mats PFk updated: {GLOBAL_PFK_PATH}")
    print(f"[INFO] Total files processed: {count}")
    print("[DONE] Mats folder scan complete.\n")

# =============================================================================
# GIANTS PMK GLOBAL BUILDER
# =============================================================================
def build_giants_pmks():
    global GIANTS_PMK
    global GLOBAL_PFK

    print("\n=== BUILD GIANTS PMK GLOBAL ===")

    if not os.path.isdir(GAME_DATA_ROOT):
        print(f"[ERROR] GAME_DATA_ROOT does not exist: {GAME_DATA_ROOT}")
        return

    if not GLOBAL_PFK:
        print(f"[FATAL] Global PFKRegistry missing or empty: {GLOBAL_PFK_PATH}")
        print("[FATAL] Cannot continue GIANTS scan without global PFKs.")
        return

    total_materials = 0
    total_pmks = 0
    new_pmks = 0
    total_material_files = 0
    resolved_material_files = 0
    unresolved_material_files = 0
    new_pfks = 0
    reused_pfks = 0

    # ---------------------------------------------------------
    # STREAM ALL GIANTS I3Ds
    # ---------------------------------------------------------
    for root_dir, dirs, files in os.walk(GAME_DATA_ROOT):
        for fname in files:
            if not fname.lower().endswith(".i3d"):
                continue

            raw_path = f"{root_dir}/{fname}"
            i3d_path, namespace = resolve_path(raw_path)

            print(f"[INFO] Scanning GIANTS I3D: {namespace}")

            # Load I3D blob
            i3d_blob = load_i3d_blob(i3d_path)

            # ---------------------------------------------------------
            # READ <Files> AND BUILD LOCAL fileId → PFk LOOKUP
            # ---------------------------------------------------------
            file_nodes, _ = read_i3d_element(
                i3d_blob,
                element_name="Files",
                path_string="x"
            )

            fileid_to_pfk_local = {}

            for file_node in file_nodes:
                total_material_files += 1
                file_id = file_node.attrib.get("fileId")
                filename = file_node.attrib.get("filename")
                file_abs_path, file_namespace = resolve_path(os.path.join(os.path.dirname(i3d_path), filename))
                file_abs_path = png_this(file_abs_path)
                if file_abs_path is None:
                    unresolved_material_files += 1
                    print(f"[ERROR] Cannot resolve path for '{filename}'")
                    pfk = f"????:{filename}"
                else:
                    resolved_material_files += 1
                    sha = hash_file(file_abs_path)
                    pfk, pfk_is_new = pfk_lookup_or_create(sha)
                    if pfk:
                        if pfk_is_new:
                            new_pfks += 1
                            print(f"[INFO] New PFK discovered for '{filename}' (sha={sha})")
                            pfk_ingest_file(pfk, sha, file_namespace)
                        else:
                            reused_pfks += 1
                fileid_to_pfk_local[file_id] = pfk

            def local_pfk_lookup(fid):
                return fileid_to_pfk_local.get(fid, "????")

            # ---------------------------------------------------------
            # READ <Materials> AND PROCESS EACH <Material>
            # ---------------------------------------------------------
            records, i3d_name = read_i3d_element(
                i3d_blob,
                element_name="Materials",
                path_string=None
            )

            for material in records:
                if material.tag != "Material":
                    continue

                total_materials += 1

                pmk, is_new = process_material(material, local_pfk_lookup, namespace)
                if pmk is None:
                    continue

                # Count every successful PMK
                total_pmks += 1

                # Count only new PMKs
                if is_new:
                    new_pmks += 1

                print(f"[INFO] GIANTS PMK {pmk} for material {material.attrib.get('name')}")

    # ---------------------------------------------------------
    # SUMMARY
    # ---------------------------------------------------------
    print("\n================ GIANTS PMK SUMMARY ================")
    print(f"Total GIANTS materials scanned: {total_materials}")
    print(f"Total GIANTS PMKs processed:    {total_pmks}")
    print(f"Total GIANTS PMKs added:        {new_pmks}")
    print(f"Total material files referenced:   {total_material_files}")
    print(f"Total material files resolved:     {resolved_material_files}")
    print(f"Total material files unresolved:   {unresolved_material_files}")
    print(f"Total PFKs created:                {new_pfks}")
    print(f"Total PFKs reused:                 {reused_pfks}")
    print("====================================================\n")

    save_yaml(GIANTS_PMK_PATH, {"PMKRegistry": GIANTS_PMK})
    print(f"[INFO] GIANTS PMK saved: {GIANTS_PMK_PATH}")
    save_yaml(GLOBAL_PFK_PATH, {"PFKRegistry": GLOBAL_PFK})
    print(f"[INFO] GLOBAL PFK saved: {GLOBAL_PFK_PATH}")

# =============================================================================
# SCAN GAME MODS FOLDER (ZIP + FOLDER MODS)
# =============================================================================

def scan_mods_folder():
    """
    Scans the game's mods directory:
        - Folder mods
        - ZIP mods
    Uses unified walk_and_ingest() which handles both cases.
    """

    global GLOBAL_PFK
    mods_root = GAME_MODS_ROOT

    if not os.path.isdir(mods_root):
        print(f"[ERROR] Mods root does not exist: {mods_root}")
        return

    print("\n=== SCAN GAME MODS FOLDER (GLOBAL PFK BUILDER) ===")
    print(f"[INFO] Scanning mods directory: {mods_root}")

    # ---------------------------------------------------------
    # Filter: only ingest DDS/PNG
    # ---------------------------------------------------------
    def mods_filter(fname, namespace):
        lower = fname.lower()
        return lower.endswith(".dds") or lower.endswith(".png")

    total_files = 0

    # ---------------------------------------------------------
    # Unified ingestion: folders + ZIPs
    # ---------------------------------------------------------
    for entry in os.listdir(mods_root):
        root = os.path.join(mods_root, entry)
        print(f"[INFO] Processing mod entry: {entry}")
        total_files += walk_and_ingest(root, mods_filter)

    # ---------------------------------------------------------
    # SAVE UPDATED GLOBAL REGISTRY
    # ---------------------------------------------------------
    save_yaml(GLOBAL_PFK_PATH, {"PFKRegistry": GLOBAL_PFK})

    print(f"[INFO] Mods PFK updated: {GLOBAL_PFK_PATH}")
    print(f"[INFO] Total mod-origin files processed: {total_files}")
    print("[DONE] Mods folder scan complete.\n")

# =============================================================================
# I3D SUMMARY TOOL
# =============================================================================

def summarize_i3d_human(i3d_path):
    global GLOBAL_PFK
    # NEW: print list of all I3D files first
    all_i3ds = find_i3d_files()
    print("\n=== I3D FILES FOUND ===")
    if not all_i3ds:
        print("  [NONE FOUND]")
        print("=======================\n")
        return
    else:
        for f in all_i3ds:
            print(f"  {f}")
    print("=======================\n")
    print(f"\n=== SUMMARY FOR MAIN I3D: {i3d_path} ===\n")
    tree = ET.parse(i3d_path)
    root = tree.getroot()

    # ------------------------------------------------------------
    # FILES SECTION
    # ------------------------------------------------------------
    print("<Files>")
    file_entries = parse_files_section(i3d_path)
    for file_id, fname in file_entries:
        # NEW LOGIC: shared ingestion engine for SHA→PFK
        abs_path, sha, pfk = png_this(resolve_path(fname))
        if pfk is None:
            pfk = "????"
            pfk, pfk_is_new = pfk_lookup_or_create(sha)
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
    global GLOBAL_PMK
    global GLOBAL_PNK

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
        pfk_key, pfk_is_new = pfk_lookup_or_create(sha)
        pfk_info = GLOBAL_PFK.get(pfk_key)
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
    print(f"\n=== REPAIR I3D PATHS (Modernized): {i3d_path} ===")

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
        pfk_key, pfk_is_new = pfk_lookup_or_create(sha)
        pfk_info = GLOBAL_PFK.get(pfk_key)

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
    print("\n=== FILENAME DUPLICATE LOCATION REPORT (PFK-based) ===")
    # filename → { pfk → [paths...] }
    filename_map = {}

    # -------------------------------------------------------------
    # PASS 1: Build filename → PFK mapping
    # -------------------------------------------------------------
    for pfk_key, pfk_info in GLOBAL_PFK.items():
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
    print("\n=== PATHNAME UNIQUENESS REPORT (PFK-based) ===")
    # path → {pfk1, pfk2, ...}
    pathname_map = {}

    # -------------------------------------------------------------
    # PASS 1: Build path → PFK mapping
    # -------------------------------------------------------------
    for pfk_key, pfk_info in GLOBAL_PFK.items():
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
        identity_key, core_name = resolve_identity(raw_name, "PMK")
        if not identity_key:
            print(f"[WARN] No PMK identity for '{raw_name}'")
            skipped_count += 1
            continue
        # Update registry descriptive name if changed
        update_registry_name_if_changed(
            identity_key,
            core_name,
            GLOBAL_PMK,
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
    save_yaml(GLOBAL_PMK_PATH, {"PMKRegistry": GLOBAL_PMK})

    print(f"[INFO] Materials renamed: {renamed_count}")
    print(f"[INFO] Materials skipped: {skipped_count}")
    print(f"[INFO] PMK registry updated: {GLOBAL_PMK_PATH}")
    print("[DONE] Material rename complete.\n")

def rename_nodes_with_pnk():
    print("\n=== NODE RENAME USING PNK SUFFIX ===")
    global GLOBAL_PNK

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
        identity_key, core_name = resolve_identity(raw_name, "PNK")
        if not identity_key:
            print(f"[WARN] No PNK identity for '{raw_name}'")
            skipped_count += 1
            continue
        # Update registry descriptive name if changed
        update_registry_name_if_changed(
            identity_key,
            core_name,
            GLOBAL_PNK,
            "nodeName"
        )
        # Build new deterministic name
        new_name = f"{core_name}_{identity_key}"
        # Apply rename
        shp.set("name", new_name)
        renamed_count += 1
    # Save updated I3D
    tree.write(main_i3d, encoding="utf-8", xml_declaration=True)

    save_yaml(GLOBAL_PNK_PATH, {"PNKRegistry": GLOBAL_PNK})

    print(f"[INFO] Nodes renamed: {renamed_count}")
    print(f"[INFO] Nodes skipped: {skipped_count}")
    print(f"[INFO] PNK registry updated: {GLOBAL_PNK_PATH}")
    print("[DONE] Node rename complete.\n")

def build_shapes_from_pnk():
    """
    Build missing <Shape> elements in the main I3D from PNKRegistry entries.

    For each PNK key:
        - If a Shape with matching core name already exists, skip.
        - Otherwise, create a new Shape:
            name = "<coreName>_<PNK>"
            geometryId/materialIds/transform if present in registry.
    """
    global GLOBAL_PNK

    print("\n=== PNK → I3D SHAPE BUILDER ===")
    main_i3d = find_main_i3d()
    try:
        tree = ET.parse(main_i3d)
        root = tree.getroot()
    except Exception as e:
        print(f"[ERROR] Failed to parse I3D '{main_i3d}': {e}")
        return
    scene = root.find("Scene")
    if scene is None:
        print("[ERROR] I3D has no <Scene> section.")
        return
    # Build existing core-name map from current Shapes
    existing_core_names = set()
    for shp in scene.iter("Shape"):
        raw_name = shp.attrib.get("name", "").strip()
        if not raw_name:
            continue
        core = extract_core_name(raw_name)
        existing_core_names.add(core)
    created_count = 0
    skipped_count = 0
    # Create missing Shapes from PNK registry
    for pnk_key, info in GLOBAL_PNK.items():
        core_name = info.get("nodeName", "").strip()
        if not core_name:
            skipped_count += 1
            continue
        if core_name in existing_core_names:
            skipped_count += 1
            continue
        new_name = f"{core_name}_{pnk_key}"
        shape_elem = ET.Element("Shape")
        shape_elem.set("name", new_name)
        # Optional attributes from registry
        geometry_id = info.get("geometryId")
        if geometry_id is not None:
            shape_elem.set("geometryId", str(geometry_id))
        material_ids = info.get("materialIds")
        if material_ids:
            shape_elem.set("materialIds", material_ids)
        translation = info.get("translation")
        if translation:
            shape_elem.set("translation", translation)
        rotation = info.get("rotation")
        if rotation:
            shape_elem.set("rotation", rotation)
        scale = info.get("scale")
        if scale:
            shape_elem.set("scale", scale)
        scene.append(shape_elem)
        created_count += 1
        existing_core_names.add(core_name)
    try:
        tree.write(main_i3d, encoding="utf-8", xml_declaration=True)
    except Exception as e:
        print(f"[ERROR] Failed to write updated I3D '{main_i3d}': {e}")
        return

    print(f"[INFO] Shapes created from PNK: {created_count}")
    print(f"[INFO] PNK entries skipped:    {skipped_count}")
    print(f"[DONE] PNK → I3D shape build complete.\n")

def write_i3d_header(i3d_name: str):
    """
    Creates the <i3D> root and the <Asset> block.
    Returns the root element so other block writers can attach to it.
    """

    root = ET.Element("i3D")
    root.set("name", i3d_name)
    root.set("version", "1.6")
    root.set("xmlns:xsi", "http://www.w3.org/2001/XMLSchema-instance")
    root.set("xsi:noNamespaceSchemaLocation", "http://i3d.giants.ch/schema/i3d-1.6.xsd")

    asset = ET.SubElement(root, "Asset")
    export = ET.SubElement(asset, "Export")
    export.set("program", "MajikModder")
    export.set("version", "1.0")

    return root

def write_files_block(root, pfk_list):
    """
    Writes the <Files> block.
    - pfk_list may be None, empty, or a list of canonical file paths.
    - If pfk_list is None or empty, writes an empty <Files> block.
    """
    files_node = ET.SubElement(root, "Files")
    if not pfk_list:
        return
    for file_path in pfk_list:
        if not file_path:
            continue
        file_elem = ET.SubElement(files_node, "File")
        file_elem.set("filename", file_path)
    return

def write_materials_block(root, pmk_list):
    """
    Writes the <Materials> block.
    - pmk_list may be None, empty, or a list of PMK registry dicts.
    - If pmk_list is None or empty, writes an empty <Materials> block.
    """
    materials_node = ET.SubElement(root, "Materials")
    if not pmk_list:
        return
    for pmk in pmk_list:
        mat_elem = ET.SubElement(materials_node, "Material")
        mat_elem.set("name", pmk.get("materialName", "UnnamedMaterial"))
        mat_elem.set("materialId", str(pmk.get("materialId", 1)))
        if "diffuseColor" in pmk:
            mat_elem.set("diffuseColor", pmk["diffuseColor"])
        if "specularColor" in pmk:
            mat_elem.set("specularColor", pmk["specularColor"])
    return

def write_scene_block(root, pnk_list, starting_node_id=1):
    """
    Writes the <Scene> block.
    - pnk_list may be None, empty, or a list of PNK registry dicts.
    - nodeId is sequential starting at starting_node_id.
    - shapeId is always "1".
    """
    scene_node = ET.SubElement(root, "Scene")
    if not pnk_list:
        return starting_node_id
    node_id = starting_node_id
    for pnk in pnk_list:
        core_name = pnk.get("nodeName", "PNKNode")
        pnk_key = pnk.get("pnk", "X")  # fallback if key not included
        shape_name = f"{core_name}_{pnk_key}"
        shape_elem = ET.SubElement(scene_node, "Shape")
        shape_elem.set("name", shape_name)
        shape_elem.set("shapeId", "1")
        shape_elem.set("nodeId", str(node_id))
        if "materialIds" in pnk:
            shape_elem.set("materialIds", pnk["materialIds"])
        if "translation" in pnk:
            shape_elem.set("translation", pnk["translation"])
        if "rotation" in pnk:
            shape_elem.set("rotation", pnk["rotation"])
        if "scale" in pnk:
            shape_elem.set("scale", pnk["scale"])
        node_id += 1
    return node_id

def write_i3d_footer(root, output_path: str):
    """
    Writes the final I3D XML file to disk.
    GE expects iso-8859-1 encoding, so we use that.
    """

    tree = ET.ElementTree(root)
    tree.write(output_path, encoding="iso-8859-1", xml_declaration=True)

    print(f"[INFO] I3D written to: {output_path}")
    return

# ----------------------------------------------------------------------
# Unified generator
# ----------------------------------------------------------------------

def generate_i3d(output_path: str,
                 pfk_list=None,
                 pmk_list=None,
                 pnk_list=None,
                 starting_node_id: int = 1):
    """
    Unified I3D generator.
    - Writes header (<i3D> + <Asset>).
    - Writes <Files>, <Materials>, <Scene>.
    - Does NOT touch <Shapes> (geometry is a late-stage concern).
    """

    i3d_name = os.path.basename(output_path)
    root = write_i3d_header(i3d_name)
    write_files_block(root, pfk_list)
    write_materials_block(root, pmk_list)
    next_node_id = write_scene_block(root, pnk_list, starting_node_id=starting_node_id)
    write_i3d_footer(root, output_path)
    return next_node_id

def generate_minimum_i3d(output_path: str,
                         include_pnk: bool = True,
                         include_pmk: bool = True,
                         include_pfk: bool = False):
    """
    Generates a GE-loadable minimal I3D file.
    - Always writes GE's minimum structure.
    - Optionally inserts one PNK shape.
    - Optionally inserts one PMK material.
    - Optionally inserts one PFK file entry.
    - shapeId is always "1".
    - nodeId is sequential starting at 1.

    This is a research tool, not a mod builder.
    """

    # ----------------------------------------------------------------------
    # Create XML root
    # ----------------------------------------------------------------------
    root = ET.Element("i3D")
    root.set("name", os.path.basename(output_path))
    root.set("version", "1.6")
    root.set("xmlns:xsi", "http://www.w3.org/2001/XMLSchema-instance")
    root.set("xsi:noNamespaceSchemaLocation", "http://i3d.giants.ch/schema/i3d-1.6.xsd")

    # ----------------------------------------------------------------------
    # Asset block
    # ----------------------------------------------------------------------
    asset = ET.SubElement(root, "Asset")
    export = ET.SubElement(asset, "Export")
    export.set("program", "GIANTS Editor 64bit")
    export.set("version", "10.0.13")

    # ----------------------------------------------------------------------
    # Files block
    # ----------------------------------------------------------------------
    files_node = ET.SubElement(root, "Files")
    if include_pfk and GLOBAL_PFK:
        # Pick the first PFk entry
        first_key = next(iter(GLOBAL_PFK))
        pfk_info = GLOBAL_PFK[first_key]
        canonical = pfk_info.get("files", [None])[0]
        if canonical:
            file_elem = ET.SubElement(files_node, "File")
            file_elem.set("filename", canonical)

    # ----------------------------------------------------------------------
    # Materials block
    # ----------------------------------------------------------------------
    materials_node = ET.SubElement(root, "Materials")

    if include_pmk and GLOBAL_PMK:
        first_key = next(iter(GLOBAL_PMK))
        pmk_info = GLOBAL_PMK[first_key]
        mat_elem = ET.SubElement(materials_node, "Material")
        mat_elem.set("name", pmk_info.get("materialName", "UnnamedMaterial"))
        mat_elem.set("materialId", str(pmk_info.get("materialId", 1)))
        # Optional attributes
        if "diffuseColor" in pmk_info:
            mat_elem.set("diffuseColor", pmk_info["diffuseColor"])
        if "specularColor" in pmk_info:
            mat_elem.set("specularColor", pmk_info["specularColor"])

    # ----------------------------------------------------------------------
    # Shapes block (empty for minimum)
    # ----------------------------------------------------------------------
    shapes_node = ET.SubElement(root, "Shapes")

    # ----------------------------------------------------------------------
    # Scene block
    # ----------------------------------------------------------------------
    scene_node = ET.SubElement(root, "Scene")
    next_node_id = 1
    if include_pnk and GLOBAL_PNK:
        first_key = next(iter(GLOBAL_PNK))
        pnk_info = GLOBAL_PNK[first_key]
        core_name = pnk_info.get("nodeName", f"PNK_{first_key}")
        shape_name = f"{core_name}_{first_key}"
        shape_elem = ET.SubElement(scene_node, "Shape")
        shape_elem.set("name", shape_name)
        shape_elem.set("shapeId", "1")
        shape_elem.set("nodeId", str(next_node_id))
        # Optional attributes from PNK
        if "materialIds" in pnk_info:
            shape_elem.set("materialIds", pnk_info["materialIds"])
        if "translation" in pnk_info:
            shape_elem.set("translation", pnk_info["translation"])
        if "rotation" in pnk_info:
            shape_elem.set("rotation", pnk_info["rotation"])
        if "scale" in pnk_info:
            shape_elem.set("scale", pnk_info["scale"])
        next_node_id += 1

    # ----------------------------------------------------------------------
    # Write file
    # ----------------------------------------------------------------------
    tree = ET.ElementTree(root)
    tree.write(output_path, encoding="iso-8859-1", xml_declaration=True)

    print(f"[INFO] Minimum I3D written to: {output_path}")
    return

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

# 13. Scan Mods Folder
#     Scans the FS25 mods directory, finds all .i3d files, and prepares them
#     for processing. This is the entry point for building PFk/PMK/PNK data
#     from your actual mod assets.

# 14. Scan Mats Folder (update global PFk)
#     Scans your custom $mats folder, fingerprints files, and updates the
#     global PFk registry. Useful for mod-specific material libraries.

# 15. Build GIANTS PMKs (Global GIANTS Material Fingerprint)
#     Builds PMKs for GIANTS materials using the global PFk registry.
#     Legacy support for GIANTS assets; still useful for reference.

# 16. Summarize I3D (Human View)
#     Prints a human-readable summary of the I3D: materials, textures,
#     PFK identities, and resolved canonical paths. Great for debugging.

# 17. Repair I3D <Files filename="..."> values
#     Rewrites <File filename="..."> entries using canonical PFK paths.
#     Converts $mats → textures/ for Giants Editor compatibility.

# 18. Check dupes by file name
#     Reports duplicate PFk/PNK/PMK entries that share the same filename.

# 19. Check dupes by path
#     Reports duplicate PFk/PNK/PMK entries that share the same canonical path.

# 20. Generate I3D (Unified Generator)
#     Builds a minimal GE-loadable I3D using the unified generator.
#     Writes header, <Files>, <Materials>, and <Scene> blocks.
#     Does NOT include geometry or shapes. Used for testing pipeline output.

# 21. Exit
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
        print("13. Scan Mods Folder")
        print("14. Scan Mats Folder (update global PFk)")
        print("15. Build GIANTS PMKs (Global GIANTS Material Fingerprint)")
        print("16. Summarize I3D (Human View)")
        print("17. Repair I3D <Files filename=\"...\"> values")
        print("18. Check dupes by file name")
        print("19. Check dupes by path")
        print("20. Generate I3D (Unified Generator)")
        print("21. Exit")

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
                print("[INFO] Scanning mods folder...")
                scan_mods_folder()
                print("[INFO] Mods folder scan complete.")
            elif choice == "14":
                scan_mats_folder()
            elif choice == "15":
                build_giants_pmks()
            elif choice == "16":
                i3d_files = find_i3d_files()
                if not i3d_files:
                    print("[ERROR] No I3D files found.")
                else:
                    summarize_i3d_human(i3d_files[0])
            elif choice == "17":
                print("[INFO] Repairing I3D paths...")
                repair_i3d_paths()
                print("[INFO] I3D path repair complete.")
            elif choice == "18":
                check_filename_uniqueness()
            elif choice == "19":
                report_pathname_uniqueness()
            elif choice == "20":
                print("[INFO] Running unified I3D generator...")
                # Example: generate a minimal test I3D
                generate_i3d("MajikTest.i3d")
                print("[INFO] Unified I3D generator complete.")
            elif choice == "21":
                break
            else:
                print("Invalid option.")
        except Exception as e:
            print(f"[ERROR] {e}")

if __name__ == "__main__":
    menu()