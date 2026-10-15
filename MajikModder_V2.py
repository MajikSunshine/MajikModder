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

from PyQt6 import QtWidgets, uic, QtCore
from PyQt6.QtGui import QImage, QPixmap

from engine import Engine
from _env import startup, init_mod_env
from _compiler import generate_i3d
from _widgets import MajikTreeWidget
from _yaml import load_yaml, save_yaml

# script location detection
script_dir = os.path.dirname(os.path.abspath(__file__))
workspace_file = os.path.join(script_dir, "MAIN_ROOT.txt")
if os.path.isfile(workspace_file):
    with open(workspace_file, "r") as f:
        MAIN_ROOT = f.read().strip()
else:
    MAIN_ROOT = script_dir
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
        uic.loadUi(ui_path, self)
        self.tabWidget.setCurrentIndex(0)
        self.run_flag = False
        # self.A_translationVector.set_label("translation")
        # self.B_rotationVector.set_label("rotation")
        # self.C_scaleVector.set_label("scale")
        # UI Visual Initializations
        self.labelVersion.setText(f" v {VERSION} ")
        logo_image_path = "D:/Pictures/websites/majiksunshine_animation.gif"
        if os.path.exists(logo_image_path):
            self.logoImageLabel.setPixmap(QPixmap(logo_image_path))
        self.FS25ImageLabel.setText("FS25\nCompatible")

        # 1. Connect tree clicks to update the display labels on the main window
        self.MajikTreeWidget.node_selected.connect(self.load_node_transforms)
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
                widget.clicked.connect(self.save_current_node_attributes)
            elif w_type in ("int", "float"):
                widget.valueChanged.connect(self.save_current_node_attributes)
            elif w_type == "str":
                widget.textChanged.connect(self.save_current_node_attributes)
            elif w_type == "combo":
                widget.currentTextChanged.connect(self.save_current_node_attributes)

    def load(self):
        """Lifecycle hook called by _env.startup()"""
        pass

    def setEngine(self, engine):
        self.engine = engine

    def setDataDirectory(self):
        raw = self.setGameDataDirectory.text().strip()
        path = raw.strip('"').strip("'")
        if self.engine:
            self.engine.env["DATA"] = path

    def setModsDirectory(self):
        raw = self.setGameModsDirectory.text().strip()
        path = raw.strip('"').strip("'")
        if self.engine:
            self.engine.env["MODS"] = path

    def setMainDirectory(self):
        raw = self.setMainWorkingDirectory.text().strip()
        path = raw.strip('"').strip("'")
        if self.engine:
            self.engine.env["MAIN_ROOT"] = path
        if not self.run_flag:
            x = startup(path, VERSION, self)
        else:
            x = init_mod_env(path, self.engine.env["MOD_NAME"], self.engine)
        self.engine.env.update(x)
        self.save_main_root(path)
        self.populate_environment()

    def setModDirectory(self):
        raw = self.setCurrentModName.text().strip()
        mod_name = raw.strip('"').strip("'")
        if not self.run_flag:
            startup(self.engine.env["MAIN_ROOT"], VERSION, self)
        else:
            x = init_mod_env(self.engine.env["MAIN_ROOT"], mod_name, self.engine)
            self.engine.env.update(x)
            new_mod_name = self.engine.env["MOD_NAME"]
            print(f"new_mod_name = {new_mod_name}")
            # self.MajikTreeWidget.populate_from_psk()
        self.populate_environment()

    def save_main_root(self, new_root):
        """Saves the given root path to MAIN_ROOT.txt in the script's directory."""
        script_dir = os.path.dirname(os.path.abspath(__file__))
        workspace_file = os.path.join(script_dir, "MAIN_ROOT.txt")
        
        try:
            with open(workspace_file, "w") as f:
                f.write(str(new_root).strip())
            print(f"Successfully saved MAIN_ROOT: {new_root}")
        except Exception as e:
            print(f"Error saving MAIN_ROOT.txt: {e}")

    def on_i3d_selected(self, index):
        selected_i3d = self.i3dSelect.currentText()
        print(f"selected_i3d = {selected_i3d}")
        if not selected_i3d or selected_i3d == "Select None":
            return
        print(f"Switching workspace to: {selected_i3d}")
        
        # Isolate the sandbox completely from the master registry
        self.engine.registry.LOCAL_PSK = copy.deepcopy(self.engine.registry.MOD_PSK.get(selected_i3d, {}))
        self.tabWidget.setCurrentIndex(1)
        self.MajikTreeWidget.populate_from_psk()
        self.setup_transform_bindings()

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
        raw = self.scan1Directory.text().strip()
        path = raw.strip('"').strip("'")
        self.clear_display1()
        self.i3dSelect.clear()
        self.i3dSelect.addItem("Select None")
        
        # Route through engine if scan functionality exists
        if hasattr(self.engine, "scan_materials"):
            summary, summary_titles, summary_results, elapsed_time, title_text = self.engine.scan_materials(path)
        else:
            summary, elapsed_time, title_text = "Scan logic pending integration in engine", "0.0s", "Scan Results"
        self.set_display1(title_text, summary, elapsed_time)
        # print("run_scan_materials is calling populate_from_psk")
        # self.MajikTreeWidget.populate_from_psk()
        # self.setup_transform_bindings()
        
        # Apply warning/success theme styling
        #style_sheet = "background-color: #7D0000; color: white;"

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
        
        # General Node Info
        self.display_psk.setText(psk_id)
        self.display_psk_name.setText(psk_reg.get("node_name", ""))
        self.display_psk_path.setText(psk_reg.get("node_path", ""))
        self.display_psk_type.setText(psk_reg.get("node_type", ""))
        
        # Labels for standard vectors
        self.A_translationLabel.setText("translation")
        self.B_rotationLabel.setText("rotation")
        self.C_scaleLabel.setText("scale")

        # Page switching and dictionary-driven loading
        if node_type == "light":
            self.stackedWidget.setCurrentWidget(self.Lights)
            self.colorVector3DWidget.set_label("Color")
            self.colorVector3DWidget.set_vector_string(str(psk_reg.get("color", "0 0 0")))
            # self.load_attributes_from_registry(psk_reg, self.light_widget_map)
            
        elif node_type == "camera":
            self.stackedWidget.setCurrentWidget(self.Cameras)
            
        elif node_type == "shape":
            self.stackedWidget.setCurrentWidget(self.Shapes)
            self.RadioButtonRigidBodyNone.setChecked(True)
            # self.load_attributes_from_registry(psk_reg, self.shape_widget_map)
            
        else:
            self.stackedWidget.setCurrentWidget(self.Transforms)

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
        # Discard UI changes and repopulate the tree straight from the clean in-memory registry
        selected_i3d = self.i3dSelect.currentText()
        print(f"selected_i3d = {selected_i3d}")
        self.engine.registry.LOCAL_PSK = copy.deepcopy(self.engine.registry.MOD_PSK.get(selected_i3d, {}))
        self.MajikTreeWidget.populate_from_psk()
        self.load_attributes_from_registry(self.engine.registry.LOCAL_PSK)
        print("[INFO] UI edits discarded; tree reset from memory.")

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

    def save_attributes_to_registry(self, psk_reg, widget_map):
        """Generic saver for a given widget map."""
        for key, (widget, w_type, _) in widget_map.items():
            if w_type == "bool":
                psk_reg[key] = "true" if widget.isChecked() else "false"
            elif w_type in ("int", "float"):
                psk_reg[key] = str(widget.value())
            elif w_type == "str":
                psk_reg[key] = widget.text()
            elif w_type == "combo":
                psk_reg[key] = widget.currentText()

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

        for key, (widget, w_type, _) in self.master_widget_map.items():
            if w_type == "bool":
                psk_reg[key] = "true" if widget.isChecked() else "false"
            elif w_type in ("int", "float"):
                psk_reg[key] = str(widget.value())
            elif w_type == "str":
                psk_reg[key] = widget.text()
            elif w_type == "combo":
                psk_reg[key] = widget.currentText()

    def setup_transform_bindings(self):
        print("setup_transform_bindings")
        self.MajikTreeWidget.itemSelectionChanged.connect(self.load_node_transforms)
        
        # Added color widget to your original tuple
        for widget in (self.A_translationVector, self.B_rotationVector, self.C_scaleVector, self.colorVector3DWidget):
            widget.spin_x.valueChanged.connect(self.save_node_transforms)
            widget.spin_y.valueChanged.connect(self.save_node_transforms)
            widget.spin_z.valueChanged.connect(self.save_node_transforms)

    def load_node_transforms(self):
        print("load_node_transforms")
        selected_items = self.MajikTreeWidget.selectedItems()
        if not selected_items:
            return
            
        item = selected_items[0]
        psk_id = item.text(2)
        entry = self.engine.registry.LOCAL_PSK.get(psk_id)
        if not entry:
            return
            
        # Added color widget to your original blockSignals tuple
        for widget in (self.A_translationVector, self.B_rotationVector, self.C_scaleVector, self.colorVector3DWidget):
            widget.spin_x.blockSignals(True)
            widget.spin_y.blockSignals(True)
            widget.spin_z.blockSignals(True)

        self.A_translationVector.set_vector_string(entry.get("translation", "0 0 0"))
        self.B_rotationVector.set_vector_string(entry.get("rotation", "0 0 0"))
        self.C_scaleVector.set_vector_string(entry.get("scale", "1 1 1"))
        print(entry.get("node_tag"))
        # Light-only color check
        if str(entry.get("node_tag", "")).lower() == "light":
            self.colorVector3DWidget.setEnabled(True)
            self.colorVector3DWidget.set_vector_string(entry.get("color", "1 1 1"))
        else:
            # self.colorVector3DWidget.clear()
            self.colorVector3DWidget.setEnabled(False)

        # Added color widget to your original unblock tuple
        for widget in (self.A_translationVector, self.B_rotationVector, self.C_scaleVector, self.colorVector3DWidget):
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
        if str(entry.get("node_tag", "")).lower() == "light" and self.colorVector3DWidget.isEnabled():
            entry["color"] = self.colorVector3DWidget.get_vector_string()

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
    engine.env = {"MAIN_ROOT": MAIN_ROOT}
    
    # 2. Instantiate UI window first, providing the engine reference
    ui = UI(engine)
    engine.ui = ui
    ui.show()
    
    # 3. Run startup sequence using the live window (fulfilling ui.load() and UI text reading/writing)
    startup(MAIN_ROOT, VERSION, ui)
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
