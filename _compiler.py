# _compiler.py

import os
import xml.etree.ElementTree as ET

# =============================================================================
# i3d WRITERS
# =============================================================================
# from _compiler import rename_nodes_with_psk
# Inside your UI button handler or event loop:
# rename_nodes_with_psk(target_i3d_path, self.engine)
def rename_nodes_with_psk(i3d_path, engine):
    print("\n=== NODE RENAME USING PSK SUFFIX ===")
    
    # Access global PSK registry via the engine's registry instance
    # (Note: i3d_name will determine which group we look into, but we'll fetch the base containers)
    global_psk = engine.registry.GLOBAL_PSK if hasattr(engine, "registry") else engine.GLOBAL_PSK

    # 1. Load I3D blob using engine
    i3d_blob = engine.load_i3d_blob(i3d_path)
    if not i3d_blob:
        print(f"[ERROR] Could not load I3D blob for {i3d_path}")
        return

    # 3. Extract ONLY <Scene> nodes using engine
    scene_nodes, i3d_name, root = engine.read_i3d_element(
        i3d_blob,
        element_name="Scene",
        element_select="-r",
        record_flag=False
    )
    print(f"scene_nodes = {scene_nodes}")
    renamed_count = 0
    skipped_count = 0

    # Ensure the i3d group exists in global psk
    if i3d_name not in global_psk:
        print(f"[WARN] GLOBAL_PSK missing group for i3d '{i3d_name}'")

    # 4. Rename each node inside <Scene>
    for node in scene_nodes:
        raw_name = node.get("name", "").strip()
        print(f"raw_name = {raw_name}")
        if not raw_name:
            skipped_count += 1
            continue

        # Resolve identity using engine
        identity_key, core_name = engine.resolve_identity(raw_name, "PSK")
        print(f"identity_key, core_name = {identity_key}, {core_name}")
        if not identity_key:
            skipped_count += 1
            continue

        # Update registry descriptive name if changed
        if i3d_name in global_psk:
            engine.update_registry_name_if_changed(
                identity_key,
                core_name,
                global_psk[i3d_name],
                "name"
            )

        # Build deterministic name
        new_name = f"{core_name}__{identity_key}"

        # Apply rename
        node.set("name", new_name)
        renamed_count += 1

    # 5. Save updated I3D using engine
    write_i3d_blob(root, i3d_path)

    # 6. Save updated registry using engine
    engine.save_regs()

    global_yaml = engine.env.get("GLOBAL_YAML", "")
    local_yaml = engine.env.get("LOCAL_YAML", "")

    print(f"[INFO] Nodes renamed: {renamed_count}")
    print(f"[INFO] Nodes skipped: {skipped_count}")
    print(f"[INFO] Global registry updated: {global_yaml}/mm_global.yaml")
    print(f"[INFO] Local registry updated: {local_yaml}/mm_global.yaml")
    print("[DONE] Node rename complete.\n")

def rename_materials_with_pmk(i3d_path, engine):
    print("\n=== MATERIAL RENAME USING PMK SUFFIX ===")
    
    # Access global PMK registry via the engine's registry instance
    global_pmk = engine.registry.GLOBAL_PMK if hasattr(engine, "registry") else engine.GLOBAL_PMK

    # 1. Load the I3D file into memory as a blob
    i3d_blob = engine.load_i3d_blob(i3d_path)
    if not i3d_blob:
        print(f"[ERROR] Could not load I3D blob for {i3d_path}")
        return

    # 2. Select all <Material> nodes using engine reader
    material_nodes, _, root = engine.read_i3d_element(
        i3d_blob,
        element_name="Materials",
        element_select="-r"
    )
    print(f"material_nodes = {material_nodes}")
    renamed_count = 0
    skipped_count = 0

    # 3. Rename each material
    for mat in material_nodes:
        raw_name = mat.get("name", "").strip()
        if not raw_name:
            skipped_count += 1
            continue
        print(f"raw_name = {raw_name}")
        
        # Resolve identity using engine helper
        identity_key, core_name = engine.resolve_identity(raw_name, "PMK")
        print(f"identity_key, core_name = {identity_key}, {core_name}")
        if not identity_key:
            print(f"[WARN] No PMK identity for '{raw_name}'")
            skipped_count += 1
            continue
            
        # Update registry descriptive name if changed
        engine.update_registry_name_if_changed(
            identity_key,
            core_name,
            global_pmk,
            "materialName"
        )

        # Build new deterministic name
        new_name = f"{core_name}__{identity_key}"
        print(f"new_name= {new_name}")
        
        # Apply rename
        mat.set("name", new_name)
        renamed_count += 1

    # 4. Save updated I3D using engine write function
    write_i3d_blob(root, i3d_path)

    # 5. Save updated PMK registry
    engine.save_regs()

    global_yaml = engine.env.get("GLOBAL_YAML", "")
    local_yaml = engine.env.get("LOCAL_YAML", "")

    print(f"[INFO] Materials renamed: {renamed_count}")
    print(f"[INFO] Materials skipped: {skipped_count}")
    print(f"[INFO] Global PMK registry updated: {global_yaml}/mm_global.yaml")
    print(f"[INFO] Local PMK registry updated: {local_yaml}/mm_global.yaml")
    print("[DONE] Material rename complete.\n")

def write_i3d_blob(root, i3d_path):
    """
    Saves an updated XML tree back out to an I3D file path.
    """
    print(f"root, i3d_path = {root}, {i3d_path}")
    tree = ET.ElementTree(root)
    tree.write(i3d_path, encoding="utf-8", xml_declaration=True)

# ----------------------------------------------------------------------
# Unified generator
# ----------------------------------------------------------------------

def generate_i3d(output_path: str,
                 engine,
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
    write_files_block(root, engine, pfk_list)
    write_materials_block(root, engine, pmk_list)
    write_shapes_block(root, engine)
    write_scene_block(root, engine, psk_list)
    write_i3d_footer(root, output_path)
    return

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

def write_files_block(root, engine, pfk_list=None):
    """
    Writes the <Files> block using LOCAL_PFK from the registry.
    Each PFK entry may contain multiple source file paths.
    """
    files_node = ET.SubElement(root, "Files")
    files_node.text = "\n    "
    files_node.tail = "\n\n  "

    # Fallback to engine registry if explicit list not provided
    local_pfk = pfk_list if pfk_list is not None else engine.registry.LOCAL_PFK
    if not local_pfk:
        local_pfk = {}

    file_id = 0
    total_items = sum(len(entry.get("source", [])) for entry in local_pfk.values())

    for pfk, entry in local_pfk.items():
        for src in entry.get("source", []):
            if not src:
                continue
            file_elem = ET.SubElement(files_node, "File")
            file_elem.set("fileId", str(file_id))
            file_elem.set("filename", src)
            
            if file_id == total_items - 1:
                file_elem.tail = "\n  "
            else:
                file_elem.tail = "\n    "
            file_elem.text = ""

            file_id += 1

def write_materials_block(root, engine, pmk_list=None):
    """
    Writes the <Materials> block using LOCAL_PMK from the registry.
    """
    materials_node = ET.SubElement(root, "Materials")
    materials_node.text = "\n    "
    materials_node.tail = "\n\n  "

    # Fallback to engine registry if explicit list not provided
    local_pmk = pmk_list if pmk_list is not None else engine.registry.LOCAL_PMK
    if not local_pmk:
        local_pmk = {}

    total = len(local_pmk)
    count = 0
    
    for pmk_sha1, pmk in local_pmk.items():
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

def write_shapes_block(root, engine=None):
    """
    Writes an empty <Shapes> block (geometry is a late-stage concern).
    """
    shapes_node = ET.SubElement(root, "Shapes")
    shapes_node.text = "\n  "
    shapes_node.tail = "\n\n  "
    return

def write_scene_block(root, engine, psk_list=None):
    """
    Constructs the <Scene> node hierarchy using LOCAL_PSK from the registry.
    """
    # Fallback to engine registry if explicit list not provided
    local_psk = psk_list if psk_list is not None else engine.registry.LOCAL_PSK
    if not local_psk:
        print("[WARN] LOCAL_PSK is empty; scene block will be empty.")
        scene = ET.SubElement(root, "Scene")
        scene.text = ""
        return

    # Use the first I3D registry entry
    i3d_name, psk_table = next(iter(local_psk.items()))
    by_id = psk_table
    children_map = {k: v.get("children", []) for k, v in by_id.items()}
    parent_map = {k: v.get("parent") for k, v in by_id.items()}
    path_map = {k: v.get("path") for k, v in by_id.items()}

    def last_seg(path):
        if not path:
            return 0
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

    # Helper for converting values safely to strings for XML attributes
    def to_str(val):
        if isinstance(val, (list, tuple)):
            return " ".join(str(x) for x in val)
        return str(val)

    # Simple indentation helper if indent2 isn't globally imported
    def indent2(elem, level=0):
        i = "\n" + "  " * level
        if len(elem):
            if not elem.text or not elem.text.strip():
                elem.text = i + "  "
            if not elem.tail or not elem.tail.strip():
                elem.tail = i
            for child in elem:
                indent2(child, level + 1)
            if not child.tail or not child.tail.strip():
                child.tail = i
        else:
            if level and (not elem.tail or not elem.tail.strip()):
                elem.tail = i

    # roots under <Scene>
    roots = []
    for pid, psk in by_id.items():
        if parent_map[pid] is None:
            roots.append(pid)
    roots = sorted(roots, key=lambda rid: last_seg(path_map.get(rid, "")))
    
    scene = ET.SubElement(root, "Scene")
    scene.text = ""

    def write_attrs(node, psk):
        skip = {"type", "children", "parent", "psk", "i3d_name", "namespace", "sha", "id", "slotCount", "path"}
        for key, value in psk.items():
            if key in skip:
                continue
            if key in ("translation", "rotation", "scale", "skinBindNodeIds"):
                node.set(key, to_str(value))
                continue
            if key == "materials":
                if value:
                    node.set("materialIds", ",".join(str(x) for x in value))
                continue
            node.set(key, to_str(value))

    def build_xml(psk_id, xml_parent):
        psk = by_id[psk_id]
        tag = psk.get("type", "TransformGroup")
        xml_node = ET.SubElement(xml_parent, tag)
        write_attrs(xml_node, psk)

        kids = sorted_children(psk_id)

        # fill gaps
        if kids:
            idxs = [last_seg(path_map.get(cid, "")) for cid in kids]
            lo, hi = min(idxs), max(idxs)
            for missing in range(lo, hi + 1):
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

def write_i3d_footer(root, output_path):
    """
    Serializes the XML tree to disk, ensuring Giants-compatible full closing tags.
    """
    tree = ET.ElementTree(root)
    
    # Write to bytes first so we can post-process empty tags if ElementTree self-closes them
    xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    xml_str = xml_bytes.decode("utf-8")

    # Optional safety net: If ElementTree outputs any self-closing tags like <File ... /> 
    # and Giants Editor needs full closing tags, we can expand them or ensure they render cleanly.
    # Standard ElementTree will keep them as full tags if text="" is handled during writing, 
    # but writing standard output via tree.write works cleanly when structured.

    with open(output_path, "wb") as f:
        # ET.tostring already includes xml declaration if specified, or we can use tree.write
        tree.write(output_path, encoding="utf-8", xml_declaration=True)
    
    print(f"[INFO] Successfully compiled and wrote I3D: {output_path}")

def write_i3d_footer(root, output_path: str):
    """
    Serializes the XML tree using iso-8859-1 and CRLF line endings for Giants Editor.
    """
    root.tail = "\n"
    xml_bytes = ET.tostring(root, encoding="iso-8859-1")
    xml_text = xml_bytes.decode("iso-8859-1")
    
    # Ensure CRLF everywhere
    xml_text = xml_text.replace("\n", "\r\n")
    xml_text = xml_text.replace("<i3D", "\n<i3D", 1)

    with open(output_path, "w", encoding="iso-8859-1", newline="") as f:
        f.write(xml_text)

    print(f"[INFO] I3D written to: {output_path}")
    return







    def resolve_identity(self, name, registry_type, use_local=False):
        """
        Resolve identity key + core name for PMK / PSK / PFK.
        registry_type: "PMK", "PSK", "PFK"
        use_local: True = use LOCAL registry, False = use GLOBAL registry
        """
        # Select registry + field name from self.registry
        if registry_type == "PMK":
            reg = self.registry.LOCAL_PMK if use_local else self.registry.GLOBAL_PMK
            field = "materialName"

        elif registry_type == "PSK":
            reg = self.registry.LOCAL_PSK if use_local else self.registry.GLOBAL_PSK
            field = "name" 

        elif registry_type == "PFK":
            reg = self.registry.LOCAL_PFK if use_local else self.registry.GLOBAL_PFK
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

    import re

    # ... inside engine.py ...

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