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
#   - _mod_regs.py
#   - _yaml.py
#
# Notes:
#   - Globals are system-level only.
#   - Mod registries are mod-specific and loaded from external YAML.
#   - Lookup tables persist per mod but are not saved to disk.
# ---------------------------------------------------------------------------
import os
import sys
import ctypes
import copy
from ctypes import wintypes
from PIL import Image
from PyQt6 import QtWidgets, uic, QtCore
from PyQt6.QtWidgets import QTableWidgetItem, QHeaderView, QComboBox
from PyQt6.QtGui import QImage, QPixmap, QIcon, QColor, QFont
from PyQt6.QtCore import Qt, QSize
from engine import Engine
from _env import startup, init_mod_env, load_config, save_config
from _compiler import generate_i3d
from _widgets import MajikTreeWidget, Vector3DWidget, Vector4DWidget
from _yaml import load_yaml, save_yaml
from functools import partial

from PyQt6.QtGui import QShortcut, QKeySequence
import pprint

import xml.etree.ElementTree as ET
# script location detection
script_dir = os.path.dirname(os.path.abspath(__file__))
workspace_file = os.path.join(script_dir, "GLOBALS.txt")
if os.path.isfile(workspace_file):
    with open(workspace_file, "r") as f:
        GLOBALS = f.read().strip()
else:
    GLOBALS = script_dir
VERSION = "2.0.1"

# Win32 Icon extraction helper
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

def load_icon_from_exe_into_label(exe_path, label, index=0):
    large = (wintypes.HICON * 1)()
    small = (wintypes.HICON * 1)()
    ExtractIconExW(exe_path, index, large, small, 1)
    hicon = large[0] or small[0]
    if not hicon:
        return
    img = QImage.fromHICON(int(hicon))
    pix = QPixmap.fromImage(img)
    label.setPixmap(pix)


# ---------- UI ----------
class UI(QtWidgets.QMainWindow):
    def __init__(self, engine: Engine):
        super().__init__()
        self.engine = engine  # Store reference to the backend engine
        # Load UI layout
        script_dir = os.path.dirname(os.path.abspath(__file__))
        ui_path = os.path.join(script_dir, "main.ui")
        uic.loadUi(ui_path, self)# Right after self.setupUi(self) or wherever your UI is initialized:
        self.materialsTableWidget.editor_parent = self
        self.tabWidget.setCurrentIndex(0)
        self.globals_set = False
        self.run_flag = False
        self.scan_lock = False
        self.A_translationVector.set_label("translation")
        self.B_rotationVector.set_label("rotation")
        self.C_scaleVector.set_label("scale")
        self.display_psk.hide()
        self.display_psk_name.hide()
        self.display_psk_type.hide()
        self.display_psk_path.hide()
        self.A_translationVector.hide()
        self.B_rotationVector.hide()
        self.C_scaleVector.hide()        
        # Labels for standard vectors
        self.A_translationLabel.hide()
        self.B_rotationLabel.hide()
        self.C_scaleLabel.hide()

        QShortcut(QKeySequence("F12"), self).activated.connect(self.debug_dump_local_reg)
        # UI Visual Initializations
        self.labelVersion.setText(f" v {VERSION} ")
        logo_image_path = "D:/Pictures/websites/majiksunshine_animation.gif"
        if os.path.exists(logo_image_path):
            self.logoImageLabel.setPixmap(QPixmap(logo_image_path))
        self.FS25ImageLabel.setText("FS25\nCompatible")

        # 1. Connect tree clicks to update the display labels on the main window
        # self.MajikTreeWidget.node_selected.connect(self.load_node_transforms)
        self.MajikTreeWidget.engine = self.engine
        # 2. Connect your Save and Cancel buttons (assuming they are named saveButton / cancelButton in your UI)
        self.treeSaveButton.clicked.connect(self.on_save_clicked)
        self.treeCancelButton.clicked.connect(self.on_cancel_clicked)
        # Connect UI Buttons to Methods
        self.setGameDataButton.clicked.connect(self.setDataDirectory)
        self.setGameModsButton.clicked.connect(self.setModsDirectory)
        self.setMainWorkingButton.clicked.connect(self.setMainDirectory)
        self.setCurrentModButton.clicked.connect(self.setModDirectory)
        self.scan1Button.clicked.connect(self.run_scan_materials)
        self.writei3d1Button.clicked.connect(self.run_generate_i3d)
        self.i3dSelect.currentIndexChanged.connect(self.on_i3d_selected)
        self.setGlobalButton.clicked.connect(self.setGlobalsDirectory)
        self.setGlobalDirectory.setText(self.engine.env["GLOBALS"])
        self.materialsTableWidget.cellClicked.connect(self.on_swatch_cell_clicked)
        self.material_tableWidget.cellClicked.connect(self.on_material_texture_swatch_clicked)
        self.setup_transform_bindings()
        self.master_widget_map = {
            # Lights
            "type": (self.lightTypeComboBox, "combo", "Directional"),
            "emitDiffuse": (self.emitDiffuseCheckBox, "bool", "false"),
            "emitSpecular": (self.emitSpecularCheckBox, "bool", "false"),
            "castShadowMap": (self.castShadowMapCheckBox, "bool", "false"),
            "depthMapBias": (self.depthMapBiasDoubleSpinBox, "float", 0.0012),
            "depthMapSlopeScaleBias": (self.depthMapSlopeScaleBiasSpinBox, "int", 2),
            "depthMapSlopeClamp": (self.depthMapSlopeClampDoubleSpinBox, "float", 0.0005),
            "shadowFarDistance": (self.shadowFarDistanceDoubleSpinBox, "float", 1000),
            "shadowExtrusionDistance": (self.shadowExtrusionDistanceDoubleSpinBox, "float", 200),
            "softShadowsLightSize": (self.softShadowsLightSizeDoubleSpinBox, "float", 0.01),
            "softShadowsLightDistance": (self.softShadowsLightDistanceDoubleSpinBox, "float", 15),
            "softShadowsDepthBiasFactor": (self.softShadowsDepthBiasFactorDoubleSpinBox, "float", 5),
            "softShadowsMaxPenumbraSize": (self.softShadowsMaxPenumbraSizeDoubleSpinBox, "float", 0.5),
            "range": (self.rangeSpinBox, "int", 500),
            "coneAngle": (self.coneAngleSpinBox, "int", 60),
            "dropOff": (self.dropOffSpinBox, "int", 5),
            "depthMapResolution": (self.depthMapResolutionSpinBox, "int", 1024),
            
            # Cameras[cite: 2]
            "fov": (self.fovDoubleSpinBox, "float", 60.0),
            "nearClip": (self.nearClipDoubleSpinBox, "float", 0.1),
            "farClip": (self.farClipSpinBox, "int", 10000),
            "orthographicHeight": (self.orthographicHeightSpinBox, "int", 100),

            # Shapes
            "dynamic": (self.radioButtondynamic, "bool", "false"),
            "kinematic": (self.radioButtonkinematic, "bool", "false"),
            "static": (self.radioButtonstatic, "bool", "false"),
            "compound": (self.compoundCheckBox, "bool", "false"),
            "compoundChild": (self.compoundChildCheckBox, "bool", "false"),
            "nonRenderable": (self.nonRenderableCheckBox, "bool", "false"),
            "decalLayer": (self.decalLayerSpinBox, "int", 0),
            "clipDistance": (self.shapeClipDistanceSpinBox, "int", 0),
            "density": (self.densityDoubleSpinBox, "float", 0.0),
            "collisionFilterGroup": (self.collisionFilterGroupLineEdit, "str", ""),
            "collisionFilterMask": (self.collisionFilterMaskLineEdit, "str", ""),
            "castsShadows": (self.castsShadowsCheckBox, "bool", "false"),
            "receiveShadows": (self.receiveShadowsCheckBox, "bool", "false"),
            "distanceBlending": (self.distanceBlendingCheckBox, "bool", "false"),
            "occluder": (self.occluderCheckBox, "bool", "false"),
            "terrainDecal": (self.terrainDecalCheckBox, "bool", "false"),
            "doubleSided": (self.doubleSidedCheckBox, "bool", "false"),
            "materialHolder": (self.materialHolderCheckBox, "bool", "false"),
        }

        # Automatically connect all mapped widgets based on their control type
        for key, (widget, w_type, _) in self.master_widget_map.items():
            if w_type == "bool":
                widget.clicked.connect(self.bind_psk_widgets)
            elif w_type in ("int", "float"):
                widget.valueChanged.connect(self.bind_psk_widgets)
            elif w_type == "str":
                widget.textChanged.connect(self.bind_psk_widgets)
            elif w_type == "combo":
                widget.currentTextChanged.connect(self.bind_psk_widgets)

        self.bind_material_widgets()

    def load(self):
        """Lifecycle hook called by _env.startup()"""
        pass

    def setEngine(self, engine):
        self.engine = engine

    def setGlobalsDirectory(self):
        raw = self.setGlobalDirectory.text().strip()
        path = raw.strip('"').strip("'")
        self.engine.env["GLOBALS"] = path
        self.save_global_root(path)
        self.globals_set = True
        self.populate_environment()

    def setDataDirectory(self):
        if not self.globals_set:
            return
        raw = self.setGameDataDirectory.text().strip()
        path = raw.strip('"').strip("'")
        self.engine.env["DATA"] = path
        if not self.run_flag:
            startup(self)
        else:
            config = load_config(self.engine.env["GLOBALS"])
            config["gameDataDirectory"] = path
            save_config(self.engine.env["GLOBALS"], config)
        self.populate_environment()

    def setModsDirectory(self):
        if not self.globals_set:
            return
        raw = self.setGameModsDirectory.text().strip()
        path = raw.strip('"').strip("'")
        self.engine.env["MODS"] = path
        if not self.run_flag:
            startup(self)
        else:
            config = load_config(self.engine.env["GLOBALS"])
            config["gameModsDirectory"] = path
            save_config(self.engine.env["GLOBALS"], config)
        self.populate_environment()

    def setMainDirectory(self):
        if not self.globals_set:
            return
        raw = self.setMainWorkingDirectory.text().strip()
        path = raw.strip('"').strip("'")
        self.engine.env["MAIN_ROOT"] = path
        self.run_flag = False
        self.engine.env["MOD_NAME"] = ""
        config = load_config(self.engine.env["GLOBALS"])
        config["currentMainDirectory"] = path
        config["currentModName"] = ""
        save_config(self.engine.env["GLOBALS"], config)
        startup(self)
        self.populate_environment()

    def setModDirectory(self):
        print("setModDirectory")
        if not self.globals_set:
            return
        raw = self.setCurrentModName.text().strip()
        mod_name = raw.strip('"').strip("'")
        if not self.run_flag:
            startup(self)
        else:
            x = init_mod_env(self.engine)
            print(x)
            self.engine.env.update(x)
            new_mod_name = self.engine.env["MOD_NAME"]
            print(f"new_mod_name = {new_mod_name}")
            # self.engine.registry.LOCAL_PFK = copy.deepcopy(self.engine.registry.MOD_PFK)
            # self.engine.registry.LOCAL_PMK = copy.deepcopy(self.engine.registry.MOD_PMK)
            # self.engine.registry.LOCAL_PSK = copy.deepcopy(self.engine.registry.MOD_PSK)
            # self.MajikTreeWidget.populate_from_psk()
        self.populate_environment()

    def save_global_root(self, new_root):
        """Saves the given root path to GLOBALS.txt in the script's directory."""
        script_dir = os.path.dirname(os.path.abspath(__file__))
        workspace_file = os.path.join(script_dir, "GLOBALS.txt")
        
        try:
            with open(workspace_file, "w") as f:
                f.write(str(new_root).strip())
            print(f"Successfully saved GLOBALS: {new_root}")
        except Exception as e:
            print(f"Error saving GLOBALS.txt: {e}")

    def on_i3d_selected(self, index):
        selected_i3d = self.i3dSelect.currentText()
        print(f"selected_i3d = {selected_i3d}")
        if not selected_i3d or selected_i3d == "Select None":
            return
        print(f"Switching workspace to: {selected_i3d}")
        
        # Isolate the sandbox completely from the master registry
        self.engine.registry.LOCAL_PSK = copy.deepcopy(self.engine.registry.MOD_PSK.get(selected_i3d, {}))
        self.stackedWidget.setCurrentWidget(self.Blank)
        self.tabWidget.setCurrentIndex(1)
        self.MajikTreeWidget.populate_from_psk()
        # self.setup_transform_bindings()

    def _get_active_psk_and_slot(self):
        """Returns (psk_id, active_material_slot_row) or (None, None)."""
        print("_get_active_psk_and_slot")
        selected_items = self.MajikTreeWidget.selectedItems()
        if not selected_items:
            return None, None
        psk_id = selected_items[0].text(2)

        slot_row = self.materialsTableWidget.currentRow()
        if slot_row < 0:
            slot_row = 0

        return psk_id, slot_row

    def bind_material_widgets(self):
        """Connects static MATS tab widgets once to mutate LOCAL_PMK drafts on change."""
        self.alphaBlendingCheckbox.toggled.connect(
            lambda checked: self.on_mat_top_attr_changed("alphaBlending", checked, False)
        )
        self.bumpDepthDoubleSpinBox.valueChanged.connect(
            lambda val: self.on_mat_top_attr_changed("bumpDepth", val, 1.0)
        )
        self.shadingRate.currentTextChanged.connect(
            lambda text: self.on_mat_top_attr_changed("shadingRate", text, "1x1")
        )

        # Diffuse Color (parameters.diffuseColor)
        for spin_name in ("spin_x", "spin_y", "spin_z", "spin_w"):
            if hasattr(self.diffuseColor, spin_name):
                getattr(self.diffuseColor, spin_name).valueChanged.connect(
                    lambda: self.on_mat_param_vector_changed("diffuseColor", self.diffuseColor, [1.0, 1.0, 1.0, 1.0])
                )

        # Specular Color (parameters.specularColor)
        for spin_name in ("spin_x", "spin_y", "spin_z"):
            if hasattr(self.specularColor, spin_name):
                getattr(self.specularColor, spin_name).valueChanged.connect(
                    lambda: self.on_mat_param_vector_changed("specularColor", self.specularColor, [0.0, 0.0, 0.0])
                )

    def _get_original_material_for_slot(self, psk_id, slot_row):
        """Returns (original_pmk_id, original_mat_dict) from MOD_PSK / MOD_PMK."""
        selected_i3d = self.i3dSelect.currentText()
        clean_psk = self.engine.registry.MOD_PSK.get(selected_i3d, {}).get(psk_id, {})
        orig_mats = clean_psk.get("materials") or []
        if slot_row >= len(orig_mats):
            return None, None
        orig_pmk = orig_mats[slot_row]
        orig_mat = (
            self.engine.registry.MOD_PMK.get(orig_pmk)
            or self.engine.registry.GLOBAL_PMK.get(orig_pmk)
        )
        return orig_pmk, orig_mat

    def _cleanup_unmodified_draft(self, psk_id, slot_row):
        """If the draft in LOCAL_PMK matches the original MOD_PMK material, delete the draft and restore the original PMK ID."""
        psk_reg = self.engine.registry.LOCAL_PSK.get(psk_id)
        if not psk_reg:
            return
        materials = psk_reg.get("materials") or []
        if slot_row >= len(materials):
            return

        current_id = materials[slot_row]
        draft_mat = self.engine.registry.LOCAL_PMK.get(current_id)
        if not draft_mat:
            return

        orig_pmk, orig_mat = self._get_original_material_for_slot(psk_id, slot_row)
        if orig_mat and draft_mat == orig_mat:
            self.engine.registry.LOCAL_PMK.pop(current_id, None)
            materials[slot_row] = orig_pmk
            self._refresh_all_slot_combos(override_row=slot_row, override_id=orig_pmk)

    def on_mat_top_attr_changed(self, key, val, default):
        psk_id, slot_row = self._get_active_psk_and_slot()
        if not psk_id:
            return
        mat_dict = self.get_editable_material_dict(psk_id, slot_row)
        if not mat_dict:
            return

        _, orig_mat = self._get_original_material_for_slot(psk_id, slot_row)
        orig_params = (orig_mat or {}).get("parameters", {})
        params = mat_dict.setdefault("parameters", {})

        if key in orig_params:
            params[key] = val
        elif val == default:
            params.pop(key, None)
        else:
            params[key] = val

        self._cleanup_unmodified_draft(psk_id, slot_row)

    def on_mat_param_vector_changed(self, param_key, vec_widget, default_list):
        psk_id, slot_row = self._get_active_psk_and_slot()
        if not psk_id:
            return
        mat_dict = self.get_editable_material_dict(psk_id, slot_row)
        if not mat_dict:
            return

        vals = [
            round(vec_widget.spin_x.value(), 6),
            round(vec_widget.spin_y.value(), 6),
            round(vec_widget.spin_z.value(), 6),
        ]
        if hasattr(vec_widget, "spin_w"):
            vals.append(round(vec_widget.spin_w.value(), 6))
        elif len(default_list) == 4:
            # Preserve existing alpha channel from original/current list
            existing = orig_params.get(param_key) or mat_dict.get("parameters", {}).get(param_key) or default_list
            vals.append(existing[3] if len(existing) >= 4 else default_list[3])

        _, orig_mat = self._get_original_material_for_slot(psk_id, slot_row)
        orig_params = (orig_mat or {}).get("parameters", {})
        params = mat_dict.setdefault("parameters", {})

        if param_key in orig_params:
            params[param_key] = vals
        elif vals == default_list:
            params.pop(param_key, None)
        else:
            params[param_key] = vals

        self._cleanup_unmodified_draft(psk_id, slot_row)

    def populate_environment(self):
        print("--- Current Environment (env) ---")
        for key, value in self.engine.env.items():
            print(f"{key} = {value}")
        print("---------------------------------")
        # Handle whether env is a dictionary or an object (like vars(env))
        env_items = self.engine.env.items() if isinstance(self.engine.env, dict) else vars(self.engine.env).items()
        # Find the length of the longest key so everything aligns perfectly
        max_key_len = max((len(str(k)) for k, v in env_items), default=20)
        # Build the aligned summary block
        summary_lines = []
        for key, value in env_items:
            # {key:<max_key_len} left-aligns the key and pads it with trailing spaces
            summary_lines.append(f"{str(key):<{max_key_len}} {value}")
        env_summary = "\n".join(summary_lines)
        header_text = "Environment Configuration"
        print(header_text)
        print(env_summary)
        footer_text = "---------------------------------"
        print(footer_text)
        self.environmentHeader.setText("")
        self.environment.setText("")
        self.environmentHeader.setText(header_text)
        self.environment.setText(env_summary)

    def run_scan_materials(self):
        if not self.scan1Button.isEnabled():
            return
        self.scan1Button.setEnabled(False)
        self.scan1Button.setText("Scanning...")

        raw = self.scan1Directory.text().strip()
        path = raw.strip('"').strip("'")
        self.engine.env["START_DIR"], _, _ = self.engine.resolve_path(path)
        self.clear_display1()
        self.i3dSelect.clear()
        self.i3dSelect.addItem("Select None")
        self.scan1Directory.deselect()
        self._scan_worker = ScanWorker(self.engine, path)
        self._scan_worker.finished_scan.connect(self._handle_scan_complete)
        self._scan_worker.finished.connect(self.on_scan_finished)
        self._scan_worker.start()

    def _handle_scan_complete(self, title_text, summary, elapsed_time, found_i3ds):
        self.set_display1(title_text, summary, elapsed_time)
        if found_i3ds:
            self.i3dSelect.addItems(found_i3ds)

    def on_scan_finished(self):
        self.scan1Button.setEnabled(True)
        self.scan1Button.setText("Scan")

    def run_generate_i3d(self):
        raw = self.writei3d1Directory.text().strip()
        i3d_file = raw.strip('"').strip("'")
        
        if not i3d_file:
            print("[WARN] No I3D output path provided.")
            return

        # Resolve path: use absolute path as-is, otherwise join with MOD_REPO
        if not os.path.isabs(i3d_file):
            mod_repo = self.engine.env.get("MOD_REPO", script_dir)
            i3d_file = os.path.join(mod_repo, i3d_file)

        generate_i3d(output_path=i3d_file, engine=self.engine)
    
    def clear_display1(self):
        # Clear previous scan styles/texts
        self.scanResults.setText("")
        self.scanResults.setStyleSheet("")
        self.Header1label.setText("")
        self.Header1label.setStyleSheet("")
        self.Footer1label.setText("")
        self.Footer1label.setStyleSheet("")
        self.resultsLineTop.setStyleSheet("")
        self.resultsLineBottom.setStyleSheet("")

    def set_display1(self, header_text, main_text, footer_text):
        # set text
        self.Header1label.setText(header_text)
        self.scanResults.setText(main_text)
        self.Footer1label.setText(footer_text)
        # self.textBrowser.setText(main_text)
        
        # Apply warning/success theme styling
        style_sheet = "background-color: #7D0000; color: white;"
        self.scanResults.setStyleSheet(style_sheet)
        self.Header1label.setStyleSheet(style_sheet)
        self.Footer1label.setStyleSheet(style_sheet)
        self.resultsLineTop.setStyleSheet("background-color: white;")
        self.resultsLineBottom.setStyleSheet("background-color: white;")

    # ----------------
    # treewidge calls
    # ----------------
    def update_node_display(self):
        """Updates the main window's display labels when a node is clicked."""
        print("update_node_display")
        mod_name = self.engine.env["MOD_NAME"]
        mod_name = f"{mod_name}.i3d"
        selected_items = self.MajikTreeWidget.selectedItems()
        if not selected_items:
            return
            
        item = selected_items[0]
        psk_id = item.text(2)
        psk_reg = self.engine.registry.LOCAL_PSK.get(psk_id)
        if not psk_reg:
            return

        node_type = psk_reg.get("node_tag", "").lower()
        print(f"node_type = {node_type}")
        # General Node Info
        self.display_psk.setText(psk_id)
        self.display_psk.show()
        self.display_psk_name.setText(psk_reg.get("name", ""))
        self.display_psk_name.show()
        self.display_psk_path.setText(psk_reg.get("node_path", ""))
        self.display_psk_path.show()
        self.display_psk_type.setText(psk_reg.get("node_tag", ""))
        self.display_psk_type.show()

        # Page switching and dictionary-driven loading
        if node_type == "light":
            self.stackedWidget.setCurrentWidget(self.Lights)
            self.colorVector3DFrame.set_label("color")
            self.colorVector3DFrame.set_vector_string(str(psk_reg.get("color", "0 0 0")))
            # self.load_attributes_from_registry(psk_reg, self.light_widget_map)
            
        elif node_type == "camera":
            self.stackedWidget.setCurrentWidget(self.Cameras)
            
        elif node_type == "shape":
            self.stackedWidget.setCurrentWidget(self.Shapes)
            self.RadioButtonRigidBodyNone.setChecked(True)
            # self.load_attributes_from_registry(psk_reg, self.shape_widget_map)
            # self.populate_material_slots(psk_reg)
            self.populate_material_slots(psk_reg)
        elif node_type == "transformgroup":
            self.stackedWidget.setCurrentWidget(self.Transforms)
        else:
            self.stackedWidget.setCurrentWidget(self.Blank)

        self.load_attributes_from_registry(psk_reg)

    def on_save_clicked(self):
        # 1. Force the tree to write its current layout into LOCAL_PSK first
        success = self.MajikTreeWidget.save_tree_to_registry()
        if not success:
            return

        # 2. Get the active i3d filename to know which slot in MOD_PSK to update
        selected_i3d = self.i3dSelect.currentText()
        if not selected_i3d:
            print("[ERROR] No i3d selected for saving.")
            return

        # 3. Commit the sandbox (LOCAL_PSK) back into the master mod registry (MOD_PSK)
        # Using deepcopy here ensures MOD_PSK gets a clean, independent snapshot
        self.engine.registry.MOD_PSK[selected_i3d] = copy.deepcopy(self.engine.registry.LOCAL_PSK)

        # 4. Package and flush to YAML
        mod_name = self.engine.env["MOD_NAME"]
        payload = {
            f"{mod_name}_PFKreg": self.engine.registry.MOD_PFK,
            f"{mod_name}_PMKreg": self.engine.registry.MOD_PMK,
            f"{mod_name}_PSKreg": self.engine.registry.MOD_PSK
        }
        
        mod_yaml = self.engine.env["MOD_YAML"]
        save_yaml(mod_yaml, payload)
        print(f"[INFO] Registry committed for '{selected_i3d}' and saved successfully to {mod_yaml}.")

    def on_cancel_clicked(self):
        selected_i3d = self.i3dSelect.currentText()
        print(f"selected_i3d = {selected_i3d}")
        self.engine.registry.LOCAL_PSK = copy.deepcopy(
            self.engine.registry.MOD_PSK.get(selected_i3d, {})
        )
        self.engine.registry.LOCAL_PMK.clear()
        self.MajikTreeWidget.populate_from_psk()
        self.clear_inspector_tabs()
        print("[INFO] UI edits discarded; tree and tabs reset from memory.")

    def get_editable_material_dict(self, psk_id, slot_row):
        """Returns a mutable dict in LOCAL_PMK for (psk_id, slot_row), forking from MOD_PMK on first edit."""
        psk_reg = self.engine.registry.LOCAL_PSK.get(psk_id)
        if not psk_reg:
            return None

        materials = psk_reg.setdefault("materials", [])
        if slot_row >= len(materials):
            return None

        current_id = materials[slot_row]
        if not current_id:
            return None

        # Already forked into LOCAL_PMK -> return existing draft in place
        if current_id in self.engine.registry.LOCAL_PMK:
            return self.engine.registry.LOCAL_PMK[current_id]

        # First edit -> fork from MOD_PMK (or GLOBAL_PMK fallback) into LOCAL_PMK
        source_mat = (
            self.engine.registry.MOD_PMK.get(current_id)
            or self.engine.registry.GLOBAL_PMK.get(current_id)
        )
        if not source_mat:
            return None

        draft_key = f"DRAFT_{psk_id}_M{slot_row}"
        self.engine.registry.LOCAL_PMK[draft_key] = copy.deepcopy(source_mat)
        materials[slot_row] = draft_key
        self._refresh_all_slot_combos(override_row=slot_row, override_id=draft_key)
        return self.engine.registry.LOCAL_PMK[draft_key]

    def bind_psk_widgets(self):
        """Connects every widget in master_widget_map once to update LOCAL_PSK on change."""
        for key, (widget, w_type, default) in self.master_widget_map.items():
            handler = partial(self.on_psk_attr_changed, key, widget, w_type, default)
            if w_type == "bool":
                widget.toggled.connect(handler)
            elif w_type in ("int", "float"):
                widget.valueChanged.connect(handler)
            elif w_type == "str":
                widget.textEdited.connect(handler)
            elif w_type == "combo":
                widget.currentTextChanged.connect(handler)

    def on_psk_attr_changed(self, key, widget, w_type, default, *_):
        selected_items = self.MajikTreeWidget.selectedItems()
        if not selected_items:
            return

        psk_id = selected_items[0].text(2)
        psk_reg = self.engine.registry.LOCAL_PSK.get(psk_id)
        if not psk_reg:
            return

        if not widget.isVisible():
            return

        if w_type == "bool":
            checked = widget.isChecked()
            default_bool = str(default).lower() == "true"
            is_default = (checked == default_bool)
            val = "true" if checked else "false"
        elif w_type in ("int", "float"):
            num = widget.value()
            default_num = type(num)(default) if default is not None else 0
            is_default = (num == default_num)
            val = str(num)
        elif w_type == "str":
            val = widget.text().strip()
            is_default = (val == str(default or ""))
        elif w_type == "combo":
            val = widget.currentText().strip()
            is_default = (val == str(default or ""))
        else:
            return

        # Restore original MOD_PSK value if it existed, otherwise prune the key
        selected_i3d = self.i3dSelect.currentText()
        clean_entry = self.engine.registry.MOD_PSK.get(selected_i3d, {}).get(psk_id, {})

        if is_default:
            if key in clean_entry:
                psk_reg[key] = clean_entry[key]
            else:
                psk_reg.pop(key, None)
        else:
            psk_reg[key] = val

    def _parse_vec3(self, val_str, fallback=(0.0, 0.0, 0.0)):
        if not val_str:
            return fallback
        try:
            parts = tuple(round(float(x), 4) for x in str(val_str).split())
            return parts if len(parts) == 3 else fallback
        except ValueError:
            return fallback

    def on_vector_changed(self, key, vector_widget, default_str):
        selected_items = self.MajikTreeWidget.selectedItems()
        if not selected_items:
            return

        psk_id = selected_items[0].text(2)
        entry = self.engine.registry.LOCAL_PSK.get(psk_id)
        if not entry:
            return

        selected_i3d = self.i3dSelect.currentText()
        clean_entry = self.engine.registry.MOD_PSK.get(selected_i3d, {}).get(psk_id, {})
        baseline_str = clean_entry.get(key, default_str)

        current_vec = (
            round(vector_widget.spin_x.value(), 4),
            round(vector_widget.spin_y.value(), 4),
            round(vector_widget.spin_z.value(), 4),
        )
        baseline_vec = self._parse_vec3(baseline_str, self._parse_vec3(default_str))

        if current_vec == baseline_vec:
            if key in clean_entry:
                entry[key] = clean_entry[key]
            else:
                entry.pop(key, None)
        else:
            entry[key] = " ".join(f"{v:g}" for v in current_vec)

    def populate_material_slots(self, psk_reg):
        """
        Populates materialsTableWidget: 
        - Column 0: QComboBox with all MOD_PMK IDs.
        - Column 1: Visual material swatch.
        Sorting is strictly disabled to preserve Blender slot order.
        """
        print("populate_material_slots")
        local_pmk = getattr(self.engine.registry, "LOCAL_PMK", {})
        mod_pmk = getattr(self.engine.registry, "MOD_PMK", {})
        local_materials = psk_reg.get("materials", [])
        
        try:
            slot_count = int(psk_reg.get("slotCount", len(local_materials)))
        except (ValueError, TypeError):
            slot_count = len(local_materials)

        # 1. Enforce no sorting to protect fixed Blender order
        self.materialsTableWidget.setSortingEnabled(False)
        self.materialsTableWidget.setRowCount(slot_count)
        self.materialsTableWidget.setIconSize(QSize(64, 32))

        # Configure headers
        header = self.materialsTableWidget.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.materialsTableWidget.setColumnWidth(1, 70)

        # Gather all available PMK IDs for the dropdown picker
        all_pmk_ids = sorted(list(mod_pmk.keys())) + sorted(list(local_pmk.keys()))

        for row in range(slot_count):
            assigned_pmk_id = str(local_materials[row]) if row < len(local_materials) else ""

            # --- Column 0: QComboBox with all MOD_PMK options ---
            combo = QComboBox()
            combo.addItem("-- Unassigned --", "")
            for pmk_id in all_pmk_ids:
                combo.addItem(str(pmk_id), pmk_id)

            # Set current selection to match assigned material
            if assigned_pmk_id in all_pmk_ids:
                combo.setCurrentText(assigned_pmk_id)
            else:
                combo.setCurrentIndex(0)

            # Auto-select this row in materialsTableWidget whenever the user clicks/focuses the combo
            combo.installEventFilter(self.materialsTableWidget)

            self.materialsTableWidget.setCellWidget(row, 0, combo)

            # --- Column 1: Material Swatch ---
            # swatch_item = QTableWidgetItem()
            self.update_row_swatch(row, assigned_pmk_id, mod_pmk)
            # Note: look up current row dynamically or pass combo so drag-and-drop reordering never uses a stale `row` index
            combo.currentIndexChanged.connect(
                lambda index, c=combo: self.on_material_slot_changed(
                    self.materialsTableWidget.indexAt(c.pos()).row(), c
                )
            )

        if slot_count > 0:
            self.materialsTableWidget.selectRow(0)

    def update_row_swatch(self, row, pmk_id, mod_pmk):
        """Generates and sets the swatch icon for a given row based on the PMK entry."""
        print("update_row_swatch ******************")
        print(f"row={row} pmk_id={pmk_id!r} in_mod_pmk={pmk_id in mod_pmk}")
        params = {}
        if pmk_id and pmk_id in mod_pmk:
            pmk_entry = mod_pmk[pmk_id]
            params = pmk_entry.get("parameters", {}) or {}
            
            # Safely guard against None-type textures
            textures = pmk_entry.get("textures") or {}
            diffuse_pfk = textures.get("diffuse") if isinstance(textures, dict) else None

            abs_diffuse = None
            if diffuse_pfk:
                mod_pfk = getattr(self.engine.registry, "MOD_PFK", {})
                sources = (mod_pfk.get(str(diffuse_pfk)) or {}).get("source") or []
                if sources:
                    abs_diffuse, _, _ = self.engine.resolve_path(sources[0])

            if abs_diffuse and os.path.exists(abs_diffuse):
                swatch_icon = create_swatch_from_dds(abs_diffuse, width=64, height=32)
            else:
                swatch_icon = create_color_swatch_from_material(params, width=64, height=32)
        else:
            swatch_icon = create_color_swatch_from_material({}, width=64, height=32)

        # Ensure the table item exists before applying the icon
        item = self.materialsTableWidget.item(row, 1)
        if not item:
            item = QTableWidgetItem()
            self.materialsTableWidget.setItem(row, 1, item)
        
        item.setIcon(swatch_icon)
        item.setData(Qt.ItemDataRole.UserRole, pmk_id)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        item.setToolTip(
            f"Slot {row + 1}: {pmk_id} (Click to edit in MATS tab)"
            if pmk_id else f"Slot {row + 1}: Unassigned"
        )

    def on_swatch_cell_clicked(self, row, column):
        print("on_swatch_cell_clicked")
        """Opens the clicked swatch's material in the MATS tab."""
        if column != 1:
            print(f"colume = {column}")
            return

        combo = self.materialsTableWidget.cellWidget(row, 0)
        if not isinstance(combo, QtWidgets.QComboBox):
            return

        pmk_id = combo.currentData(Qt.ItemDataRole.UserRole) or combo.currentText().strip()
        if not pmk_id:
            return

        mod_pmk = getattr(self.engine.registry, "MOD_PMK", {})
        if pmk_id in mod_pmk:
            self.populate_material_section(pmk_id, mod_pmk[pmk_id])
            self.populate_custom_shader_parameters(mod_pmk[pmk_id])
            self.tabWidget.setCurrentIndex(2)

    def on_material_slot_changed(self, row, combo):
        """Triggered when user selects a new material ID from the row's combobox."""
        if row < 0:
            return

        self.materialsTableWidget.selectRow(row)

        selected_pmk_id = combo.currentData() or ""
        mod_pmk = getattr(self.engine.registry, "MOD_PMK", {})
        local_pmk = getattr(self.engine.registry, "LOCAL_PMK", {})
        local_psk = getattr(self.engine.registry, "LOCAL_PSK", {})

        # 1. Update visual swatch (check both MOD_PMK and LOCAL_PMK so shared drafts render swatches too)
        combined_pmk = {**mod_pmk, **local_pmk}
        self.update_row_swatch(row, selected_pmk_id, combined_pmk)

        # 2. Assign the newly chosen PMK ID and prune old slot draft only if unreferenced elsewhere
        active_psk_key = self.display_psk.text().strip()
        if active_psk_key and active_psk_key in local_psk:
            old_draft_key = f"DRAFT_{active_psk_key}_M{row}"
            psk_reg = local_psk[active_psk_key]
            mats = psk_reg.setdefault("materials", [])
            while len(mats) <= row:
                mats.append("")
            mats[row] = selected_pmk_id

            # Only prune old_draft_key if no slot on any LOCAL_PSK node still points to it
            still_used = any(
                old_draft_key in (node.get("materials") or [])
                for node in local_psk.values()
            )
            if not still_used and old_draft_key in local_pmk:
                local_pmk.pop(old_draft_key, None)
                self._refresh_all_slot_combos()

        # 3. Refresh the MATS tab with the newly selected material (supports both MOD_PMK and LOCAL_PMK)
        mat_data = local_pmk.get(selected_pmk_id) or mod_pmk.get(selected_pmk_id) or {}
        self.populate_material_section(selected_pmk_id, mat_data)
        self.populate_custom_shader_parameters(mat_data)

    # *** no longer used ***
    def populate_materials_table(self):
        """
        Populates materialsTableWidget by querying self.engine.registry.MOD_PMK.
        """
        # 1. Access the master PMK registry dict directly from the engine
        pmk_reg = getattr(self.engine.registry, "MOD_PMK", {})
        
        # Disable sorting during load so rows stay in index order
        self.materialsTableWidget.setSortingEnabled(False)
        self.materialsTableWidget.setRowCount(0)

        # 2. Iterate through each PMK ID (e.g. 'D0DE', 'DBD1')
        for row_idx, (pmk_id, material_entry) in enumerate(pmk_reg.items()):
            self.materialsTableWidget.insertRow(row_idx)

            # Grab the material name or fall back cleanly
            mat_name = material_entry.get("materialName", "UnnamedMaterial")

            # Column 0: Display PMK ID & Material Name
            pmk_item = QTableWidgetItem(f"{pmk_id} ({mat_name})")
            pmk_item.setData(Qt.ItemDataRole.UserRole, pmk_id) # Cache ID for quick lookup

            # Column 1: Extract parameters dict and pass to the swatch generator
            params = material_entry.get("parameters", {})
            swatch_icon = create_color_swatch_from_material(params)
            
            swatch_item = QTableWidgetItem()
            swatch_item.setIcon(swatch_icon)
            swatch_item.setText("")  # Keep cell text blank for clean swatch display

            self.materialsTableWidget.setItem(row_idx, 0, pmk_item)
            self.materialsTableWidget.setItem(row_idx, 1, swatch_item)

        self.materialsTableWidget.setSortingEnabled(True)

    def get_available_materials(self):
        """Combines LOCAL_PMK and MOD_PMK, prioritizing local modifications."""
        materials = {}
        
        # Check local registry first
        # local_pmk = getattr(self.engine.registry, "LOCAL_PMK", {})
        # materials.update(local_pmk)
        
        # Check mod registry for any additions/overrides
        mod_pmk = getattr(self.engine.registry, "MOD_PMK", {})
        materials.update(mod_pmk)
        
        return materials

    def sync_table_to_registry(self):
        psk_id, _ = self._get_active_psk_and_slot()
        if not psk_id or psk_id not in self.engine.registry.LOCAL_PSK:
            return

        local_psk = self.engine.registry.LOCAL_PSK
        local_pmk = self.engine.registry.LOCAL_PMK

        # 1. Read the new material order directly from the reordered comboboxes
        new_materials = []
        for row in range(self.materialsTableWidget.rowCount()):
            combo = self.materialsTableWidget.cellWidget(row, 0)
            mat_id = (combo.currentData() or "") if combo else ""
            new_materials.append(mat_id)

        # 2. If any draft belongs to this PSK (DRAFT_<psk_id>_M*), re-index its _M<row> suffix
        #    so slot ownership stays aligned with its new row position
        prefix = f"DRAFT_{psk_id}_M"
        stashed_drafts = {}
        remapped_ids = {}

        for new_row, mat_id in enumerate(new_materials):
            if mat_id.startswith(prefix) and mat_id in local_pmk and mat_id not in remapped_ids:
                new_draft_id = f"{prefix}{new_row}"
                stashed_drafts[new_draft_id] = local_pmk.pop(mat_id)
                remapped_ids[mat_id] = new_draft_id

        if stashed_drafts:
            local_pmk.update(stashed_drafts)
            # Update any references across all LOCAL_PSK nodes (in case another slot also selected this draft)
            for node_reg in local_psk.values():
                if "materials" in node_reg:
                    node_reg["materials"] = [remapped_ids.get(m, m) for m in node_reg["materials"]]
            new_materials = [remapped_ids.get(m, m) for m in new_materials]
            self._refresh_all_slot_combos()

        local_psk[psk_id]["materials"] = new_materials

    def _refresh_all_slot_combos(self, override_row=None, override_id=None):
        """Rebuilds dropdown options (MOD_PMK + LOCAL_PMK) across all rows without firing signals."""
        mod_pmk = getattr(self.engine.registry, "MOD_PMK", {})
        local_pmk = getattr(self.engine.registry, "LOCAL_PMK", {})

        all_ids = sorted(list(mod_pmk.keys())) + sorted(list(local_pmk.keys()))

        for r in range(self.materialsTableWidget.rowCount()):
            combo = self.materialsTableWidget.cellWidget(r, 0)
            if not combo:
                continue

            current_id = override_id if (r == override_row and override_id is not None) else (combo.currentData() or "")

            combo.blockSignals(True)
            combo.clear()
            combo.addItem("-- Unassigned --", "")
            for mat_id in all_ids:
                mat_entry = local_pmk.get(mat_id) or mod_pmk.get(mat_id) or {}
                mat_name = mat_entry.get("materialName", "")
                label = f"{mat_id} ({mat_name})" if mat_name else str(mat_id)
                combo.addItem(label, mat_id)

            idx = combo.findData(current_id)
            combo.setCurrentIndex(idx if idx >= 0 else 0)
            combo.blockSignals(False)

    # ----------------
    # vector calls
    # ----------------

    def setCurrentText(self, psk_reg):
        print("setCurrentText")
        for key, (widget, w_type, default) in self.master_widget_map.items():
            val = psk_reg.get(key, default)
            if w_type == "bool":
                widget.setChecked(str(val).lower() == "true")
            elif w_type == "int":
                widget.setValue(int(val))
            elif w_type == "float":
                widget.setValue(float(val))
            elif w_type == "str":
                widget.setText(str(val))
            elif w_type == "combo":
                print(f"val = {val}")
                widget.setCurrentText(str(val).capitalize())

    def load_attributes_from_registry(self, psk_reg):
        for key, (widget, w_type, default) in self.master_widget_map.items():
            val = psk_reg.get(key, default)
            if w_type == "bool":
                widget.setChecked(str(val).lower() == "true")
            elif w_type == "int":
                widget.setValue(int(val))
            elif w_type == "float":
                widget.setValue(float(val))
            elif w_type == "str":
                widget.setText(str(val))
            elif w_type == "combo":
                widget.setCurrentText(str(val).capitalize())

    def save_current_node_attributes(self):
        print("save_current_node_attributes")
        selected_items = self.MajikTreeWidget.selectedItems()
        if not selected_items:
            return
            
        item = selected_items[0]
        psk_id = item.text(2)
        psk_reg = self.engine.registry.LOCAL_PSK.get(psk_id)
        if not psk_reg:
            return

        for key, (widget, w_type, default) in self.master_widget_map.items():
            val = None
            is_active = False

            # 1. Extract value based on type and evaluate if it's non-default/active
            if w_type == "bool":
                is_active = widget.isChecked() # Assuming default is False, or adjust based on your schema
                val = "true" if is_active else "false"
            elif w_type in ("int", "float"):
                val = widget.value()
                # Consider it active/changed if it differs from default or is non-zero
                is_active = (val != type(val)(default)) if default is not None else (val != 0)
                val = str(val)
            elif w_type == "str":
                val = widget.text().strip()
                is_active = bool(val) # Only save if string is not empty
            elif w_type == "combo":
                val = widget.currentText().strip()
                # Compare against default combo text if applicable
                is_active = bool(val) and (val != str(default))

            # 2. Apply Rule A & B: Only save if already in registry OR explicitly active/non-default
            if key in psk_reg or is_active:
                if not is_active and key in psk_reg:
                    # Optional: Clean up keys that were cleared out back to empty/default
                    del psk_reg[key]
                elif is_active:
                    psk_reg[key] = val

    def setup_transform_bindings(self):
        print("setup_transform_bindings")
        self.MajikTreeWidget.itemSelectionChanged.connect(self.load_node_transforms)

        vector_bindings = [
            ("translation", self.A_translationVector, "0 0 0"),
            ("rotation",    self.B_rotationVector,    "0 0 0"),
            ("scale",       self.C_scaleVector,       "1 1 1"),
            ("color",       self.colorVector3DFrame,  "1 1 1"),
        ]

        for key, widget, default_str in vector_bindings:
            handler = partial(self.on_vector_changed, key, widget, default_str)
            widget.spin_x.valueChanged.connect(handler)
            widget.spin_y.valueChanged.connect(handler)
            widget.spin_z.valueChanged.connect(handler)

    def load_node_transforms(self):
        print("load_node_transforms")
        selected_items = self.MajikTreeWidget.selectedItems()
        if not selected_items:
            self.clear_inspector_tabs()
            return

        # Always wipe the Mats tab when switching to a different tree node
        self.clear_mats_tab()

        item = selected_items[0]
        psk_id = item.text(2)
        entry = self.engine.registry.LOCAL_PSK.get(psk_id)
        if not entry:
            self.clear_inspector_tabs()
            return

        for widget in (self.A_translationVector, self.B_rotationVector, self.C_scaleVector, self.colorVector3DFrame):
            widget.spin_x.blockSignals(True)
            widget.spin_y.blockSignals(True)
            widget.spin_z.blockSignals(True)

        self.A_translationVector.show()
        self.A_translationVector.set_vector_string(entry.get("translation", "0 0 0"))
        self.B_rotationVector.show()
        self.B_rotationVector.set_vector_string(entry.get("rotation", "0 0 0"))
        self.C_scaleVector.show()
        self.C_scaleVector.set_vector_string(entry.get("scale", "1 1 1"))

        if str(entry.get("node_tag", "")).lower() == "light":
            self.colorVector3DFrame.setEnabled(True)
            self.colorVector3DFrame.set_vector_string(entry.get("color", "1 1 1"))
        else:
            self.colorVector3DFrame.setEnabled(False)

        for widget in (self.A_translationVector, self.B_rotationVector, self.C_scaleVector, self.colorVector3DFrame):
            widget.spin_x.blockSignals(False)
            widget.spin_y.blockSignals(False)
            widget.spin_z.blockSignals(False)

        self.update_node_display()

    def save_node_transforms(self):
        selected_items = self.MajikTreeWidget.selectedItems()
        if not selected_items:
            return
            
        item = selected_items[0]
        psk_id = item.text(2)
        entry = self.engine.registry.LOCAL_PSK.get(psk_id)
        if not entry:
            return

        entry["translation"] = self.A_translationVector.get_vector_string()
        entry["rotation"] = self.B_rotationVector.get_vector_string()
        entry["scale"] = self.C_scaleVector.get_vector_string()
        
        # Save color only if it's active for a light node
        if str(entry.get("node_tag", "")).lower() == "light" and self.colorVector3DFrame.isEnabled():
            entry["color"] = self.colorVector3DFrame.get_vector_string()

    def populate_material_section(self, pmk_id, mat_data):
        print("populate_material_section")
        print(pmk_id)
        # print(mat_data)
        """
        Populates the static left-hand Material section of the MATS tab
        using a material entry from LOCAL_PMK.
        """
        # 1. Header Labels
        self.material_name.setText(mat_data.get("materialName", "Unknown"))
        self.material_pmk.setText(str(pmk_id))
        self.material_sha1Value.setText(mat_data.get("sha1", "Unknown"))                                                                                                

        # Block signals while populating UI from mat_data
        mat_widgets = [
            self.alphaBlendingCheckbox,
            self.bumpDepthDoubleSpinBox,
            self.shadingRate,
            self.diffuseColor.spin_x, self.diffuseColor.spin_y, self.diffuseColor.spin_z,
            self.specularColor.spin_x, self.specularColor.spin_y, self.specularColor.spin_z,
        ]
        # Include spin_w if your 4D diffuseColor widget has a 4th spinbox
        if hasattr(self.diffuseColor, "spin_w"):
            mat_widgets.append(self.diffuseColor.spin_w)

        for w in mat_widgets:
            w.blockSignals(True)

        # 2. Core Material Properties (stored under parameters in MOD_PMK)
        params = mat_data.get("parameters") or {}

        alpha_val = params.get("alphaBlending", mat_data.get("alphaBlending", False))
        self.alphaBlendingCheckbox.setChecked(bool(alpha_val))

        bump_val = params.get("bumpDepth", mat_data.get("bumpDepth", 1.0))
        self.bumpDepthDoubleSpinBox.setValue(float(bump_val))

        rate_str = str(params.get("shadingRate", mat_data.get("shadingRate", "1x1")))
        rate_idx = self.shadingRate.findText(rate_str)
        if rate_idx >= 0:
            self.shadingRate.setCurrentIndex(rate_idx)

        # 3. Base Vector Parameters (Defaulting to FS25 standard base values if omitted)
        self.diffuseColor.set_label("diffuseColor")
        self.diffuseColor.set_sub_labels(["R", "G", "B", "A"])
        self.diffuseColor.set_values(params.get("diffuseColor", [1.0, 1.0, 1.0, 1.0]))
        self.specularColor.set_label("specularColor")
        self.specularColor.set_sub_labels(["Smoothness", "Specular  ", "Metalness "])
        self.specularColor.set_values(params.get("specularColor", [0.0, 0.0, 0.0]))

        for w in mat_widgets:
            w.blockSignals(False)

        # 4. Texture Slots Table (material_tableWidget)
        # Collects standard base maps + any custom maps defined on the material
        texture_rows = []
        custom_maps = mat_data.get("textures") or {}
        for map_name, pfk_ref in custom_maps.items():
            if pfk_ref:
                texture_rows.append((map_name, str(pfk_ref)))

        mod_pfk = getattr(self.engine.registry, "MOD_PFK", {})
        print("mod_pfk")
        # print(mod_pfk)
        print("self.engine.registry.LOCAL_PFK")
        print(self.engine.registry.LOCAL_PFK)
        self.engine.registry.LOCAL_PFK
        self.material_tableWidget.setRowCount(len(texture_rows))
        self.material_tableWidget.setColumnCount(3)
        self.material_tableWidget.setHorizontalHeaderLabels(["Slot", "PFK", "Swatch"])
        self.material_tableWidget.setIconSize(QtCore.QSize(64, 32))

        for row_idx, (slot_name, pfk_id) in enumerate(texture_rows):
            slot_item = QtWidgets.QTableWidgetItem(slot_name)
            pfk_item = QtWidgets.QTableWidgetItem(pfk_id)
            swatch_item = QtWidgets.QTableWidgetItem()

            # Make cells read-only so clicking doesn't trigger inline text editing
            for itm in (slot_item, pfk_item, swatch_item):
                itm.setFlags(itm.flags() & ~Qt.ItemFlag.ItemIsEditable)

            # Resolve PFK -> MOD_PFK[pfk_id]["source"][0] -> absolute path
            abs_path = None
            pfk_entry = mod_pfk.get(pfk_id) or {}
            sources = pfk_entry.get("source") or []
            if isinstance(sources, str):
                sources = [sources]
            if sources:
                abs_path, _, _ = self.engine.resolve_path(sources[0])

            # Render 64x32 DDS swatch in column 2
            if abs_path and os.path.isfile(abs_path) and abs_path.lower().endswith(".dds"):
                swatch_item.setIcon(create_swatch_from_dds(abs_path, width=64, height=32))
                pfk_item.setToolTip(abs_path)
                swatch_item.setToolTip(f"Click to inspect/swap {slot_name}\n{abs_path}")
            elif abs_path:
                pfk_item.setToolTip(f"Missing: {abs_path}")

            # Store context dict on the swatch cell for the click handler
            swatch_item.setData(Qt.ItemDataRole.UserRole, {
                "slot": slot_name,
                "pfk": pfk_id,
                "path": abs_path,
            })

            self.material_tableWidget.setItem(row_idx, 0, slot_item)
            self.material_tableWidget.setItem(row_idx, 1, pfk_item)
            self.material_tableWidget.setItem(row_idx, 2, swatch_item)
            self.material_tableWidget.setRowHeight(row_idx, 36)

        self.material_tableWidget.resizeColumnsToContents()

    def clear_inspector_tabs(self):
        # 1. Reset PSK tab header labels
        self.display_psk.clear()
        self.display_psk_name.clear()
        self.display_psk_path.clear()
        self.display_psk_type.clear()

        # 2. Reset transform vectors cleanly without triggering save signals
        for widget in (self.A_translationVector, self.B_rotationVector, self.C_scaleVector, self.colorVector3DFrame):
            widget.spin_x.blockSignals(True)
            widget.spin_y.blockSignals(True)
            widget.spin_z.blockSignals(True)

        self.A_translationVector.set_vector_string("0 0 0")
        self.B_rotationVector.set_vector_string("0 0 0")
        self.C_scaleVector.set_vector_string("1 1 1")
        self.colorVector3DFrame.set_vector_string("1 1 1")
        self.colorVector3DFrame.setEnabled(False)

        for widget in (self.A_translationVector, self.B_rotationVector, self.C_scaleVector, self.colorVector3DFrame):
            widget.spin_x.blockSignals(False)
            widget.spin_y.blockSignals(False)
            widget.spin_z.blockSignals(False)

        # Flip stackedWidget to Blank so old Shape/Light/Transform fields aren't visible
        self.stackedWidget.setCurrentWidget(self.Blank)

        # 3. Clear the Mats tab
        self.clear_mats_tab()

    def clear_mats_tab(self):
        # Clear all rows from the materials table
        self.materialsTableWidget.setRowCount(0)
        # If you have any material preview/editor fields on the Mats tab, clear them here too:
        # e.g. self.matNameEdit.clear(), self.matPreviewLabel.clear(), etc.

    def clear_mats_tab(self):
        # Clear all rows from the materials table
        self.materialsTableWidget.setRowCount(0)
        # 1. Clear all rows from material_tableWidget while keeping column headers
        self.material_tableWidget.blockSignals(True)
        self.material_tableWidget.setRowCount(0)
        self.material_tableWidget.blockSignals(False)

        # 2. Remove and delete all dynamically created widgets inside customShaderGrid
        while self.customShaderGrid.count():
            item = self.customShaderGrid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        # 3. Clear any static fields populated by populate_material_section
        # (Add any static QLineEdit / QComboBox / QLabel fields here if your Mats tab has them)

    def on_material_texture_swatch_clicked(self, row, column):
        """Opens the texture file in the OS default image viewer (e.g., IrfanView)."""
        if column != 2:
            return

        swatch_item = self.material_tableWidget.item(row, 2)
        if not swatch_item:
            return

        slot_info = swatch_item.data(Qt.ItemDataRole.UserRole) or {}
        tex_path = slot_info.get("path")
        if not tex_path:
            return

        # Resolve relative PFK path if needed
        if not os.path.isabs(tex_path):
            resolved, _, _ = self.engine.resolve_path(tex_path)
            if resolved:
                tex_path = resolved

        if not os.path.exists(tex_path):
            print(f"[Warning] Texture file not found: {tex_path}")
            return

        if sys.platform == "win32":
            os.startfile(os.path.normpath(tex_path))
        else:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(tex_path))

    def populate_custom_shader_parameters(self, material_data):
        # 1. Clear existing widgets from customShaderGrid
        while self.customShaderGrid.count():
            item = self.customShaderGrid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        # Reset shader header & variation dropdown cleanly
        self.shaderVariationCombo.blockSignals(True)
        self.shaderVariationCombo.clear()
        self.shaderVariationCombo.addItem("")  # Empty option for "no variation"

        shader_pfk = material_data.get("shader") or material_data.get("customShader")
        if not shader_pfk:
            self.shaderPathLabel.setText("None")
            self.shaderVariationCombo.blockSignals(False)
            return

        mod_pfk = getattr(self.engine.registry, "MOD_PFK", {})
        pfk_entry = mod_pfk.get(str(shader_pfk)) or {}
        sources = pfk_entry.get("source") or []
        if isinstance(sources, str):
            sources = [sources]

        if not sources:
            self.shaderPathLabel.setText(f"{shader_pfk} (missing source)")
            self.shaderVariationCombo.blockSignals(False)
            return

        # Display raw virtual path (e.g. "$data/shaders/vehicleShader.xml") and PFK
        self.shaderPathLabel.setText(f"{sources[0]} [{shader_pfk}]")

        resolved = self.engine.resolve_path(sources[0])
        shader_path = resolved[0] if isinstance(resolved, (tuple, list)) else resolved

        if not shader_path or not os.path.isfile(shader_path):
            print(f"[Shader] Could not locate shader XML for PFK {shader_pfk}: {shader_path}")
            self.shaderVariationCombo.blockSignals(False)
            return

        # 2. Parse <Parameters> and <Variations>
        shader_defs, variations = self._parse_shader_xml(shader_path)
        current_values = material_data.get("parameters") or {}

        # Populate variation dropdown and select active customShaderVariation
        for vname in variations:
            self.shaderVariationCombo.addItem(vname)

        active_var = str(current_values.get("customShaderVariation") or "")
        var_idx = self.shaderVariationCombo.findText(active_var)
        if var_idx >= 0:
            self.shaderVariationCombo.setCurrentIndex(var_idx)
        elif active_var:
            # Preserve unknown/custom variation string if not listed in XML
            self.shaderVariationCombo.addItem(active_var)
            self.shaderVariationCombo.setCurrentText(active_var)

        self.shaderVariationCombo.blockSignals(False)

        # 3. Build parameter rows and connect live edit handlers
        row_font = QFont("Consolas", 12)

        for row_idx, pdef in enumerate(shader_defs):
            pname = pdef["name"]
            ptype = pdef["type"]
            xml_default = pdef["default"]

            raw_val = current_values.get(pname)
            if isinstance(raw_val, str):
                vals = [float(x) for x in raw_val.split()]
            elif isinstance(raw_val, (list, tuple)):
                vals = [float(x) for x in raw_val]
            elif raw_val is not None:
                vals = [float(raw_val)]
            else:
                vals = xml_default

            label = QtWidgets.QLabel(pname)
            label.setFont(row_font)
            label.setAlignment(
                QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignTop
            )
            label.setContentsMargins(0, 2, 8, 0)
            if pdef["description"]:
                label.setToolTip(pdef["description"])

            if ptype == "float4":
                widget = Vector4DWidget()
                widget.setFont(row_font)
                widget.setMaximumWidth(120)
                vec_values = (vals + [0.0, 0.0, 0.0, 0.0])[:4]
                widget.set_values(vec_values)
                spinboxes = [widget.spin_x, widget.spin_y, widget.spin_z, widget.spin_w]
                for sb in spinboxes:
                    sb.valueChanged.connect(
                        lambda _, n=pname, sbs=spinboxes, d=xml_default, t=ptype: self.on_shader_param_changed(n, sbs, d, t)
                    )

            elif ptype == "float3":
                widget = Vector3DWidget()
                widget.setFont(row_font)
                widget.setMaximumWidth(120)
                vec_values = (vals + [0.0, 0.0, 0.0])[:3]
                widget.set_values(vec_values)
                spinboxes = [widget.spin_x, widget.spin_y, widget.spin_z]
                for sb in spinboxes:
                    sb.valueChanged.connect(
                        lambda _, n=pname, sbs=spinboxes, d=xml_default, t=ptype: self.on_shader_param_changed(n, sbs, d, t)
                    )

            elif ptype == "float2":
                widget = QtWidgets.QWidget()
                widget.setMaximumWidth(120)
                vbox = QtWidgets.QVBoxLayout(widget)
                vbox.setContentsMargins(0, 0, 0, 0)
                vec_values = (vals + [0.0, 0.0])[:2]
                spinboxes = []
                for idx in range(2):
                    sb = QtWidgets.QDoubleSpinBox()
                    sb.setFont(row_font)
                    sb.setFrame(idx == 1)
                    sb.setDecimals(4)
                    sb.setRange(-99999.0, 99999.0)
                    sb.setSingleStep(0.05)
                    sb.setValue(vec_values[idx])
                    vbox.addWidget(sb)
                    spinboxes.append(sb)
                for sb in spinboxes:
                    sb.valueChanged.connect(
                        lambda _, n=pname, sbs=spinboxes, d=xml_default, t=ptype: self.on_shader_param_changed(n, sbs, d, t)
                    )

            else:
                widget = QtWidgets.QDoubleSpinBox()
                widget.setFont(row_font)
                widget.setFixedHeight(18)
                widget.setMaximumWidth(120)
                widget.setDecimals(4)
                min_v = pdef["min"][0] if pdef["min"] else -99999.0
                max_v = pdef["max"][0] if pdef["max"] else 99999.0
                widget.setRange(min_v, max_v)
                widget.setSingleStep(0.05)
                widget.setValue(vals[0] if vals else 0.0)
                widget.valueChanged.connect(
                    lambda _, n=pname, sbs=[widget], d=xml_default, t=ptype: self.on_shader_param_changed(n, sbs, d, t)
                )

            self.customShaderGrid.addWidget(
                label, row_idx, 0, QtCore.Qt.AlignmentFlag.AlignTop
            )
            self.customShaderGrid.addWidget(widget, row_idx, 1)

        self.customShaderGrid.setColumnStretch(0, 0)
        self.customShaderGrid.setColumnStretch(1, 0)
        self.customShaderGrid.setRowStretch(len(shader_defs), 1)

    def _parse_shader_xml(self, xml_path):
        """Parses <Parameters> and <Variations> from a Giants CustomShader XML file."""

        params = []
        variations = []
        try:
            tree = ET.parse(xml_path)
            root = tree.getroot()
        except ET.ParseError as e:
            print(f"[Shader] XML parse error in {xml_path}: {e}")
            return params, variations

        for var_el in root.findall(".//Variations/Variation"):
            vname = var_el.get("name")
            if vname:
                variations.append(vname)

        for param_el in root.findall(".//Parameters/Parameter"):
            name = param_el.get("name")
            if not name:
                continue

            param_type = (param_el.get("type") or "float").lower()
            default_str = param_el.get("defaultValue") or ""
            min_str = param_el.get("minValue") or ""
            max_str = param_el.get("maxValue") or ""

            params.append({
                "name": name,
                "type": param_type,
                "group": param_el.get("group") or "",
                "default": [float(v) for v in default_str.split()] if default_str else [],
                "min": [float(v) for v in min_str.split()] if min_str else [],
                "max": [float(v) for v in max_str.split()] if max_str else [],
                "description": param_el.get("description") or "",
            })

        return params, variations

    # Connect once in __init__:
    # self.shaderVariationCombo.currentTextChanged.connect(self.on_shader_variation_changed)

    def on_shader_variation_changed(self, text):
        psk_id, slot_row = self._get_active_psk_and_slot()
        if not psk_id:
            return
        mat_dict = self.get_editable_material_dict(psk_id, slot_row)
        if not mat_dict:
            return

        _, orig_mat = self._get_original_material_for_slot(psk_id, slot_row)
        orig_params = (orig_mat or {}).get("parameters", {})
        params = mat_dict.setdefault("parameters", {})

        val = text.strip()
        if not val and "customShaderVariation" not in orig_params:
            params.pop("customShaderVariation", None)
        else:
            params["customShaderVariation"] = val

        self._cleanup_unmodified_draft(psk_id, slot_row)

    def on_shader_param_changed(self, param_name, spinboxes, xml_default, ptype):
        psk_id, slot_row = self._get_active_psk_and_slot()
        if not psk_id:
            return
        mat_dict = self.get_editable_material_dict(psk_id, slot_row)
        if not mat_dict:
            return

        _, orig_mat = self._get_original_material_for_slot(psk_id, slot_row)
        orig_params = (orig_mat or {}).get("parameters", {})
        params = mat_dict.setdefault("parameters", {})

        vals = [round(sb.value(), 6) for sb in spinboxes]
        # Clean int/float representation matching YAML output (e.g. 2.0 -> 2, 0.8 -> 0.8)
        clean_vals = [int(v) if v.is_integer() else v for v in vals]

        # Normalize xml_default to the same length for comparison
        padded_default = (xml_default + [0.0] * len(vals))[:len(vals)]
        is_xml_default = all(abs(a - b) < 1e-5 for a, b in zip(vals, padded_default))

        if is_xml_default and param_name not in orig_params:
            params.pop(param_name, None)
        else:
            orig_val = orig_params.get(param_name)
            if isinstance(orig_val, list):
                params[param_name] = clean_vals
            elif ptype == "float" and len(clean_vals) == 1:
                params[param_name] = clean_vals[0]
            else:
                params[param_name] = clean_vals

        self._cleanup_unmodified_draft(psk_id, slot_row)

    def debug_dump_local_reg(self):
        selected_i3d = self.i3dSelect.currentText()
        clean_psk = self.engine.registry.MOD_PSK.get(selected_i3d, {})
        local_psk = self.engine.registry.LOCAL_PSK
        local_pmk = self.engine.registry.LOCAL_PMK
        # print("")
        # print("\n" + "=" * 50)
        # print(f"[DEBUG DUMP] Active .i3d: {selected_i3d}")
        # print("selected_i3d")
        # print(selected_i3d)
        # print("clean_psk")
        # print(clean_psk)
        print("local_psk")
        print(local_psk)
        print("local_pmk")
        print(local_pmk)
        # Show only PSK nodes that actually changed from MOD_PSK
        diffs = {
            psk_id: data
            for psk_id, data in local_psk.items()
            if data != clean_psk.get(psk_id)
        }
        print(f"Modified PSK Nodes ({len(diffs)}):")
        pprint.pprint(diffs)

        print(f"\nLOCAL_PMK Drafts ({len(local_pmk)}):")
        pprint.pprint(local_pmk)
        print("=" * 50 + "\n")

class ScanWorker(QtCore.QThread):
    finished_scan = QtCore.pyqtSignal(str, str, str, list)

    def __init__(self, engine, path):
        super().__init__()
        self.engine = engine
        self.path = path

    def run(self):
        if hasattr(self.engine, "scan_materials"):
            summary, _, _, elapsed_time, title_text, found_i3ds = self.engine.scan_materials(self.path)
        else:
            summary, elapsed_time, title_text, found_i3ds = (
                "Scan logic pending integration in engine", "0.0s", "Scan Results", []
            )
        self.finished_scan.emit(title_text, summary, elapsed_time, found_i3ds)

def create_color_swatch_from_material(params, width=64, height=32):
    """
    Explores the parameters dictionary for color arrays and returns a QIcon swatch.
    Prioritizes colorScale > diffuseColor > any color-like key.
    """
    print(f"create_color_swatch_from_material - params ={params}")
    if not isinstance(params, dict):
        params = {}

    target_color_data = None

    # Priority 1: Check colorScale
    if "colorScale" in params and params["colorScale"]:
        target_color_data = params["colorScale"]
    
    # Priority 2: Fallback to diffuseColor
    elif "diffuseColor" in params and params["diffuseColor"]:
        target_color_data = params["diffuseColor"]

    # Priority 3: Scan dynamically for any other parameter key with 'color' in the name
    else:
        for key, val in params.items():
            if "color" in key.lower() and isinstance(val, (list, tuple)) and len(val) >= 3:
                target_color_data = val
                break

    qcolor = None

    if target_color_data:
        # Handle string format ("0.8 0.8 0.8 1.0") if unparsed from YAML
        if isinstance(target_color_data, str):
            try:
                target_color_data = [float(x) for x in target_color_data.strip().split()]
            except ValueError:
                target_color_data = None

        if isinstance(target_color_data, (list, tuple)) and len(target_color_data) >= 3:
            # Clamp values to 0.0–1.0 for QColor.fromRgbF
            r = max(0.0, min(float(target_color_data[0]), 1.0))
            g = max(0.0, min(float(target_color_data[1]), 1.0))
            b = max(0.0, min(float(target_color_data[2]), 1.0))
            
            # If colorScale evaluated to pure black [0,0,0], check if diffuse has actual color
            if r == 0.0 and g == 0.0 and b == 0.0 and "diffuseColor" in params:
                diffuse = params["diffuseColor"]
                if isinstance(diffuse, (list, tuple)) and len(diffuse) >= 3:
                    r = max(0.0, min(float(diffuse[0]), 1.0))
                    g = max(0.0, min(float(diffuse[1]), 1.0))
                    b = max(0.0, min(float(diffuse[2]), 1.0))

            qcolor = QColor.fromRgbF(r, g, b)

    # Default fallback swatch if no valid color keys exist
    if not qcolor or not qcolor.isValid():
        qcolor = QColor(100, 100, 100)

    pixmap = QPixmap(width, height)
    pixmap.fill(qcolor)
    return QIcon(pixmap)

def create_swatch_from_dds(dds_path, width=64, height=32):
    """Loads a .dds texture file via Pillow and converts it to a QIcon thumbnail."""
    # print(f"create_swatch_from_dds - dds_path = {dds_path}")
    try:
        if dds_path and os.path.isfile(dds_path):
            with Image.open(dds_path) as img:
                img = img.convert("RGBA")
                img = img.resize((width, height), Image.Resampling.LANCZOS)
                data = img.tobytes("raw", "RGBA")
                qimg = QImage(data, width, height, QImage.Format.Format_RGBA8888)
                return QIcon(QPixmap.fromImage(qimg))
    except Exception as e:
        print(f"[WARN] Failed to load DDS swatch from '{dds_path}': {e}")
    
    # Fallback placeholder icon
    fallback = QPixmap(width, height)
    fallback.fill(QtCore.Qt.GlobalColor.darkGray)
    return QIcon(fallback)

def main():
    print("MajikModder")
    print("Starting MajikModder...")
    # rename_materials_with_pmk("START_DIR)
    # rename_nodes_with_psk(START_DIR)
    # build_giants_pmks(START_DIR)
    # generate_i3d(START_DIR)
    app = QtWidgets.QApplication(sys.argv)
    
    # 1. Initialize backend Engine
    engine = Engine()
    engine.env = {
    "GLOBALS": engine.resolve_path(GLOBALS)[0],
    "VERSION": VERSION
    }
    
    # 2. Instantiate UI window first, providing the engine reference
    ui = UI(engine)
    engine.ui = ui
    ui.show()
    
    # 3. Run startup sequence using the live window (fulfilling ui.load() and UI text reading/writing)
    startup(ui)
    ui.populate_environment()
    # 4. Load game executable icon if detected in the environment
    if "GAME_EXE" in engine.env and engine.env["GAME_EXE"] and os.path.exists(engine.env["GAME_EXE"]):
        load_icon_from_exe_into_label(engine.env["GAME_EXE"], ui.FS25ImageLabel, index=0)
        
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

def save_regs():
    save_yaml(GLOBAL_YAML, {
        "PFKreg": GLOBAL_PFK,
        "PMKreg": GLOBAL_PMK,
        "PSKreg": GLOBAL_PSK
    })

    save_yaml(MOD_YAML, {
        f"{MOD_NAME}_PFKreg": MOD_PFK,
        f"{MOD_NAME}_PMKreg": MOD_PMK,
        f"{MOD_NAME}_PSKreg": MOD_PSK
    })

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

def pmk_lookup(mid):
    """
    Material lookup for PMKs.
    """
    if mid in GLOBAL_PMK:
        return GLOBAL_PMK[mid]
    raise RuntimeError(f"Missing PMK for materialId {mid}")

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
