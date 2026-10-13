# engine.py

import os
import hashlib
import json
import zipfile
import time
import re
import xml.etree.ElementTree as ET
import secrets
import re
from _registry import Registry

from _env import startup, init_mod_env
from _yaml import load_yaml, save_yaml

class Engine:
    def __init__(self):

        self.env = {}   # environment dictionary (UI will assign this)
        self.registry = Registry()   # You already created this
        self.ui = None
        self.total_materials = 0
        self.total_pmks = 0
        self.new_pmks = 0

        self.total_material_files = 0
        self.resolved_material_files = 0
        self.unresolved_material_files = 0

        self.new_pfks = 0
        self.reused_pfks = 0

        self.total_psks = 0
        self.new_psks = 0
        self.reused_psks = 0

        # from pfk_builder import hash_and_ingest
        # from pmk_builder import load_i3d_blob
        # from Majik_mapper import iterate_files, read_i3d_element

    # ---------------------------------------------------------
    # ENTRY POINTS (top-level flow)
    # ---------------------------------------------------------

    # =============================================================================
    #  PMK GLOBAL BUILDER
    # =============================================================================
    def scan_materials(self, ingest_path):
            print("\n=== BUILD PMK GLOBAL ===")
            start = time.time()
            data_dir = self.env.get("DATA") if self.env else None
            if not data_dir or not os.path.isdir(data_dir):
                print(f"[ERROR] DATA does not exist: {data_dir}")
                return

            if not hasattr(self.registry, 'GLOBAL_PFK') or self.registry.GLOBAL_PFK is None:
                print(f"[FATAL] Global PFKRegistry missing")
                print("[FATAL] Cannot continue scan without global PFKs.")
                return

            # ---------------------------------------------------------
            # COUNTERS
            # ---------------------------------------------------------
            self.total_materials = 0
            self.total_pmks = 0
            self.new_pmks = 0
            self.total_material_files = 0
            self.resolved_material_files = 0
            self.unresolved_material_files = 0
            self.new_pfks = 0
            self.reused_pfks = 0
            self.total_psks = 0
            self.new_psks = 0
            self.reused_psks = 0

            # ---------------------------------------------------------
            # STREAM ALL I3Ds
            # ---------------------------------------------------------
            self.sweep_i3ds(ingest_path)
            elapsed = time.time() - start
            print()
            print(f"Scanned {self.total_materials + self.total_material_files} material items in {elapsed:.2f} seconds")

            summary = (
                f"Total materials scanned          :{self.total_materials}\n"
                f"Total PMKs processed             :{self.total_pmks}\n"
                f"Total PMKs added                 :{self.new_pmks}\n"
                f"Total material files referenced  :{self.total_material_files}\n"
                f"Total material files resolved    :{self.resolved_material_files}\n"
                f"Total material files unresolved  :{self.unresolved_material_files}\n"
                f"Total PFKs created               :{self.new_pfks}\n"
                f"Total PFKs reused                :{self.reused_pfks}\n"
                f"Total PSKs processed             :{self.total_psks}\n"
                f"Total PSKs added                 :{self.new_psks}\n"
                f"Total PSKs reused                :{self.reused_psks}"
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
                f"{self.total_materials}\n"
                f"{self.total_pmks}\n"
                f"{self.new_pmks}\n"
                f"{self.total_material_files}\n"
                f"{self.resolved_material_files}\n"
                f"{self.unresolved_material_files}\n"
                f"{self.new_pfks}\n"
                f"{self.reused_pfks}\n"
                f"{self.total_psks}\n"
                f"{self.new_psks}\n"
                f"{self.reused_psks}\n"
            )

            # ---------------------------------------------------------
            # SUMMARY
            # ---------------------------------------------------------
            print("=============== SUMMARY ================")
            print(f"Total materials scanned:            {self.total_materials}")
            print(f"Total PMKs processed:               {self.total_pmks}")
            print(f"Total PMKs added:                   {self.new_pmks}")
            print(f"Total material files referenced:    {self.total_material_files}")
            print(f"Total material files resolved:      {self.resolved_material_files}")
            print(f"Total material files unresolved:    {self.unresolved_material_files}")
            print(f"Total PFKs created:                 {self.new_pfks}")
            print(f"Total PFKs reused:                  {self.reused_pfks}")
            print(f"Total PSKs processed:               {self.total_psks}")
            print(f"Total PSKs added:                   {self.new_psks}")
            print(f"Total PSKs reused:                  {self.reused_psks}")
            print("----------------------------------------")
            print(f" Elapsed time:                      {elapsed:.2f}")
            print("========================================")
            
            self.save_regs()
            return summary, summary_titles, summary_results, elapsed_time, title_text

    def sweep_i3ds(self, root):
            """
            Unified I3D ingestion:
                - filesystem directories
                - filesystem .zip archives
                - internal ZIP paths ($mods/<modname>/<internal_path>)
            """
            # print(f"[INFO] Unified I3D sweep: {root}")
            for abs_path, data in self.iterate_files(root):
                # print("sweep loop")
                # print(f"abs_path =  {abs_path}")
                clean, namespace, is_archive  = self.resolve_path(abs_path)
                # print(f"clean =  {clean}")
                # print(f"namespace =  {namespace}")
                # print(f"is_archive =  {is_archive}")
                # print(f"data =  {data}")
                # If this is a texture → ingest it directly
                if clean.lower().endswith((".png", ".dds")):
                    # print(f"Ingesting material file  {clean}")
                    sha, pfk, pfk_is_new = self.hash_and_ingest(abs_path=clean, namespace=namespace, raw_data=data)
                    # print(f"sha =  {sha}")
                    # print(f"pfk =  {pfk}")
                    if sha is None:
                        self.unresolved_material_files += 1
                        print(f"Could not resolve  {clean}")
                        continue
                    if pfk is None:
                        print(f"PFK collision resolution failed for SHA {sha}")
                        continue
                    if pfk_is_new:
                        self.new_pfks += 1
                        self.total_material_files += 1
                        self.resolved_material_files += 1
                    else:
                        self.reused_pfks += 1
                        continue
                # Only process I3Ds (regardless of source)
                if not clean.lower().endswith(".i3d"):
                    continue
                print(f"[INFO] Scanning I3D: {clean}")
                # Load and ingest I3D
                i3d_blob = self.load_i3d_blob(clean)
                self.ingest_blob(i3d_blob, clean, namespace)

    def ingest_blob(self, i3d_blob, i3d_path, namespace):
            # print(f"i3d_path = {i3d_path}")
            if self.ui and hasattr(self.ui, 'i3dSelect'):
                self.ui.i3dSelect.blockSignals(True)

            _, i3d_sha = self.png_this(i3d_path)
            # print(f"i3d_sha = {i3d_sha}")
            # ---------------------------------------------------------
            # READ <Files> AND BUILD LOCAL fileId → PFk LOOKUP
            # ---------------------------------------------------------
            file_nodes, _, root = self.read_i3d_element(
                i3d_blob,
                element_name="Files",
                element_select="-x"
            )

            fileid_to_pfk_local = {}
            print("ingest_blob")
            # print(f"file_nodes = {file_nodes}")
            for file_node in file_nodes:
                self.total_material_files += 1
                # print("ingest_blob loop")

                file_id = file_node.attrib.get("fileId")
                filename = file_node.attrib.get("filename")
                # print(f"filename = {filename}")
                # print(f"i3d_path = {i3d_path}")
                # ------------------------------------------------------------
                # 1. First attempt: resolve filename as namespace token
                # ------------------------------------------------------------
                file_abs_path, file_namespace, _ = self.resolve_path(filename, i3d_path)
                # print(f"file_abs_path =  {file_abs_path}")
                # print(f"file_namespace = {file_namespace}")

                # ------------------------------------------------------------
                # 2a. If namespace indicates broken → try relative to I3D
                # ------------------------------------------------------------

                # ------------------------------------------------------------
                # 2b. If filename does not resolve
                # ------------------------------------------------------------
                if file_abs_path is None:
                    self.unresolved_material_files += 1
                    print(f"[ERROR] Cannot resolve filename='{filename}'")
                    pfk = f"????:{filename}"
                    fileid_to_pfk_local[file_id] = pfk
                    continue

                # ------------------------------------------------------------
                # 3. Now verify material file (folder or archive)
                # ------------------------------------------------------------
                resolved_path, sha = self.png_this(file_abs_path)
                if resolved_path is None:
                    self.unresolved_material_files += 1
                    print(f"[ERROR] Cannot find material file at '{file_abs_path}'")
                    pfk = f"????:{filename}"
                else:
                    self.resolved_material_files += 1
                    pfk, pfk_is_new = self.pfk_lookup_or_create(sha)
                    if pfk:
                        if pfk_is_new:
                            self.new_pfks += 1
                            print(f"[INFO] New PFK discovered for '{filename}' (sha={sha})")
                            self.pfk_ingest_file(pfk, sha, file_namespace)
                        else:
                            self.reused_pfks += 1
                fileid_to_pfk_local[file_id] = pfk

            def local_pfk_lookup(fid):
                return fileid_to_pfk_local.get(fid, "????")

            # ---------------------------------------------------------
            # READ <Materials> AND PROCESS EACH <Material>
            # ---------------------------------------------------------
            records, _, root = self.read_i3d_element(
                i3d_blob,
                element_name="Materials",
                element_select="-x"
            )
            # print(f"records = {records}")
            materialid_to_pmk_local = {}
            for material in records:
                if material.tag != "Material":
                    continue
                self.total_materials += 1
                mat_id = material.attrib.get("materialId")
                print(f"Processing material: {mat_id}")
                pmk, is_new = self.process_material(material, local_pfk_lookup, namespace)
                if pmk is None:
                    continue
                materialid_to_pmk_local[mat_id] = pmk
                self.total_pmks += 1
                if is_new:
                    self.new_pmks += 1
                print(f"[INFO] PMK {pmk} for material {material.attrib.get('name')} (id={material.attrib.get('materialId')})")

            def local_material_lookup(mid):
                return materialid_to_pmk_local.get(mid, "????")

            # ---------------------------------------------------------
            # READ <Scene> AND PROCESS EACH NODE INTO PSKs
            # ---------------------------------------------------------
            records, i3d_name, root = self.read_i3d_element(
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
                # print(f"rec = {rec}")
                node = rec["element"]
                node_id = node.attrib.get("nodeId")
                node_path = rec["node_path"]
                print(f"NODE_TAG={node.tag}  NAME={node.attrib.get('name')}  node_path={node_path}")
                psk, is_new = self.psk_process_node(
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
                self.total_psks += 1
                if is_new:
                    self.new_psks += 1
                else:
                    self.reused_psks += 1
            def local_psk_lookup(nid):
                return nodeid_to_psk_local.get(nid, "????")
            if self.ui and hasattr(self.ui, 'i3dSelect'):
                self.ui.i3dSelect.blockSignals(False)
            self.psk_finalize_hierarchy(records, path_to_psk, local_psk_lookup, i3d_name)

    # ---------------------------------------------------------
    # PRIMARY PROCESSORS (called directly by ingest_blob)
    # ---------------------------------------------------------
    def pfk_ingest_file(self, pfk, sha, namespace):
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
            entry = self.registry.GLOBAL_PFK.setdefault(pfk, {"sha1": sha, "source": []})
            # Sanity check
            if entry["sha1"] != sha:
                raise RuntimeError(f"PFK {pfk} has conflicting SHA1 values!")
            
            start_dir = self.env.get("START_DIR") if self.env else None
            mod_repo = self.env.get("MOD_REPO") if self.env else None
            if start_dir and mod_repo and start_dir == mod_repo:
                self.registry.MOD_PFK[pfk] = entry

            source = entry["source"]

            # --------------------------------------------------------------
            # 2. Append if not already present
            # --------------------------------------------------------------
            if namespace not in source:
                source.append(namespace)

            # --------------------------------------------------------------
            # 3. Sort by authority ($data → $mats → $mods → $repo)
            # --------------------------------------------------------------
            source.sort(key=self.authority_key)

    def process_material(self, material_element, pfk_lookup_func, namespace):
            identity = self.build_pmk_identity(material_element, pfk_lookup_func)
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
            sha, pmk, is_new = self.hash_pmk(identity)
            if not is_new:
                # Existing PMK → reuse global entry
                entry = self.registry.GLOBAL_PMK[pmk]
                # Ensure source is a list
                if isinstance(entry["source"], str):
                    entry["source"] = [entry["source"]]
                # Append namespace if new
                if namespace not in entry["source"]:
                    entry["source"].append(namespace)
                    entry["source"].sort(key=self.authority_key)
                start_dir = self.env.get("START_DIR") if self.env else None
                mod_repo = self.env.get("MOD_REPO") if self.env else None
                if start_dir and mod_repo and start_dir == mod_repo:
                    self.registry.MOD_PMK[pmk] = entry
                return pmk, is_new

            entry = self.build_pmk_entry(
                material_element,
                identity,
                pmk,
                sha,
                namespace
            )
            self.registry.GLOBAL_PMK[pmk] = entry
            start_dir = self.env.get("START_DIR") if self.env else None
            mod_repo = self.env.get("MOD_REPO") if self.env else None
            if start_dir and mod_repo and start_dir == mod_repo:
                self.registry.MOD_PMK[pmk] = entry

            return pmk, is_new

    def hash_and_ingest(self, abs_path=None, namespace=None, raw_data=None, tag=None):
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
                resolved_path = self.resolve_path(abs_path)[0]
                abs_path = self.png_this(resolved_path)[0]
                if abs_path is not None:
                    sha = self.hash_file(abs_path)
                    if sha is None:
                        return None, None
            else:
                raise RuntimeError("hash_and_ingest() requires either abs_path or raw_data")
            if abs_path is None:
                return None, None

            # ---------------------------------------------------------
            # 2. Lookup or create PFK entry
            # ---------------------------------------------------------
            pfk, pfk_is_new = self.pfk_lookup_or_create(sha)
            if pfk is None:
                return sha, None

            # ---------------------------------------------------------
            # 3. Ingest logical path using the ingestion engine
            # ---------------------------------------------------------
            
            # print(f"pfk =  {pfk}")
            # print(f"sha =  {sha}")
            # print(f"namespace =  {namespace}")
            self.pfk_ingest_file(
                pfk=pfk,
                sha=sha,
                namespace=namespace
            )
            return sha, pfk, pfk_is_new

    def build_pmk_identity(self, material_element, pfk_lookup_func):
        identity = {"parameters": {}}  # always present
        # Material tag parameters (XMK parameters)
        for attr, val in material_element.attrib.items():
            if attr in ("materialId", "name"):
                continue
            if attr == "customShaderId":
                identity["shader"] = pfk_lookup_func(val)
                continue
            normalize_func = self.normalize_value if hasattr(self, "normalize_value") else normalize_value
            identity["parameters"][attr] = normalize_func(val)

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
                    normalize_func = self.normalize_value if hasattr(self, "normalize_value") else normalize_value
                    identity["parameters"][name] = normalize_func(child.attrib["value"])
                continue
        return identity

    def hash_pmk(self, identity_blob):
        serialized = json.dumps(identity_blob, sort_keys=True)
        sha = hashlib.sha1(serialized.encode("utf-8")).hexdigest()
        pmk = sha[0:4].upper()
        print(f"[PMK] SHA={sha} initial PMK={pmk}")

        global_pmk = self.registry.GLOBAL_PMK if hasattr(self, "registry") and hasattr(self.registry, "GLOBAL_PMK") else self.GLOBAL_PMK

        i = 0
        while pmk in global_pmk:
            existing_sha = global_pmk[pmk]["sha1"]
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

    def psk_assign_id40(self, identity):
        """
        Assign id40 + psk.
        Reuse id40 if (i3d_name, name, path_str) match an existing PSK.
        """
        i3d_name = identity["i3d_name"]
        name     = identity["name"]
        path_str = identity["path_str"]

        global_psk = self.registry.GLOBAL_PSK if hasattr(self, "registry") and hasattr(self.registry, "GLOBAL_PSK") else self.GLOBAL_PSK

        # Check for existing PSK
        for i3d_key, psk_dict in global_psk.items():
            if isinstance(psk_dict, dict):
                for psk_key, entry in psk_dict.items():
                    if isinstance(entry, dict) and (
                        entry.get("i3d_name") == i3d_name and
                        entry.get("name")     == name and
                        entry.get("path")     == path_str
                    ):
                        return entry["id"], psk_key, False

        # New PSK
        id40 = secrets.token_hex(20).upper()
        psk  = id40[:4]

        # Collision resolution across all stored PSK keys
        all_psks = set()
        for psk_dict in global_psk.values():
            if isinstance(psk_dict, dict):
                all_psks.update(psk_dict.keys())

        i = 0
        while psk in all_psks:
            i += 1
            if i + 4 > len(id40):
                raise RuntimeError(f"PSK collision resolution failed for ID40 {id40}")
            psk = id40[i:i+4]

        return id40, psk, True


    def psk_build_entry(self, identity, id40, psk):
        """
        Build the final PSK entry dict.
        """
        entry = {
            "id": id40,
            "psk": psk,
            "i3d_name": identity["i3d_name"],
            "namespace": identity["namespace"],
            "sha": identity["sha"],  # SHA of the I3D file
            "name": identity["name"],
            "node_tag": identity["node_tag"],
            "path": identity["path_str"],
            "raw_path": identity["path"],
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

    def psk_build_identity(self, node, path, namespace, local_material_lookup, i3d_name, sha):
        """
        Build the identity blob for a node.
        This is NOT hashed. It is stored directly under id40.
        """
        name = node.attrib.get("name", "")
        shape_id = node.attrib.get("shapeId")
        path_str = self.compact_path(path) if hasattr(self, "compact_path") else compact_path(path)
        raw_path_str = ",".join(map(str, path))
        # print(f"path = {path}, path_str = {path_str}")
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
            "node_tag": node.tag,
            "shapeId": shape_id,
            "path_str": path_str,
            "path": raw_path_str,
            "namespace": namespace,
            "translation": translation,
            "rotation": rotation,
            "scale": scale,
            "misc_attrs": misc_attrs,
            "slot_count": slot_count,
            "pmks": pmks,
        }

    def psk_finalize_hierarchy(self, records, path_to_psk, local_psk_lookup, i3d_name):
            """
            Fill parent/children references after all nodes are processed.
            PSKs are grouped by i3d_name, so hierarchy must update inside that group.
            """
            global_psk = self.registry.GLOBAL_PSK if hasattr(self, "registry") and hasattr(self.registry, "GLOBAL_PSK") else self.GLOBAL_PSK
            mod_psk = self.registry.MOD_PSK if hasattr(self, "registry") and hasattr(self.registry, "MOD_PSK") else self.MOD_PSK

            # Safety: ensure group exists
            if i3d_name not in global_psk:
                raise RuntimeError(f"GLOBAL_PSK missing group for i3d '{i3d_name}'")

            for rec in records:
                node_path = rec["node_path"]
                this_psk = path_to_psk[tuple(node_path)]
                # print(f"node_path = {node_path}, this_psk = {this_psk}\n\n")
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
                global_psk[i3d_name][this_psk]["parent"] = parent_psk
                global_psk[i3d_name][this_psk]["children"] = children
                if psk_ids:
                    global_psk[i3d_name][this_psk]["skinBindNodeIds"] = psk_ids

                # Update LOCAL registry (if present)
                if i3d_name in mod_psk and this_psk in mod_psk[i3d_name]:
                    mod_psk[i3d_name][this_psk]["parent"] = parent_psk
                    mod_psk[i3d_name][this_psk]["children"] = children
                    if psk_ids:
                        mod_psk[i3d_name][this_psk]["skinBindNodeIds"] = psk_ids

    # ---------------------------------------------------------
    # FILE READERS/LOADERS/WRITERS (called directly by ingest_blob)
    # ---------------------------------------------------------

    def read_i3d_element(self, i3d_blob, element_name, element_select=None, record_flag=False):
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
            if self.ui and hasattr(self.ui, 'i3dSelect'):
                # Only add if it's not already in the combobox
                if self.ui.i3dSelect.findText(i3d_name) == -1:
                    self.ui.i3dSelect.addItem(i3d_name)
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

    def iterate_files(self, root):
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
                            yield from self.iterate_files(full_path)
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

    def load_i3d_blob(self, source_path):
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

    # ---------------------------------------------------------
    # LOOKUP & REGISTRY (called by processors)
    # ---------------------------------------------------------

    def pfk_lookup_or_create(self, sha):
            """
            Given a SHA1, return the correct PFk key.
            Handles collision resolution exactly like your existing logic.
            """
            pfk_is_new = False
            # Existing PFk?
            for pfk, info in self.registry.GLOBAL_PFK.items():
                if info.get("sha1") == sha:
                    return pfk, pfk_is_new
            # New PFk
            pfk_is_new = True
            pfk = sha[:4].upper()
            i = 0
            while pfk in self.registry.GLOBAL_PFK and self.registry.GLOBAL_PFK[pfk].get("sha1") != sha:
                i += 1
                if i + 4 > len(sha):
                    raise RuntimeError(f"PFK collision resolution failed for SHA {sha}")
                pfk = sha[i:i+4].upper()
            return pfk, pfk_is_new

    def psk_process_node(self, node, path, namespace, path_to_psk, local_material_lookup, i3d_name, sha):
            """
            Process a single node into GLOBAL_PSK + MOD_PSK.
            Returns psk, is_new.
            """
            identity = self.psk_build_identity(node, path, namespace, local_material_lookup, i3d_name, sha)
            id40, psk, is_new = self.psk_assign_id40(identity)

            global_psk = self.registry.GLOBAL_PSK if hasattr(self, "registry") and hasattr(self.registry, "GLOBAL_PSK") else self.GLOBAL_PSK
            mod_psk = self.registry.MOD_PSK if hasattr(self, "registry") and hasattr(self.registry, "MOD_PSK") else self.MOD_PSK

            if is_new:
                entry = self.psk_build_entry(identity, id40, psk)
                print("***********************************************************************************")
                show_raw_path = entry["raw_path"]
                print(f"raw_path = {show_raw_path}")
                if i3d_name not in global_psk:
                    global_psk[i3d_name] = {}

                global_psk[i3d_name][psk] = entry

            start_dir = self.env.get("START_DIR") if self.env else getattr(self, "START_DIR", None)
            mod_repo = self.env.get("MOD_REPO") if self.env else getattr(self, "MOD_REPO", None)

            if start_dir == mod_repo:
                if i3d_name not in mod_psk:
                    mod_psk[i3d_name] = {}

                mod_psk[i3d_name][psk] = global_psk[i3d_name][psk]

            # Track path → psk mapping
            path_to_psk[tuple(path)] = psk

            return psk, is_new

    # ---------------------------------------------------------
    # PATH & NAMESPACE RESOLUTION (called by lookup & processors)
    # ---------------------------------------------------------
    def resolve_path(self, fname, i3d_path=None):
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
            # print(f"resolve_path() - fname = {fname}, i3d_path = {i3d_path}, clean = {clean}")

            data = self.env.get("DATA") if self.env else None
            mods = self.env.get("MODS") if self.env else None
            mats = self.env.get("MATS") if self.env else None
            mod_repo = self.env.get("MOD_REPO") if self.env else None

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
                abs_path = f"{data}/{rel}" if data else f"/{rel}"
                return abs_path, clean, False

            # ------------------------------------------------------------
            # Case 2: $mods tag
            # ------------------------------------------------------------
            if clean.startswith("$mods/"):
                rel = clean[len("$mods/"):].replace("\\", "/").lstrip("/")
                parts = rel.split("/")
                modname = parts[0]
                internal_path = "/".join(parts[1:])
                abs_path = f"{mods}/{modname}/{internal_path}" if mods else f"/{modname}/{internal_path}"
                is_archive = modname.endswith(".zip")
                return abs_path, clean, is_archive

            # ------------------------------------------------------------
            # Case 3: $mats tag
            # ------------------------------------------------------------
            if clean.startswith("$mats/"):
                rel = clean[len("$mats/"):].replace("\\", "/").lstrip("/")
                abs_path = f"{mats}/{rel}" if mats else f"/{rel}"
                return abs_path, clean, False

            # ------------------------------------------------------------
            # Case 4: $repo tag
            # ------------------------------------------------------------
            if clean.startswith("$repo/"):
                rel = clean[len("$repo/"):].replace("\\", "/").lstrip("/")
                abs_path = f"{mod_repo}/{rel}" if mod_repo else f"/{rel}"
                return abs_path, clean, False

            # ------------------------------------------------------------
            # Case 5: $data path
            # ------------------------------------------------------------
            if data and clean.startswith(data):
                rel = clean[len(data):].replace("\\", "/").lstrip("/")
                namespace = f"$data/{rel}"
                return clean, namespace, False

            # ------------------------------------------------------------
            # Case 6: $mats path
            # ------------------------------------------------------------
            if mats and clean.startswith(mats):
                rel = clean[len(mats):].replace("\\", "/").lstrip("/")
                namespace = f"$mats/{rel}"
                return clean, namespace, False

            # ------------------------------------------------------------
            # Case 7: $mods path
            # ------------------------------------------------------------
            if mods and clean.startswith(mods):
                rel = clean[len(mods):].replace("\\", "/").lstrip("/")
                parts = rel.split("/")
                modname = parts[0]
                internal = "/".join(parts[1:])
                namespace = f"$mods/{modname}/{internal}"
                is_archive = modname.endswith(".zip")
                return clean, namespace, is_archive

            # ------------------------------------------------------------
            # Case 8: $repo path (absolute)
            # ------------------------------------------------------------
            if mod_repo and clean.startswith(mod_repo):
                rel = clean[len(mod_repo):].replace("\\", "/").lstrip("/")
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
                # print(f"resolve_path() i3d resovler")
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
                    namespace = self.resolve_namespace(abs_path, rel)
                    # print(f" resovle_path() 'if' loop - abs_path = {abs_path}, namespace = {namespace}")
                    return abs_path, namespace, True

                # Folder-anchored i3d
                else:
                    i3d_dir = os.path.dirname(base)
                    rel = clean.lstrip("/")
                    abs_path = f"{i3d_dir}/{rel}"
                    namespace = self.resolve_namespace(abs_path, rel)
                    # print(f" resovle_path() 'else' loop - abs_path = {abs_path}, namespace = {namespace}")
                    return abs_path, namespace, False

            # ------------------------------------------------------------
            # Case 11: unanchored relative path (no i3d_path provided)
            # ------------------------------------------------------------
            # At this point:
            # - clean is NOT tokenized
            # - clean is NOT absolute
            # - clean is NOT rooted under DATA/MODS/MATS/REPO
            # - clean does NOT contain "../"
            # - i3d_path is None
            # - Therefore clean cannot be resolved; return normalized
            rel = clean.lstrip("/")
            namespace = f"$local/{rel}"
            return clean, namespace, False

    def png_this(self, abs_path, prefer_dds=False, prefer_i3d=False, force_dds=False):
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
                    data = self.read_zip_file(zip_path, internal)
                    if not data:
                        return None, None
                    sha = self.sha1_bytes(data)
                    return abs_path, sha

                # --------------------------------------------------------
                # I3D scene file inside archive (direct hash)
                # --------------------------------------------------------
                if internal.lower().endswith(".i3d"):
                    data = self.read_zip_file(zip_path, internal)
                    if not data:
                        return None, None
                    sha = self.sha1_bytes(data)
                    return abs_path, sha

                # --------------------------------------------------------
                # PNG/DDS inside archive (full logic)
                # --------------------------------------------------------
                stem, ext = os.path.splitext(internal)
                png_internal = stem + ".png"
                dds_internal = stem + ".dds"

                png_bytes = self.read_zip_file(zip_path, png_internal)
                dds_bytes = self.read_zip_file(zip_path, dds_internal)

                png_sha = self.sha1_bytes(png_bytes) if png_bytes else None
                dds_sha = self.sha1_bytes(dds_bytes) if dds_bytes else None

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
                        chosen_bytes = self.read_zip_file(zip_path, chosen)
                        if chosen_bytes:
                            return abs_path, self.sha1_bytes(chosen_bytes)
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
                return (abs_path, self.hash_file(abs_path)) if os.path.isfile(abs_path) else (None, None)

            # ------------------------------------------------------------
            # I3D scene file on disk (direct hash)
            # ------------------------------------------------------------
            if abs_lower.endswith(".i3d"):
                return (abs_path, self.hash_file(abs_path)) if os.path.isfile(abs_path) else (None, None)

            # PNG/DDS on disk
            stem, ext = os.path.splitext(abs_path)
            png_path = stem + ".png"
            dds_path = stem + ".dds"

            png_size = os.path.getsize(png_path) if os.path.isfile(png_path) else None
            dds_size = os.path.getsize(dds_path) if os.path.isfile(dds_path) else None

            # Force DDS
            if force_dds and dds_size:
                return dds_path, self.hash_file(dds_path)

            # DDS wins if PNG missing
            if dds_size and not png_size:
                return dds_path, self.hash_file(dds_path)

            # PNG wins if DDS missing
            if png_size and not dds_size:
                return png_path, self.hash_file(png_path)

            # Both exist and match size
            if png_size and dds_size and png_size == dds_size:
                return dds_path, self.hash_file(dds_path)

            # Conflict
            if png_size and dds_size and png_size != dds_size:
                if prefer_dds:
                    return dds_path, self.hash_file(dds_path)
                if prefer_i3d:
                    target_path = png_path if ext.lower() == ".png" else dds_path
                    return target_path, self.hash_file(target_path)
                return None, None

            # Nothing found
            return None, None

    # ---------------------------------------------------------
    # HASHING & BLOB PROCESSING (called by processors & lookup)
    # ---------------------------------------------------------

    # ---------------------------------------------------------
    # HIERARCHY FINALIZATION (called at end of ingest_blob)
    # ---------------------------------------------------------

    # ---------------------------------------------------------
    # UTILITY HELPERS (called everywhere)
    # ---------------------------------------------------------

    def save_regs(self):
            global_yaml = self.env.get("GLOBAL_YAML") if self.env else None
            mod_yaml = self.env.get("MOD_YAML") if self.env else None
            mod_name = self.env.get("MOD_NAME", "mod") if self.env else "mod"

            save_yaml(global_yaml, {
                "PFKreg": self.registry.GLOBAL_PFK,
                "PMKreg": self.registry.GLOBAL_PMK,
                "PSKreg": self.registry.GLOBAL_PSK
            })

            save_yaml(mod_yaml, {
                f"{mod_name}_PFKreg": self.registry.MOD_PFK,
                f"{mod_name}_PMKreg": self.registry.MOD_PMK,
                f"{mod_name}_PSKreg": self.registry.MOD_PSK
            })

    def build_pmk_entry(self, material_element, identity_blob, pmk, sha, namespace):
        return {
            "materialName": material_element.attrib.get("name", "UNKNOWN"),
            "sha1": sha,
            "source": namespace,
            "shader": identity_blob.get("shader"),
            "textures": identity_blob.get("textures"),
            "parameters": identity_blob.get("parameters")
        }

    def hash_file(self, abs_path):
        """
        Compute SHA1 for a file. Return None on failure.
        """
        try:
            sha1_file_func = self.sha1_file if hasattr(self, "sha1_file") else sha1_file
            return sha1_file_func(abs_path)
        except Exception as e:
            print(f"[WARN] Failed to hash {abs_path}: {e}")
            return None

    def compact_path(self, path):
        if not path:
            return "0>"
        root = path[0]
        rest = path[1:]
        if not rest:
            return f"{root}>"
        return f'{root}>' + "|".join(str(i) for i in rest)

    def resolve_namespace(self, abs_path, rel):
        abs_path = abs_path.replace("\\", "/")
        
        data = self.env.get("DATA") if self.env else getattr(self, "DATA", None)
        mats = self.env.get("MATS") if self.env else getattr(self, "MATS", None)
        mods = self.env.get("MODS") if self.env else getattr(self, "MODS", None)
        mod_repo = self.env.get("MOD_REPO") if self.env else getattr(self, "MOD_REPO", None)

        if data and abs_path.startswith(data):
            return f"$data/{rel}"
        if mats and abs_path.startswith(mats):
            return f"$mats/{rel}"
        if mods and abs_path.startswith(mods):
            rel_full = abs_path[len(mods):].lstrip("/").replace("\\", "/")
            return f"$mods/{rel_full}"
        if mod_repo and abs_path.startswith(mod_repo):
            return f"$repo/{rel}"
        return rel

    def read_zip_file(self, zip_path, internal_path):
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

    def sha1_bytes(self, data):
        """
        Compute SHA1 hash from raw bytes.
        Returns lowercase hex digest.
        """
        if data is None:
            return None
        return hashlib.sha1(data).hexdigest().lower()

    def normalize_value(self, val):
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


    # --------------------------------------------------------------
    # 3. Sort by authority ($data → $mats → $mods → $repo → $local)
    # --------------------------------------------------------------
    def authority_key(self, ns):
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

    def sha1_file(self, path):
        h = hashlib.sha1()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                h.update(chunk)
        return h.hexdigest()

    def resolve_identity(self, name, registry_type, use_local=False):
        """
        Resolve identity key + core name for PMK / PSK / PFK.
        registry_type: "PMK", "PSK", "PFK"
        use_local: True = use LOCAL registry, False = use GLOBAL registry
        """
        # Select registry + field name from self.registry
        if registry_type == "PMK":
            reg = self.registry.MOD_PMK if use_local else self.registry.GLOBAL_PMK
            field = "materialName"

        elif registry_type == "PSK":
            reg = self.registry.MOD_PSK if use_local else self.registry.GLOBAL_PSK
            field = "name" 

        elif registry_type == "PFK":
            reg = self.registry.MOD_PFK if use_local else self.registry.GLOBAL_PFK
            field = "fileName"

        else:
            raise ValueError(f"Unknown registry type: {registry_type}")

        if reg is None:
            reg = {}

        print(f"name = {name}")
        
        # Extract suffix + core name
        suffix = extract_suffix(name)
        core = extract_core_name(name)
        print(f"core, suffix = {core}, {suffix}")
        
        # 1. Suffix match (fast path)
        if suffix and suffix in reg:
            return suffix, core

        # 2. Core name match (slow path)
        for file_name, entries in reg.items():
            if not isinstance(entries, dict):
                continue
            for key, info in entries.items():
                if not isinstance(info, dict):
                    continue
                print(f"registry name = {info.get(field)}")
                print(f"core = '{core}'  registry = '{info.get(field)}'")
                if info.get(field) == core:
                    return key, core

        # 3. No match
        return None, core

    def extract_suffix(name: str):
        """
        Extracts a 4-hex-digit suffix from a name.
        Example: 'chrome__7D11' → '7D11'
        Example: 'leftFender_A3F9' → 'A3F9'
        """
        if not isinstance(name, str):
            return None
        name = name.strip()
        m = re.search(r'([0-9A-Fa-f]{4})$', name)
        return m.group(1).upper() if m else None

    def extract_core_name(name: str):
        """
        Removes Blender prefix, PMK/PSK suffix, and junk.
        Returns the descriptive core name.
        """
        if not isinstance(name, str):
            return ""
        name = name.strip()
        name = re.sub(r'^\d+(\.\d+)*[-_]', '', name)
        name = re.sub(r'[_-]{1,2}[0-9A-Fa-f]{4}$', '', name)
        return name.strip()

    def update_registry_name_if_changed(self, identity_key: str, core_name: str, registry: dict, name_field: str):
        """
        Updates registry[name_field] if modder changed descriptive name.
        name_field = 'materialName' or 'name'
        """
        if not registry or identity_key not in registry:
            return
            
        stored = registry[identity_key].get(name_field, "")
        print(f"core_name, stored = {core_name}, {stored}")
        if stored != core_name:
            registry[identity_key][name_field] = core_name
            print(f"[INFO] Updated registry {identity_key} {name_field} → '{core_name}'")