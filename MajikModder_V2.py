# ---------------------------------------------------------------------------
# MajikModder V2
# Version: 2.0.0
# Author: Richard
#
# Main pipeline controller for FS25 mod asset processing.
# Handles environment setup, registry loading, sync operations,
# material scanning, node mapping, and mod-specific asset workflows.
#
# Dependencies:
#   - _env.py
#   - _global_regs.py
#   - _local_regs.py
#   - _yaml.py
#
# Notes:
#   - Globals are system-level only.
#   - Local registries are mod-specific and loaded from external YAML.
#   - Lookup tables persist per mod but are not saved to disk.
# ---------------------------------------------------------------------------

VERSION = "2.0.0"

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
import time
import os
import win32api
import win32con
import win32gui
import ctypes

from PyQt6 import QtWidgets, uic
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtCore import QByteArray
from ctypes import wintypes
script_dir = os.path.dirname(os.path.abspath(__file__))
ui_path = os.path.join(script_dir, "main.ui")
# uic.loadUi(ui_path, self)

from _env import *
from _global_regs import GLOBAL_PFK, GLOBAL_PMK, GLOBAL_PSK
from _local_regs import LOCAL_PFK, LOCAL_PMK, LOCAL_PSK
from _yaml import load_yaml, save_yaml

# LOCAL_PFK = {}
# LOCAL_PMK = {}
# LOCAL_PSK = {}

def save_regs():
    save_yaml(f"{GLOBAL_YAML}/mm_global.yaml", {
        "PFKreg": GLOBAL_PFK,
        "PMKreg": GLOBAL_PMK,
        "PSKreg": GLOBAL_PSK
    })

    save_yaml(f"{LOCAL_YAML}/mm_local.yaml", {
        f"{MOD_NAME}_PFKreg": LOCAL_PFK,
        f"{MOD_NAME}_PMKreg": LOCAL_PMK,
        f"{MOD_NAME}_PSKreg": LOCAL_PSK
    })

def resolve_namespace(abs_path, rel):
    abs_path = abs_path.replace("\\", "/")
    if abs_path.startswith(DATA):
        return f"$data/{rel}"
    if abs_path.startswith(MATS):
        return f"$mats/{rel}"
    if abs_path.startswith(MODS):
        rel_full = abs_path[len(MODS):].lstrip("/").replace("\\", "/")
        return f"$mods/{rel_full}"
    if abs_path.startswith(LOCAL_REPO):
        return f"$repo/{rel}"
    return rel

def resolve_path(fname, i3d_path=None):
    """
    Resolve an I3D <File filename="..."> reference into an absolute filesystem path.
    This function follows the strict rules you established for path resolution:
    RULES:
    1. "$data/" paths always point into the base‑game data directory (DATA).
       These are never mod-local and never rewritten.
    2. "$mats/" paths always point into the mod’s _assets/mats directory.
       This is your custom namespace for material sync assets.
    3. Absolute paths (starting with a drive letter or leading slash) are returned as-is.
       No normalization, no rewriting, no guessing.
    4. Everything else is treated as a mod-local relative path.
       These are resolved relative to the main I3D directory (REPO).
    NOTES:
    - Backslashes are normalized to forward slashes before processing.
    - This function does NOT check whether the returned path exists.
      Existence checks are handled by png_this() and the PFK builder.
    - This function does NOT attempt extension correction (.png/.dds/.xml).
      That is also handled by png_this().
    """
    if not fname:
        return None, None, False
    clean = fname.replace("\\", "/").strip()
    print(f"resolve_path() - fname = {fname}, i3d_path = {i3d_path}, clean = {clean}")
    # ------------------------------------------------------------
    # Case 0: broken relative path (contains ../)
    # ------------------------------------------------------------
    if "../" in clean:
        namespace = f"$broken/{clean}"
        if i3d_path:
            # Normalize i3d_path
            base = i3d_path.replace("\\", "/")
            base_dir = os.path.dirname(base)
            # Compute corrected absolute path
            corrected = os.path.normpath(os.path.join(base_dir, clean)).replace("\\", "/")
            return corrected, namespace, False
        # No i3d_path → cannot correct, return None
        return None, namespace, False

    # ------------------------------------------------------------
    # Case 1: $data tag
    # ------------------------------------------------------------
    if clean.startswith("$data/"):
        rel = clean[len("$data/"):].replace("\\", "/").lstrip("/")
        abs_path = f"{DATA}/{rel}"
        return abs_path, clean, False

    # ------------------------------------------------------------
    # Case 2: $mods tag
    # ------------------------------------------------------------
    if clean.startswith("$mods/"):
        rel = clean[len("$mods/"):].replace("\\", "/").lstrip("/")
        parts = rel.split("/")
        modname = parts[0]
        internal_path = "/".join(parts[1:])
        abs_path = f"{MODS}/{modname}/{internal_path}"
        is_archive = modname.endswith(".zip")
        return abs_path, clean, is_archive

    # ------------------------------------------------------------
    # Case 3: $mats tag
    # ------------------------------------------------------------
    if clean.startswith("$mats/"):
        rel = clean[len("$mats/"):].replace("\\", "/").lstrip("/")
        abs_path = f"{MATS}/{rel}"
        return abs_path, clean, False

    # ------------------------------------------------------------
    # Case 4: $repo tag
    # ------------------------------------------------------------
    if clean.startswith("$repo/"):
        rel = clean[len("$repo/"):].replace("\\", "/").lstrip("/")
        abs_path = f"{LOCAL_REPO}/{rel}"
        return abs_path, clean, False

    # ------------------------------------------------------------
    # Case 5: $data path
    # ------------------------------------------------------------
    if clean.startswith(DATA):
        rel = clean[len(DATA):].replace("\\", "/").lstrip("/")
        namespace = f"$data/{rel}"
        return clean, namespace, False

    # ------------------------------------------------------------
    # Case 6: $mats path
    # ------------------------------------------------------------
    if clean.startswith(MATS):
        rel = clean[len(MATS):].replace("\\", "/").lstrip("/")
        namespace = f"$mats/{rel}"
        return clean, namespace, False

    # ------------------------------------------------------------
    # Case 7: $mods path
    # ------------------------------------------------------------
    if clean.startswith(MODS):
        rel = clean[len(MODS):].replace("\\", "/").lstrip("/")
        parts = rel.split("/")
        modname = parts[0]
        internal = "/".join(parts[1:])
        namespace = f"$mods/{modname}/{internal}"
        is_archive = modname.endswith(".zip")
        return clean, namespace, is_archive

    # ------------------------------------------------------------
    # Case 8: $repo path (absolute)
    # ------------------------------------------------------------
    if clean.startswith(LOCAL_REPO):
        rel = clean[len(LOCAL_REPO):].replace("\\", "/").lstrip("/")
        namespace = f"$repo/{rel}"
        return clean, namespace, False

    # ------------------------------------------------------------
    # Case 9: absolute external path (not DATA/MATS/MODS/REPO)
    # ------------------------------------------------------------
    # Detect drive-letter absolute paths: C:/..., D:/..., F:/...
    if re.match(r"^[A-Za-z]:/", clean):
        rel = clean.split("/")[-1]
        namespace = f"$abs/{rel}"
        is_archive = ".zip/" in clean.lower()
        return clean, namespace, is_archive

    # ------------------------------------------------------------
    # Case 10: relative path inside an i3d file
    # ------------------------------------------------------------
    # At this point:
    # - clean is NOT tokenized ($data, $mods, $mats, $repo)
    # - clean is NOT absolute
    # - clean is NOT rooted under DATA/MODS/MATS/REPO
    # - clean does NOT contain "../"
    # - Therefore clean MUST be relative to the i3d file

    if i3d_path:
        base = i3d_path.replace("\\", "/")
        print(f"resolve_path() i3d resovler")
        # ZIP-anchored i3d
        if ".zip/" in base.lower():
            # ZIP file path
            zip_path = base.split(".zip", 1)[0] + ".zip"

            # internal path of the i3d
            internal_i3d = base.split(".zip/", 1)[1]
            i3d_dir = os.path.dirname(internal_i3d)

            # relative material path
            rel = clean.lstrip("/")

            # full absolute path inside the ZIP
            abs_path = f"{zip_path}/{i3d_dir}/{rel}"
            namespace = resolve_namespace(abs_path, rel)
            print(f" resovle_path() 'if' loop - abs_path = {abs_path}, namespace = {namespace}")
            return abs_path, namespace, True

        # Folder-anchored i3d
        else:
            i3d_dir = os.path.dirname(base)
            rel = clean.lstrip("/")
            abs_path = f"{i3d_dir}/{rel}"
            namespace = resolve_namespace(abs_path, rel)
            print(f" resovle_path() 'else' loop - abs_path = {abs_path}, namespace = {namespace}")
            return abs_path, namespace, False

    # ------------------------------------------------------------
    # Case 11: unanchored relative path (no i3d_path provided)
    # ------------------------------------------------------------
    # At this point:
    # - clean is NOT tokenized
    # - clean is NOT absolute
    # - clean is NOT rooted under DATA/MATS/MODS/REPO
    # - clean does NOT contain "../"
    # - i3d_path is None
    # - Therefore clean cannot be resolved; return normalized
    rel = clean.lstrip("/")
    namespace = f"$local/{rel}"
    return clean, namespace, False

def sha1_bytes(data):
    """
    Compute SHA1 hash from raw bytes.
    Returns lowercase hex digest.
    """
    if data is None:
        return None
    return hashlib.sha1(data).hexdigest().lower()

def read_zip_file(zip_path, internal_path):
    """
    Reads a file from inside a ZIP archive.
    Returns:
        bytes   → file contents
        None    → if file missing or unreadable
    """
    try:
        with zipfile.ZipFile(zip_path, "r") as z:
            try:
                return z.read(internal_path)
            except KeyError:
                return None
    except Exception:
        return None

def png_this(abs_path, prefer_dds=False, prefer_i3d=False, force_dds=False):
    if abs_path is None:
        return None, None
    abs_lower = abs_path.lower()

    # ------------------------------------------------------------
    # ARCHIVE CASE: constructed path contains ".zip"
    # ------------------------------------------------------------
    if ".zip" in abs_lower:
        # Split archive path from internal path
        zip_path, internal = abs_path.split(".zip", 1)
        zip_path += ".zip"
        internal = internal.lstrip("/\\")  # remove leading slash

        # --------------------------------------------------------
        # Shader XML inside archive (simple case)
        # --------------------------------------------------------
        if internal.lower().endswith(".xml"):
            data = read_zip_file(zip_path, internal)
            if not data:
                return None, None
            sha = sha1_bytes(data)
            return abs_path, sha

        # --------------------------------------------------------
        # I3D scene file inside archive (direct hash)
        # --------------------------------------------------------
        if internal.lower().endswith(".i3d"):
            data = read_zip_file(zip_path, internal)
            if not data:
                return None, None
            sha = sha1_bytes(data)
            return abs_path, sha

        # --------------------------------------------------------
        # PNG/DDS inside archive (full logic)
        # --------------------------------------------------------
        stem, ext = os.path.splitext(internal)
        png_internal = stem + ".png"
        dds_internal = stem + ".dds"

        png_bytes = read_zip_file(zip_path, png_internal)
        dds_bytes = read_zip_file(zip_path, dds_internal)

        png_sha = sha1_bytes(png_bytes) if png_bytes else None
        dds_sha = sha1_bytes(dds_bytes) if dds_bytes else None

        # Force DDS
        if force_dds and dds_sha:
            return f"{zip_path}/{dds_internal}", dds_sha

        # DDS wins if PNG missing
        if dds_sha and not png_sha:
            return f"{zip_path}/{dds_internal}", dds_sha

        # PNG wins if DDS missing
        if png_sha and not dds_sha:
            return f"{zip_path}/{png_internal}", png_sha

        # Both exist and match
        if png_sha and dds_sha and png_sha == dds_sha:
            return f"{zip_path}/{dds_internal}", dds_sha

        # Conflict
        if png_sha and dds_sha and png_sha != dds_sha:
            if prefer_dds:
                return f"{zip_path}/{dds_internal}", dds_sha
            if prefer_i3d:
                # i3d told us the extension
                chosen = internal
                chosen_bytes = read_zip_file(zip_path, chosen)
                if chosen_bytes:
                    return abs_path, sha1_bytes(chosen_bytes)
                return None, None
            return None, None

        # Nothing found
        return None, None

    # ------------------------------------------------------------
    # FOLDER CASE: normal filesystem path
    # ------------------------------------------------------------

    # ------------------------------------------------------------
    # Shader XML on disk (direct hash)
    # ------------------------------------------------------------
    if abs_lower.endswith(".xml"):
        return (abs_path, hash_file(abs_path)) if os.path.isfile(abs_path) else (None, None)

    # ------------------------------------------------------------
    # I3D scene file on disk (direct hash)
    # ------------------------------------------------------------
    if abs_lower.endswith(".i3d"):
        return (abs_path, hash_file(abs_path)) if os.path.isfile(abs_path) else (None, None)

    # PNG/DDS on disk
    stem, ext = os.path.splitext(abs_path)
    png_path = stem + ".png"
    dds_path = stem + ".dds"

    png_size = os.path.getsize(png_path) if os.path.isfile(png_path) else None
    dds_size = os.path.getsize(dds_path) if os.path.isfile(dds_path) else None

    # Force DDS
    if force_dds and dds_size:
        return dds_path, hash_file(dds_path)

    # DDS wins if PNG missing
    if dds_size and not png_size:
        return dds_path, hash_file(dds_path)

    # PNG wins if DDS missing
    if png_size and not dds_size:
        return png_path, hash_file(png_path)

    # Both exist and match size
    if png_size and dds_size and png_size == dds_size:
        return dds_path, hash_file(dds_path)

    # Conflict
    if png_size and dds_size and png_size != dds_size:
        if prefer_dds:
            return dds_path, hash_file(dds_path)
        if prefer_i3d:
            return (png_path if ext.lower() == ".png" else dds_path,
                    hash_file(png_path if ext.lower() == ".png" else dds_path))
        return None, None

    # Nothing found
    return None, None

# =============================================================================
# PFK INGESTION ENGINE (Shared External Functions)
# =============================================================================

def load_i3d_blob(source_path):
    """
    Load an I3D file from:
        1. Direct filesystem .i3d
        2. Synthetic "<zip>.zip/<internal_path>" path
        3. Real .zip archive containing .i3d (optional)
    """

    source_path = source_path.replace("\\", "/")
    print(f"[I3D-LOAD] {source_path}")

    # ------------------------------------------------------------
    # Case 1: Synthetic ZIP path: "<zip>.zip/<internal>"
    # ------------------------------------------------------------
    # Example:
    #   F:/mods/Truck.zip/vehicles/truck.i3d
    #
    # This is NOT a real filesystem path. It must be split.
    # ------------------------------------------------------------
    if ".zip/" in source_path.lower():
        zip_path, internal_path = source_path.split(".zip/", 1)
        zip_path += ".zip"
        internal_path = internal_path.lstrip("/")

        with zipfile.ZipFile(zip_path, "r") as z:
            return z.read(internal_path).decode("utf-8")

    # ------------------------------------------------------------
    # Case 2: Direct filesystem .i3d file
    # ------------------------------------------------------------
    # Example:
    #   F:/git/.../lights/AeroBeaconGreen.i3d
    #
    # This is a real file on disk.
    # ------------------------------------------------------------
    if source_path.lower().endswith(".i3d"):
        with open(source_path, "r", encoding="utf-8") as f:
            return f.read()

    # ------------------------------------------------------------
    # Case 3: Real .zip archive containing .i3d (optional)
    # ------------------------------------------------------------
    # Example:
    #   F:/mods/SomeMod.zip
    #
    # This is dangerous because ZIP may contain multiple .i3d files.
    # We keep it ONLY for future use, not for normal ingestion.
    # ------------------------------------------------------------
    if source_path.lower().endswith(".zip"):
        with zipfile.ZipFile(source_path, "r") as z:
            for name in z.namelist():
                if name.lower().endswith(".i3d"):
                    return z.read(name).decode("utf-8")
        raise ValueError(f"No .i3d found inside zip: {source_path}")

    # ------------------------------------------------------------
    # Unknown format
    # ------------------------------------------------------------
    raise ValueError(f"Unsupported I3D source: {source_path}")

def write_i3d_blob(root, i3d_path):
    print(f"root, i3d_path = {root}, {i3d_path}")
    tree = ET.ElementTree(root)
    tree.write(i3d_path, encoding="utf-8", xml_declaration=True)

def read_i3d_element(i3d_blob, element_name, element_select=None, record_flag=False):
    """
    Unified I3D reader with node-path + flag semantics.

    Formats supported:
        None        → root only
        -x          → root + immediate children
        -r          → root + full subtree
        0>0|1       → exact node
        0>0 -x      → node + immediate children
        0>0 -r      → node + full subtree
    """

    # ------------------------------------------------------------
    # Load XML
    # ------------------------------------------------------------
    root = ET.fromstring(i3d_blob)
    i3d_name = root.attrib.get("name", "unknown.i3d")
    # Find the requested top-level element
    element = root.find(element_name)
    if element is None:
        return [], i3d_name, root
    # ------------------------------------------------------------
    # If no element_select is given → return the whole element
    # ------------------------------------------------------------
    if element_select is None:
        if record_flag:
            return [{"element": element, "node_path": []}], i3d_name, root
        return [element], i3d_name, root

    # ------------------------------------------------------------
    # Parse element_select into node_path + flag
    # ------------------------------------------------------------
    mb = element_select.strip().replace(" ", "")

    # Determine flag (-x, -r, -xr)
    flag = None

    if mb.endswith("-xr") or mb.endswith("-rx"):
        flag = "recursivechildren"
        mb = mb[:-3]

    elif mb.endswith("-x"):
        flag = "children"
        mb = mb[:-2]

    elif mb.endswith("-r"):
        flag = "recursive"
        mb = mb[:-2]

    # Remaining part is the node path
    if mb == "":
        node_path = []  # root
    else:
        raw_levels = mb.replace(">", "|").split("|")
        node_path = [int(x) for x in raw_levels if x != ""]

    # ------------------------------------------------------------
    # Traverse node_path
    # ------------------------------------------------------------
    current = element
    resolved_path = []

    for lvl in node_path:
        children = list(current)
        if lvl >= len(children):
            return [], i3d_name, root  # invalid node path
        current = children[lvl]
        resolved_path.append(lvl)

    # ------------------------------------------------------------
    # Apply flag
    # ------------------------------------------------------------
    results = []
    raw_paths = []

    def collect_recursive(node, p):
        results.append(node)
        raw_paths.append(p)
        for idx, child in enumerate(list(node)):
            collect_recursive(child, p + [idx])

    if flag is None:
        # Node only
        results.append(current)
        raw_paths.append(resolved_path)

    elif flag == "children":
        # Node + immediate children
        # raw_paths.append(resolved_path)
        for idx, child in enumerate(list(current)):
            results.append(child)
            raw_paths.append(resolved_path + [idx])

    elif flag == "recursive":
        # Node + full subtree
        collect_recursive(current, resolved_path)

    elif flag == "recursivechildren":
        # Immediate children + their full subtree (exclude the selected node)
        for idx, child in enumerate(list(current)):
            collect_recursive(child, resolved_path + [idx])

    # ------------------------------------------------------------
    # Return results
    # ------------------------------------------------------------
    if record_flag:
        return [{"element": n, "node_path": p} for n, p in zip(results, raw_paths)], i3d_name, root

    return results, i3d_name, root

# --------------------------------------------------------------
# 3. Sort by authority ($data → $mats → $mods → $repo → $local)
# --------------------------------------------------------------
def authority_key(ns):
    if ns.startswith("$data/"):
        return 0
    if ns.startswith("$mods/"):
        return 1
    if ns.startswith("$mats/"):
        return 2
    if ns.startswith("$repo/"):
        return 3
    if ns.startswith("$local/"):
        return 4
    return 5  # unknown / fallback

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
    • Always keep ALL namespaces ($data, $mats, $mods, $repo, $local).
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
    if START_DIR == LOCAL_REPO:
        LOCAL_PFK[pfk] = entry

    source = entry["source"]

    # --------------------------------------------------------------
    # 2. Append if not already present
    # --------------------------------------------------------------
    if namespace not in source:
        source.append(namespace)

    # --------------------------------------------------------------
    # 3. Sort by authority ($data → $mats → $mods → $repo)
    # --------------------------------------------------------------
    source.sort(key=authority_key)

def sha1_file(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()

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
        resolved_path = resolve_path(abs_path)[0]
        abs_path = png_this(resolved_path)[0]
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
    
    # print(f"pfk =  {pfk}")
    # print(f"sha =  {sha}")
    # print(f"namespace =  {namespace}")
    pfk_ingest_file(
        pfk=pfk,
        sha=sha,
        namespace=namespace
    )
    return sha, pfk, pfk_is_new

def iterate_files(root):
    """
    Yield (abs_path, data) for:
        - a directory (walk all files)
        - a ZIP archive (yield internal files)
        - a single .i3d file
        - any other single file

    abs_path:
        - real filesystem path for directories and files
        - synthetic "<zip>/<internal>" path for ZIP contents

    data:
        - None for filesystem files
        - raw bytes for ZIP archive files
    """

    root = root.replace("\\", "/")

    # ---------------------------------------------------------
    # CASE A: root is a directory → walk it
    # ---------------------------------------------------------
    if os.path.isdir(root):
        for root_dir, dirs, files in os.walk(root):
            for fname in files:
                full_path = f"{root_dir}/{fname}".replace("\\", "/")

                # If this file is a ZIP → recurse into it
                if full_path.lower().endswith(".zip"):
                    yield from iterate_files(full_path)
                else:
                    yield full_path, None
        return

    # ---------------------------------------------------------
    # CASE B: root is a ZIP archive → enumerate contents
    # ---------------------------------------------------------
    if root.lower().endswith(".zip"):
        try:
            with zipfile.ZipFile(root, "r") as z:
                for internal_path in z.namelist():
                    internal_path = internal_path.replace("\\", "/")

                    # synthetic abs_path based on actual ZIP location
                    fake_abs = f"{root}/{internal_path}"

                    try:
                        data = z.read(internal_path)
                    except:
                        continue

                    yield fake_abs, data
        except:
            return
        return

    # ---------------------------------------------------------
    # CASE C: root is a single .i3d file → yield directly
    # ---------------------------------------------------------
    if root.lower().endswith(".i3d"):
        yield root, None
        return

    # ---------------------------------------------------------
    # CASE D: root is any other file → yield directly
    # ---------------------------------------------------------
    if os.path.isfile(root):
        yield root, None
        return

    # ---------------------------------------------------------
    # CASE E: unsupported input → nothing to yield
    # ---------------------------------------------------------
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
        clean, namespace, _ = resolve_path(abs_path)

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
        pfk, pfk_is_new = pfk_lookup_or_create(sha)

        # ---------------------------------------------------------
        # Ingest file
        # ---------------------------------------------------------
        pfk_ingest_file(pfk, sha, namespace)

        count += 1
        if count % 2000 == 0:
            print(f"[INFO] Processed {count} files...")

    return count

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

def compact_path(path):
    if not path:
        return "0>"
    root = path[0]
    rest = path[1:]
    if not rest:
        return f"{root}>"
    return f'{root}>' + "|".join(str(i) for i in rest)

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
        if START_DIR == LOCAL_REPO:
            LOCAL_PMK[pmk] = entry
        return pmk, is_new

    entry = build_pmk_entry(
        material_element,
        identity,
        pmk,
        sha,
        namespace
    )
    GLOBAL_PMK[pmk] = entry
    if START_DIR == LOCAL_REPO:
        LOCAL_PMK[pmk] = entry

    return pmk, is_new

def pmk_lookup(mid):
    """
    Material lookup for PMKs.
    """
    if mid in GLOBAL_PMK:
        return GLOBAL_PMK[mid]
    raise RuntimeError(f"Missing PMK for materialId {mid}")


def psk_assign_id40(identity):
    """
    Assign id40 + psk.
    Reuse id40 if (i3d_name, name, path_str) match an existing PSK.
    """
    i3d_name = identity["i3d_name"]
    name     = identity["name"]
    path_str = identity["path_str"]

    # Check for existing PSK
    for psk_key, entry in GLOBAL_PSK.items():
        if (entry.get("i3d_name") == i3d_name and
            entry.get("name")     == name and
            entry.get("path")     == path_str):
            return entry["id"], psk_key, False

    # New PSK
    id40 = secrets.token_hex(20).upper()
    psk  = id40[:4]

    # Collision resolution
    i = 0
    while psk in GLOBAL_PSK:
        i += 1
        psk = id40[i:i+4]

    return id40, psk, True


def psk_build_entry(identity, id40, psk):
    """
    Build the final PSK entry dict.
    """
    entry = {
        "id": id40,
        "psk": psk,
        "i3d_name": identity["i3d_name"],
        "namespace": identity["namespace"],
        "sha": identity["sha"],  # SHA256 of the I3D file
        "name": identity["name"],
        "type": identity["type"],
        "path": identity["path_str"],
        "slotCount": identity["slot_count"],
        "materials": identity["pmks"],
    }

    if identity["shapeId"] is not None:
        entry["shapeId"] = identity["shapeId"]

    # Preferred ordering
    if identity["translation"]: entry["translation"] = identity["translation"]
    if identity["rotation"]:    entry["rotation"]    = identity["rotation"]
    if identity["scale"]:       entry["scale"]       = identity["scale"]

    # Misc attributes
    for k, v in identity["misc_attrs"].items():
        entry[k] = v

    return entry


def psk_build_identity(node, path, namespace, local_material_lookup, i3d_name, sha):
    """
    Build the identity blob for a node.
    This is NOT hashed. It is stored directly under id40.
    """
    name = node.attrib.get("name", "")
    shape_id = node.attrib.get("shapeId")
    path_str = compact_path(path)

    # Extract transform attributes
    translation = node.attrib.get("translation")
    rotation    = node.attrib.get("rotation")
    scale       = node.attrib.get("scale")

    # Collect miscellaneous attributes
    misc_attrs = {}
    for attr, val in node.attrib.items():
        if attr in ("name", "materialIds", "translation", "rotation", "scale"):
            continue
        misc_attrs[attr] = val

    # Material bindings
    mat_ids = node.attrib.get("materialIds", "")
    if mat_ids.strip():
        raw_list = mat_ids.split(",")
        slot_count = len(raw_list)
        pmks = [local_material_lookup(mid.strip()) for mid in raw_list]
    else:
        slot_count = 0
        pmks = []

    return {
        "i3d_name": i3d_name,
        "sha": sha,
        "name": name,
        "type": node.tag,
        "shapeId": shape_id,
        "path_str": path_str,
        "path": path,
        "namespace": namespace,
        "translation": translation,
        "rotation": rotation,
        "scale": scale,
        "misc_attrs": misc_attrs,
        "slot_count": slot_count,
        "pmks": pmks,
    }

def psk_process_node(node, path, namespace, path_to_psk, local_material_lookup, i3d_name, sha):
    """
    Process a single node into GLOBAL_PSK + LOCAL_PSK.
    Returns psk, is_new.
    """
    identity = psk_build_identity(node, path, namespace, local_material_lookup, i3d_name, sha)
    id40, psk, is_new = psk_assign_id40(identity)

    if is_new:
        entry = psk_build_entry(identity, id40, psk)
        if i3d_name not in GLOBAL_PSK:
            GLOBAL_PSK[i3d_name] = {}

        GLOBAL_PSK[i3d_name][psk] = entry

    if START_DIR == LOCAL_REPO:
        if i3d_name not in LOCAL_PSK:
            LOCAL_PSK[i3d_name] = {}

        LOCAL_PSK[i3d_name][psk] = GLOBAL_PSK[i3d_name][psk]

    # Track path → psk mapping
    path_to_psk[tuple(path)] = psk

    return psk, is_new

def psk_finalize_hierarchy(records, path_to_psk, local_psk_lookup, i3d_name):
    """
    Fill parent/children references after all nodes are processed.
    PSKs are grouped by i3d_name, so hierarchy must update inside that group.
    """
    # Safety: ensure group exists
    if i3d_name not in GLOBAL_PSK:
        raise RuntimeError(f"GLOBAL_PSK missing group for i3d '{i3d_name}'")

    for rec in records:
        node_path = rec["node_path"]
        this_psk = path_to_psk[tuple(node_path)]

        # Parent
        parent_psk = None
        if node_path:
            parent_psk = path_to_psk.get(tuple(node_path[:-1]))

        # Children
        children = []
        for child_rec in records:
            child_path = child_rec["node_path"]
            if child_path[:-1] == node_path:
                children.append(path_to_psk[tuple(child_path)])

        # Convert skinBindNodeIds from nodeId → PSK
        node = rec["element"]
        skin_ids = node.attrib.get("skinBindNodeIds")
        if skin_ids:
            raw_ids = skin_ids.split()
            psk_ids = [local_psk_lookup(i) for i in raw_ids]
        else:
            psk_ids = None

        # Update GLOBAL registry (inside i3d group)
        GLOBAL_PSK[i3d_name][this_psk]["parent"] = parent_psk
        GLOBAL_PSK[i3d_name][this_psk]["children"] = children
        if psk_ids:
            GLOBAL_PSK[i3d_name][this_psk]["skinBindNodeIds"] = psk_ids

        # Update LOCAL registry (if present)
        if i3d_name in LOCAL_PSK and this_psk in LOCAL_PSK[i3d_name]:
            LOCAL_PSK[i3d_name][this_psk]["parent"] = parent_psk
            LOCAL_PSK[i3d_name][this_psk]["children"] = children
            if psk_ids:
                LOCAL_PSK[i3d_name][this_psk]["skinBindNodeIds"] = psk_ids

def build_i3d_spaces(levels):
    lookup = []
    for i, lvl in enumerate(levels):
        text = str(lvl) + "   " + "##" * lvl
        tail = str(lvl) + "   " + "##" * lvl
        tail = str(lvl) + " " + "@" * (len(tail) - 6)
        lookup.append({"text": text, "tail": tail})
    return lookup

def build_lookup(levels):
    lookup = []
    for i, lvl in enumerate(levels):
        tail = None
        # previous text (2 spaces if none)
        if i == 0:
            prev_text = "  "
        else:
            prev_text = lookup[i-2]["text"]
        # next level (None if none)
        if i == len(levels) - 1:
            next_lvl = None
        else:
            next_lvl = levels[i+1]
        # BASE INDENTATION: 2 + (lvl * 2)
        base = (lvl)
        # TEXT rules (your corrected rules)
        #print(f"next_lvl = {next_lvl}, lvl = {lvl}")
        if next_lvl is None:
            text_spaces = base
            #tail = prev_text
        elif next_lvl == lvl:
            text_spaces = base
            #tail = prev_text
        elif next_lvl > lvl:
            text_spaces = base
            #tail = prev_text
        elif next_lvl < lvl:
            text_spaces = base
            #tail = prev_text
        # Convert to actual spaces
        text = str(lvl) + "   " + "##" * text_spaces
        # TAIL rule
        #if tail == None:
        tail = text
        tail = str(lvl) + " " + "@" * (len(tail) - 2)
        lookup.append({"text": text, "tail": tail})
    return lookup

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
    root.text = "\n\n  "
    root.tail = "\n"
    asset = ET.SubElement(root, "Asset")
    asset.text = "\n    "
    asset.tail = "\n\n  "
    export = ET.SubElement(asset, "Export", {
        "program": "MajikModder",
        "version": "1.0"
    })
    export.text = ""
    export.tail = "\n  "
    return root

def write_files_block(root):
    """
    Writes the <Files> block using GLOBAL_PFK.
    Each PFK entry may contain multiple source file paths.
    """
    files_node = ET.SubElement(root, "Files")
    files_node.text = "\n    "
    files_node.tail = "\n\n  "

    file_id = 0

    for pfk, entry in LOCAL_PFK.items():
        for src in entry.get("source", []):
            if not src:
                continue
            file_elem = ET.SubElement(files_node, "File")
            file_elem.set("fileId", str(file_id))
            file_elem.set("filename", src)
            if file_id == len(LOCAL_PFK) -1:
                file_elem.tail = "\n  "
            else:
                file_elem.tail = "\n    "
            file_elem.text = ""

            file_id += 1

def write_materials_block(root):
    materials_node = ET.SubElement(root, "Materials")
    materials_node.text = "\n    "
    materials_node.tail = "\n\n  "
    total = len(LOCAL_PMK)
    count = 0
    for pmk_sha1, pmk in LOCAL_PMK.items():
        mat_elem = ET.SubElement(materials_node, "Material")
        mat_elem.set("materialId", str(count))
        mat_elem.set("name", pmk.get("materialName", "UnnamedMaterial"))
        shader = pmk.get("shader")
        if shader:
            mat_elem.set("shader", shader)
        # newline + 4 spaces before first child
        mat_elem.text = "\n      "
        textures = pmk.get("textures", {})
        child_tags = []
        for tex_name, tex_pfk in textures.items():
            if tex_name == "normal":
                child_tags.append(ET.SubElement(mat_elem, "Normalmap", {"fileId": tex_pfk}))
            elif tex_name == "gloss":
                child_tags.append(ET.SubElement(mat_elem, "Glossmap", {"fileId": tex_pfk}))
            else:
                cm = ET.SubElement(mat_elem, "Custommap")
                cm.set("name", tex_name)
                cm.set("fileId", tex_pfk)
                child_tags.append(cm)
        params = pmk.get("parameters", {})
        if "diffuseColor" in params:
            dc = " ".join(str(v) for v in params["diffuseColor"])
            mat_elem.set("diffuseColor", dc)
        if "colorScale" in params:
            cs = " ".join(str(v) for v in params["colorScale"])
            cp = ET.SubElement(mat_elem, "CustomParameter")
            cp.set("name", "colorScale")
            cp.set("value", cs)
            child_tags.append(cp)
        if "porosity" in params:
            cp = ET.SubElement(mat_elem, "CustomParameter")
            cp.set("name", "porosity")
            cp.set("value", str(params["porosity"]))
            child_tags.append(cp)
        # tails for child tags
        for i, tag in enumerate(child_tags):
            if i == len(child_tags) - 1:
                tag.tail = "\n    "
            else:
                tag.tail = "\n      "
        # tail for <Material>
        if count == total - 1:
            mat_elem.tail = "\n  "
        else:
            mat_elem.tail = "\n    "
        count += 1

def write_shapes_block(root):
    shapes_node = ET.SubElement(root, "Shapes")
    shapes_node.text = "\n  "
    shapes_node.tail = "\n\n  "
    return

def to_str(v):
    if isinstance(v, (list, tuple)):
        return " ".join(str(x) for x in v)
    return str(v)

def write_scene_block(root):
    # Use the first I3D registry
    i3d_name, psk_table = next(iter(LOCAL_PSK.items()))
    by_id        = psk_table
    children_map = {k: v.get("children", []) for k, v in by_id.items()}
    parent_map   = {k: v.get("parent") for k, v in by_id.items()}
    path_map     = {k: v.get("path")   for k, v in by_id.items()}

    def last_seg(path):
        if not path: return 0
        seg = path.split(">")[-1]
        return int(seg) if seg.isdigit() else 0
    def sorted_children(pid):
        kids = children_map.get(pid, [])
        return sorted(kids, key=lambda cid: last_seg(path_map.get(cid, "")))
    def xml_dummy(xml_parent, parent_id, idx):
        node = ET.SubElement(xml_parent, "TransformGroup")
        node.set("name", f"missing_{parent_id}_{idx}")
        node.set("nodeId", "100")
        return node
    # roots under <Scene>
    roots = []
    for pid, psk in by_id.items():
        if parent_map[pid] is None:
            roots.append(pid)
    roots = sorted(roots, key=lambda rid: last_seg(path_map.get(rid, "")))
    scene = ET.SubElement(root, "Scene")
    scene.text = ""
    # scene.tail = "\n\n  "

    def write_attrs(node, psk):
        skip = {"type","children","parent","psk","i3d_name","namespace","sha","id","slotCount","path"}
        for key, value in psk.items():
            if key in skip:
                continue
            if key in ("translation","rotation","scale","skinBindNodeIds"):
                node.set(key, to_str(value))
                continue
            if key == "materials":
                if value:
                    node.set("materialIds", ",".join(str(x) for x in value))
                continue
            node.set(key, to_str(value))
    def build_xml(psk_id, xml_parent):
        psk = by_id[psk_id]
        tag = psk["type"]
        xml_node = ET.SubElement(xml_parent, tag)
        write_attrs(xml_node, psk)

        kids = sorted_children(psk_id)

        # fill gaps
        if kids:
            idxs = [last_seg(path_map.get(cid, "")) for cid in kids]
            lo, hi = min(idxs), max(idxs)
            for missing in range(lo, hi+1):
                if missing not in idxs:
                    xml_dummy(xml_node, psk_id, missing)
            kids = sorted_children(psk_id)

        # build children
        for cid in kids:
            if cid not in by_id:
                xml_dummy(xml_node, psk_id, last_seg(path_map.get(cid, "")))
            else:
                build_xml(cid, xml_node)

        return xml_node

    for rid in roots:
        build_xml(rid, scene)

    indent2(scene)

def indent2(elem, level=0):
    i = "\n" + "  " * level
    if len(elem):
        # element has children
        if not elem.text or not elem.text.strip():
            elem.text = i + "  "
        for child in elem:
            indent(child, level + 1)
        if not elem.tail or not elem.tail.strip():
            elem.tail = i
    else:
        # element has no children
        if not elem.text or not elem.text.strip():
            elem.text = ""
        if not elem.tail or not elem.tail.strip():
            elem.tail = i

def indent(elem, level=0):
    if elem.tag == "Export":
        elem.tail = "\n" + level*" "
        return
    indent_str = "\n" + level*"  "
    child_indent_str = "\n" + (level+1)*"  "
    if len(elem):
        print("there is len")
        if not elem.text or not elem.text.strip():
            elem.text = child_indent_str
        for child in elem:
            indent(child, level+1)
        if not elem.tail or not elem.tail.strip():
            elem.tail = indent_str
    else:
        print("there is NOT len")
        # Empty element: align closing tag with opening tag
        if not elem.text or not elem.text.strip():
            elem.text = indent_str  # ← use level, not level+1
        if not elem.tail or not elem.tail.strip():
            elem.tail = indent_str
    return

def write_i3d_footer(root, output_path: str):
    #indent(root)
    root.tail = "\n"
    xml_bytes = ET.tostring(root, encoding="iso-8859-1")
    # print(xml_bytes)
    xml_text = xml_bytes.decode("iso-8859-1")
    # print(xml_text)
    # Ensure CRLF everywhere
    xml_text = xml_text.replace("\n", "\r\n")
    xml_text = xml_text.replace("<i3D", "\n<i3D", 1)

    with open(output_path, "w", encoding="iso-8859-1", newline="") as f:
        f.write(xml_text)

    print(f"[INFO] I3D written to: {output_path}")
    return
# ----------------------------------------------------------------------
# Unified generator
# ----------------------------------------------------------------------

def generate_i3d(output_path: str,
                 pfk_list=None,
                 pmk_list=None,
                 psk_list=None,
                 starting_node_id: int = 1):
    """
    Unified I3D generator.
    - Writes header (<i3D> + <Asset>).
    - Writes <Files>, <Materials>, <Scene>.
    - Does NOT touch <Shapes> (geometry is a late-stage concern).
    """

    i3d_name = os.path.basename(output_path)
    root = write_i3d_header(i3d_name)
    write_files_block(root)
    write_materials_block(root)
    write_shapes_block(root)
    write_scene_block(root)
    write_i3d_footer(root, output_path)
    return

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
    Removes Blender prefix, PMK/PSK suffix, and junk.
    Returns the descriptive core name.
    """
    name = name.strip()

    name = re.sub(r'^\d+(\.\d+)*[-_]', '', name)
    name = re.sub(r'[_-]{1,2}[0-9A-Fa-f]{4}$', '', name)

    return name.strip()

def resolve_identity(name, registry_type, use_local=False):
    """
    Resolve identity key + core name for PMK / PSK / PFK.
    registry_type: "PMK", "PSK", "PFK"
    use_local: True = use LOCAL registry, False = use GLOBAL registry
    """

    # Select registry + field name
    if registry_type == "PMK":
        reg = LOCAL_PMK if use_local else GLOBAL_PMK
        field = "materialName"

    elif registry_type == "PSK":
        reg = LOCAL_PSK if use_local else GLOBAL_PSK
        field = "name" 

    elif registry_type == "PFK":
        reg = LOCAL_PFK if use_local else GLOBAL_PFK
        field = "fileName"

    else:
        raise ValueError(f"Unknown registry type: {registry_type}")
    print(f"name = {name}")
    # Extract suffix + core name
    suffix = extract_suffix(name)
    core   = extract_core_name(name)
    print(f"core, suffix = {core}, {suffix}")
    # 1. Suffix match (fast path)
    if suffix and suffix in reg:
        return suffix, core

    # 2. Core name match (slow path)
    for file_name, entries in reg.items():
        for key, info in entries.items():
            print(f"registry name = {info.get('name')}")
            print(f"core = '{core}'  registry = '{info.get('name')}'")
            if info.get(field) == core:
                return key, core

    # 3. No match
    return None, core

def update_registry_name_if_changed(identity_key: str, core_name: str, registry: dict, name_field: str):
    """
    Updates registry[name_field] if modder changed descriptive name.
    name_field = 'materialName' or 'nodeName'
    """

    stored = registry[identity_key].get(name_field, "")
    print(f"core_name, stored = {core_name}, {stored}")
    if stored != core_name:
        registry[identity_key][name_field] = core_name
        print(f"[INFO] Updated registry {identity_key} {name_field} → '{core_name}'")

def rename_materials_with_pmk(i3d_path):
    print("\n=== MATERIAL RENAME USING PMK SUFFIX ===")
    global GLOBAL_PMK

    # 1. Load the I3D file into memory as a blob
    i3d_blob = load_i3d_blob(i3d_path)

    # 2. Parse the blob into an XML tree
    #root = ET.fromstring(i3d_blob)

    # 3. Select all <Material> nodes using your existing reader
    material_nodes, _, root = read_i3d_element(
        i3d_blob,
        element_name="Materials",
        element_select="-r"
    )
    print(f"material_nodes = {material_nodes}")
    renamed_count = 0
    skipped_count = 0

    # 4. Rename each material
    for mat in material_nodes:
        raw_name = mat.get("name", "").strip()
        if not raw_name:
            skipped_count += 1
            continue
        print(f"raw_name = {raw_name}")
        # Resolve identity using your existing helper
        identity_key, core_name = resolve_identity(raw_name, "PMK")
        print(f"identity_key, core_name = {identity_key}, {core_name}")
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
        print(f"new_name= {new_name}")
        # Apply rename
        mat.set("name", new_name)
        renamed_count += 1

    # 5. Save updated I3D using your new write function
    write_i3d_blob(root, i3d_path)

    # 6. Save updated PMK registry
    save_regs()

    print(f"[INFO] Materials renamed: {renamed_count}")
    print(f"[INFO] Materials skipped: {skipped_count}")
    print(f"[INFO] Global PMK registry updated: {GLOBAL_YAML}/mm_global.yaml")
    print(f"[INFO] Local PMK registry updated: {LOCAL_YAML}//mm_global.yaml")
    print("[DONE] Material rename complete.\n")

def rename_nodes_with_psk(i3d_path):
    print("\n=== NODE RENAME USING PSK SUFFIX ===")
    global GLOBAL_PSK

    # 1. Load I3D blob
    i3d_blob = load_i3d_blob(i3d_path)

    # 2. Parse blob
    # root = ET.fromstring(i3d_blob)

    # 3. Extract ONLY <Scene> nodes
    scene_nodes, i3d_name, root = read_i3d_element(
        i3d_blob,
        element_name="Scene",
        element_select="-r",
        record_flag=False
    )
    print(f"scene_nodes = {scene_nodes}")
    renamed_count = 0
    skipped_count = 0

    # 4. Rename each node inside <Scene>
    for node in scene_nodes:
        raw_name = node.get("name", "").strip()
        print(f"raw_name = {raw_name}")
        if not raw_name:
            skipped_count += 1
            continue

        # Resolve identity
        identity_key, core_name = resolve_identity(raw_name, "PSK")
        print(f"identity_key, core_name = {identity_key}, {core_name}")
        if not identity_key:
            skipped_count += 1
            continue

        # Update registry descriptive name if changed
        update_registry_name_if_changed(
            identity_key,
            core_name,
            GLOBAL_PSK[i3d_name],
            "name"
        )

        # Build deterministic name
        new_name = f"{core_name}__{identity_key}"

        # Apply rename
        node.set("name", new_name)
        renamed_count += 1

    # 5. Save updated I3D
    write_i3d_blob(root, i3d_path)

    # 6. Save updated registry
    save_regs()

    print(f"[INFO] Nodes renamed: {renamed_count}")
    print(f"[INFO] Nodes skipped: {skipped_count}")
    print(f"[INFO] Global PMK registry updated: {GLOBAL_YAML}/mm_global.yaml")
    print(f"[INFO] Local PMK registry updated: {LOCAL_YAML}//mm_global.yaml")
    print("[DONE] Node rename complete.\n")

def ingest_blob(i3d_blob, i3d_path, namespace):
    global total_materials
    global total_pmks
    global new_pmks
    global total_material_files
    global resolved_material_files
    global unresolved_material_files
    global new_pfks
    global reused_pfks
    global total_psks
    global new_psks
    global reused_psks

    print(f"i3d_path = {i3d_path}")
    _, i3d_sha = png_this(i3d_path)
    print(f"i3d_sha = {i3d_sha}")
    # ---------------------------------------------------------
    # READ <Files> AND BUILD LOCAL fileId → PFk LOOKUP
    # ---------------------------------------------------------
    file_nodes, _, root = read_i3d_element(
        i3d_blob,
        element_name="Files",
        element_select="-x"
    )

    fileid_to_pfk_local = {}
    print("ingest_blob")
    # print(f"file_nodes = {file_nodes}")
    for file_node in file_nodes:
        total_material_files += 1
        # print("ingest_blob loop")

        file_id = file_node.attrib.get("fileId")
        filename = file_node.attrib.get("filename")
        print(f"filename = {filename}")
        # print(f"i3d_path = {i3d_path}")
        # ------------------------------------------------------------
        # 1. First attempt: resolve filename as namespace token
        # ------------------------------------------------------------
        file_abs_path, file_namespace, _ = resolve_path(filename, i3d_path)
        print(f"file_abs_path =  {file_abs_path}")
        print(f"file_namespace = {file_namespace}")

        # ------------------------------------------------------------
        # 2a. If namespace indicates broken → try relative to I3D
        # ------------------------------------------------------------

        # ------------------------------------------------------------
        # 2b. If filename does not resolve
        # ------------------------------------------------------------
        if file_abs_path is None:
            unresolved_material_files += 1
            print(f"[ERROR] Cannot resolve filename='{filename}'")
            pfk = f"????:{filename}"
            fileid_to_pfk_local[file_id] = pfk
            continue

        # ------------------------------------------------------------
        # 3. Now verify material file (folder or archive)
        # ------------------------------------------------------------
        resolved_path, sha = png_this(file_abs_path)
        if resolved_path is None:
            unresolved_material_files += 1
            print(f"[ERROR] Cannot find material file at '{file_abs_path}'")
            pfk = f"????:{filename}"
        else:
            resolved_material_files += 1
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
    records, _, root = read_i3d_element(
        i3d_blob,
        element_name="Materials",
        element_select="-x"
    )
    # print(f"records = {records}")
    materialid_to_pmk_local = {}
    for material in records:
        if material.tag != "Material":
            continue
        total_materials += 1
        mat_id = material.attrib.get("materialId")
        print(f"Processing material: {mat_id}")
        pmk, is_new = process_material(material, local_pfk_lookup, namespace)
        if pmk is None:
            continue
        materialid_to_pmk_local[mat_id] = pmk
        total_pmks += 1
        if is_new:
            new_pmks += 1
        print(f"[INFO] PMK {pmk} for material {material.attrib.get('name')} (id={material.attrib.get('materialId')})")

    def local_material_lookup(mid):
        return materialid_to_pmk_local.get(mid, "????")

    # ---------------------------------------------------------
    # READ <Scene> AND PROCESS EACH NODE INTO PSKs
    # ---------------------------------------------------------
    records, i3d_name, root = read_i3d_element(
        i3d_blob,
        element_name="Scene",
        element_select="-xr",
        record_flag=True
    )
    # print(f"records = {records}")
    path_to_psk = {}
    nodeid_to_psk_local = {}
    print("Build PSK")
    for rec in records:
        print(f"rec = {rec}")
        node = rec["element"]
        node_id = node.attrib.get("nodeId")
        node_path = rec["node_path"]
        print(f"TYPE={node.tag}  NAME={node.attrib.get('name')}  node_path={node_path}")
        psk, is_new = psk_process_node(
            node,
            node_path,
            namespace,
            path_to_psk,
            local_material_lookup,
            i3d_name,
            i3d_sha
        )
        if psk is None:
            continue
        nodeid_to_psk_local[node_id] = psk
        total_psks += 1
        if is_new:
            new_psks += 1
        else:
            reused_psks += 1
    def local_psk_lookup(nid):
        return nodeid_to_psk_local.get(nid, "????")

    psk_finalize_hierarchy(records, path_to_psk, local_psk_lookup, i3d_name)

def sweep_i3ds(root):
    """
    Unified I3D ingestion:
        - filesystem directories
        - filesystem .zip archives
        - internal ZIP paths ($mods/<modname>/<internal_path>)
    """
    global total_material_files
    global resolved_material_files
    global unresolved_material_files
    global new_pfks
    global reused_pfks
    print(f"[INFO] Unified I3D sweep: {root}")
    for abs_path, data in iterate_files(root):
        print("sweep loop")
        print(f"abs_path =  {abs_path}")
        clean, namespace, is_archive  = resolve_path(abs_path)
        print(f"clean =  {clean}")
        print(f"namespace =  {namespace}")
        print(f"is_archive =  {is_archive}")
        print(f"data =  {data}")
        # If this is a texture → ingest it directly
        if clean.lower().endswith((".png", ".dds")):
            print(f"Ingesting material file  {clean}")
            sha, pfk, pfk_is_new = hash_and_ingest(abs_path=clean, namespace=namespace, raw_data=data)
            # print(f"sha =  {sha}")
            # print(f"pfk =  {pfk}")
            if sha is None:
                unresolved_material_files += 1
                print(f"Could not resolve  {clean}")
                continue
            if pfk is None:
                print(f"PFK collision resolution failed for SHA {sha}")
                continue
            if pfk_is_new:
                new_pfks += 1
                total_material_files += 1
                resolved_material_files += 1
            else:
                reused_pfks += 1
                continue
        # Only process I3Ds (regardless of source)
        if not clean.lower().endswith(".i3d"):
            continue
        print(f"[INFO] Scanning I3D: {clean}")
        # Load and ingest I3D
        i3d_blob = load_i3d_blob(clean)
        ingest_blob(i3d_blob, clean, namespace)

# =============================================================================
#  PMK GLOBAL BUILDER
# =============================================================================
def scan_materials(ingest_path):
    global GLOBAL_PFK
    global GLOBAL_PMK
    global GLOBAL_PSK
    global LOCAL_PFK
    global LOCAL_PMK
    global LOCAL_PSK

    print("\n=== BUILD PMK GLOBAL ===")
    start = time.time()
    if not os.path.isdir(DATA):
        print(f"[ERROR] DATA does not exist: {DATA}")
        return

    if 'GLOBAL_PFK' not in globals():
        print(f"[FATAL] Global PFKRegistry missing {GLOBAL_PFK}")
        print("[FATAL] Cannot continue scan without global PFKs.")
        return

    # ---------------------------------------------------------
    # COUNTERS
    # ---------------------------------------------------------
    global total_materials
    global total_pmks
    global new_pmks
    global total_material_files
    global resolved_material_files
    global unresolved_material_files
    global new_pfks
    global reused_pfks
    global total_psks
    global new_psks
    global reused_psks

    total_materials = 0
    total_pmks = 0
    new_pmks = 0
    total_material_files = 0
    resolved_material_files = 0
    unresolved_material_files = 0
    new_pfks = 0
    reused_pfks = 0
    total_psks = 0
    new_psks = 0
    reused_psks = 0

    # ---------------------------------------------------------
    # STREAM ALL I3Ds
    # ---------------------------------------------------------
    sweep_i3ds(ingest_path)
    elapsed = time.time() - start
    print()
    print(f"Scanned {total_materials + total_material_files} material items in {elapsed:.2f} seconds")

    summary = (
        f"Total materials scanned          :{total_materials}\n"
        f"Total PMKs processed             :{total_pmks}\n"
        f"Total PMKs added                 :{new_pmks}\n"
        f"Total material files referenced  :{total_material_files}\n"
        f"Total material files resolved    :{resolved_material_files}\n"
        f"Total material files unresolved  :{unresolved_material_files}\n"
        f"Total PFKs created               :{new_pfks}\n"
        f"Total PFKs reused                :{reused_pfks}\n"
        f"Total PSKs processed             :{total_psks}\n"
        f"Total PSKs added                 :{new_psks}\n"
        f"Total PSKs reused                :{reused_psks}"
    )
    elapsed_strip = f"{elapsed:.2f}".lstrip("0")
    elapsed_time = (f"Elapsed time:                 :{elapsed_strip}")

    title_text = "Summary"

    summary_titles = (
        "=============== SUMMARY ================\n"
        "Total materials scanned         :\n"
        "Total PMKs processed            :\n"
        "Total PMKs added                :\n"
        "Total material files referenced :\n"
        "Total material files resolved   :\n"
        "Total material files unresolved :\n"
        "Total PFKs created              :\n"
        "Total PFKs reused               :\n"
        "Total PSKs processed            :\n"
        "Total PSKs added                :\n"
        "Total PSKs reused               :\n"
        "---------------------------------\n"
        "Elapsed time:                    \n"
        "=================================\n"
    )

    summary_results = (
        f"{total_materials}\n"
        f"{total_pmks}\n"
        f"{new_pmks}\n"
        f"{total_material_files}\n"
        f"{resolved_material_files}\n"
        f"{unresolved_material_files}\n"
        f"{new_pfks}\n"
        f"{reused_pfks}\n"
        f"{total_psks}\n"
        f"{new_psks}\n"
        f"{reused_psks}\n"
    )

    # ---------------------------------------------------------
    # SUMMARY
    # ---------------------------------------------------------
    print("=============== SUMMARY ================")
    print(f"Total materials scanned:            {total_materials}")
    print(f"Total PMKs processed:               {total_pmks}")
    print(f"Total PMKs added:                   {new_pmks}")
    print(f"Total material files referenced:    {total_material_files}")
    print(f"Total material files resolved:      {resolved_material_files}")
    print(f"Total material files unresolved:    {unresolved_material_files}")
    print(f"Total PFKs created:                 {new_pfks}")
    print(f"Total PFKs reused:                  {reused_pfks}")
    print(f"Total PSKs processed:               {total_psks}")
    print(f"Total PSKs added:                   {new_psks}")
    print(f"Total PSKs reused:                  {reused_psks}")
    print("----------------------------------------")
    print(f" Elapsed time:                      {elapsed:.2f}")
    print("========================================")
    
    save_regs()
    return summary, summary_titles, summary_results, elapsed_time, title_text

# Derive the game folder cleanly
GAME = os.path.dirname(DATA.rstrip("/\\"))
# Full path to the EXE containing the PNG resource
EXE_PATH = os.path.join(GAME, "FarmingSimulator2025.exe")
# EXE_PATH = r"C:\Windows\System32\notepad.exe"

print(EXE_PATH)


shell32 = ctypes.WinDLL("shell32", use_last_error=True)

ExtractIconExW = shell32.ExtractIconExW
ExtractIconExW.argtypes = [
    wintypes.LPCWSTR,
    ctypes.c_int,
    ctypes.POINTER(wintypes.HICON),
    ctypes.POINTER(wintypes.HICON),
    ctypes.c_uint
]
ExtractIconExW.restype = ctypes.c_uint


def load_icon_from_exe_into_label2(exe_path, label, index=0):
    large = (wintypes.HICON * 1)()
    small = (wintypes.HICON * 1)()

    ExtractIconExW(exe_path, index, large, small, 1)

    hicon = large[0] or small[0]
    if not hicon:
        print("No icon found in EXE")
        return

    img = QImage.fromHICON(int(hicon))
    pix = QPixmap.fromImage(img)
    label.setPixmap(pix)

def main():
    print(f"MajikModder V{VERSION}")
    print("Starting MajikModder...")

    # rename_materials_with_pmk("START_DIR)
    # rename_nodes_with_psk(START_DIR)
    # build_giants_pmks(START_DIR)
    # generate_i3d(START_DIR)

class UI(QtWidgets.QMainWindow):
    def __init__(self):
            super().__init__()
            script_dir = os.path.dirname(os.path.abspath(__file__))
            ui_path = os.path.join(script_dir, "main.ui")
            uic.loadUi(ui_path, self)
            self.labelVersion.setText(f" v{VERSION} ")
            logo_image_path = "D:/Pictures/websites/majiksunshine_animation.gif"
            self.logoImageLabel.setPixmap(QPixmap(logo_image_path))
            self.FS25ImageLabel.setText("FS25\nCompatible")
            load_icon_from_exe_into_label2(EXE_PATH, self.FS25ImageLabel)
            self.setGameDataButton.clicked.connect(self.setDataDirectory)
            self.setGameModsButton.clicked.connect(self.setModsDirectory)
            self.setMainWorkingButton.clicked.connect(self.setMainDirectory)
            self.setCurrentModButton.clicked.connect(self.setModDirectory)
            self.scan1Button.clicked.connect(self.run_scan_materials)

    def run_scan_materials(self):
        raw = self.scan1Directory.text().strip()
        path = raw.strip('"').strip("'")     # removes both " and '
        self.scanResults.setText("")
        self.scanResults.setStyleSheet("")
        self.Header1label.setText("")
        self.Header1label.setStyleSheet("")
        self.Footer1label.setText("")
        self.Footer1label.setStyleSheet("")
        self.resultsLineTop.setStyleSheet("")
        self.resultsLineBottom.setStyleSheet("")
        summary, summary_titles, summary_results, elapsed_time, title_text = scan_materials(path)
        self.Header1label.setText(title_text)
        self.Footer1label.setText(elapsed_time)
        self.scanResults.setText(summary)
        # self.scanResultsResult.setText(summary_results)
        self.scanResults.setStyleSheet("background-color: #7D0000; color: white;")
        self.Header1label.setStyleSheet("background-color: #7D0000; color: white;")
        self.Footer1label.setStyleSheet("background-color: #7D0000; color: white;")
        self.resultsLineTop.setStyleSheet("background-color: white;")
        self.resultsLineBottom.setStyleSheet("background-color: white;")

    def setDataDirectory(self):
        raw = self.setGameDataDirectory.text().strip()
        path = raw.strip('"').strip("'")
        # store it, validate it, whatever you need
        self.DATA = path

    def setModsDirectory(self):
        raw = self.setGameModsDirectory.text().strip()
        path = raw.strip('"').strip("'")
        # store it, validate it, whatever you need
        self.MODS = path

    def setMainDirectory(self):
        raw = self.setMainWorkingDirectory.text().strip()
        path = raw.strip('"').strip("'")
        # store it, validate it, whatever you need
        self.LOCAL_MODS = path

    def setModDirectory(self):
        raw = self.setCurrentModName.text().strip()
        path = raw.strip('"').strip("'")
        # store it, validate it, whatever you need
        self.MOD_NAME = path

if __name__ == "__main__":
    main()

    app = QtWidgets.QApplication(sys.argv)
    window = UI()
    window.show()
    sys.exit(app.exec())
