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
import os
import sys
import ctypes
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
        self.run_flag = False

        # UI Visual Initializations
        self.labelVersion.setText(f" v {VERSION} ")
        logo_image_path = "D:/Pictures/websites/majiksunshine_animation.gif"
        if os.path.exists(logo_image_path):
            self.logoImageLabel.setPixmap(QPixmap(logo_image_path))
        self.FS25ImageLabel.setText("FS25\nCompatible")

        # 1. Connect tree clicks to update the display labels on the main window
        self.MajikTreeWidget.node_selected.connect(self.update_node_display)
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
            self.MajikTreeWidget.populate_from_psk()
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
        # Clear previous scan styles/texts
        #self.scanResults.setText("")
        #self.scanResults.setStyleSheet("")
        #self.Header1label.setText("")
        #self.Header1label.setStyleSheet("")
        #self.Footer1label.setText("")
        #self.Footer1label.setStyleSheet("")
        #self.resultsLineTop.setStyleSheet("")
        #self.resultsLineBottom.setStyleSheet("")
        
        # Route through engine if scan functionality exists
        if hasattr(self.engine, "scan_materials"):
            summary, summary_titles, summary_results, elapsed_time, title_text = self.engine.scan_materials(path)
        else:
            summary, elapsed_time, title_text = "Scan logic pending integration in engine", "0.0s", "Scan Results"
        self.set_display1(title_text, summary, elapsed_time)
        #self.Header1label.setText(title_text)
        #self.Footer1label.setText(elapsed_time)
        #self.scanResults.setText(summary)
        
        # Apply warning/success theme styling
        #style_sheet = "background-color: #7D0000; color: white;"
        #self.scanResults.setStyleSheet(style_sheet)
        #self.Header1label.setStyleSheet(style_sheet)
        #self.Footer1label.setStyleSheet(style_sheet)
        #self.resultsLineTop.setStyleSheet("background-color: white;")
        #self.resultsLineBottom.setStyleSheet("background-color: white;")

    def run_generate_i3d(self):
        raw = self.writei3d1Directory.text().strip()
        i3d_file = raw.strip('"').strip("'")
        
        if not i3d_file:
            print("[WARN] No I3D output path provided.")
            return

        # Resolve path: use absolute path as-is, otherwise join with LOCAL_REPO
        if not os.path.isabs(i3d_file):
            local_repo = self.engine.env.get("LOCAL_REPO", script_dir)
            i3d_file = os.path.join(local_repo, i3d_file)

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
    def update_node_display(self, psk_id, node_name, node_path):
        """Updates the main window's display labels when a node is clicked."""
        mod_name = self.engine.env["MOD_NAME"]
        mod_name = f"{mod_name}.i3d"
        psk_reg = self.engine.registry.LOCAL_PSK[mod_name][psk_id]
        self.display_psk.setText(psk_id)
        self.display_psk_name.setText(node_name)
        self.display_psk_path.setText(node_path)
        self.display_psk_type.setText(psk_reg["type"])

    def on_save_clicked(self):
        # Grab mod_name from wherever your UI tracks it (e.g., a dropdown or engine state)
        mod_name = self.engine.env["MOD_NAME"]
        
        # Call the tree widget's serialization method
        success = self.MajikTreeWidget.save_tree_to_registry()
        if not success:
            return
        
        # Package and save to YAML using the environment path
        payload = {
            f"{mod_name}_PFKreg": self.engine.registry.LOCAL_PFK,
            f"{mod_name}_PMKreg": self.engine.registry.LOCAL_PMK,
            f"{mod_name}_PSKreg": self.engine.registry.LOCAL_PSK
        }
        
        local_yaml = self.engine.env.get("LOCAL_YAML") if self.engine.env else None
        if local_yaml:
            save_yaml(local_yaml, payload)
            print(f"[INFO] Registry saved successfully to {local_yaml}.")

    def on_cancel_clicked(self):
        # Discard UI changes and repopulate the tree straight from the clean in-memory registry
        mod_name = self.engine.env["MOD_NAME"]
        self.MajikTreeWidget.populate_from_psk()
        print("[INFO] UI edits discarded; tree reset from memory.")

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

    save_yaml(LOCAL_YAML, {
        f"{MOD_NAME}_PFKreg": LOCAL_PFK,
        f"{MOD_NAME}_PMKreg": LOCAL_PMK,
        f"{MOD_NAME}_PSKreg": LOCAL_PSK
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
