# _widgets.py
from PyQt6 import QtWidgets, QtCore
from  _mod_regs import load_mod_regs
from _yaml import load_yaml, save_yaml

class MajikTreeWidget(QtWidgets.QTreeWidget):
    node_selected = QtCore.pyqtSignal(str, str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.engine = None
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.InternalMove)
        self.setHeaderLabels(["Node Name", "Path", "PSK"])
        # Set the first column to stretch (auto-expand) and the second to resize to contents
        # self.header().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.header().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.header().setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.header().setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.itemDoubleClicked.connect(self.on_item_double_clicked)
        self.itemClicked.connect(self.on_item_clicked)

    def populate_from_psk(self):
        self.clear()
        print("populate_from_psk responding...")
        nodes_data = self.engine.registry.LOCAL_PSK
        if not nodes_data:
            print("nodes_data is empty")
            return
        # Store tuples of (psk_id, entry) to avoid mutating the entry dict
        entries_to_process = []
        for psk_id, entry in nodes_data.items():
            entries_to_process.append((str(psk_id), entry))

        def get_sort_key(item_tuple):
            _, entry = item_tuple
            raw = entry["raw_path"]
            if isinstance(raw, list):
                return raw
            return [int(x.strip()) for x in raw.split(",")]

        sorted_entries = sorted(entries_to_process, key=get_sort_key)
        path_item_map = {}

        for psk_id, entry in sorted_entries:
            # Use the local psk_id variable directly for the tree item column
            item = QtWidgets.QTreeWidgetItem([entry["name"], entry["path"], psk_id])
            
            raw_path = entry["raw_path"]
            if isinstance(raw_path, str):
                raw_path = [int(x.strip()) for x in raw_path.split(",")]

            parent_item = None
            if len(raw_path) > 1:
                parent_raw_path = tuple(raw_path[:-1])
                parent_item = path_item_map[parent_raw_path]

            if parent_item:
                parent_item.addChild(item)
            else:
                self.addTopLevelItem(item)

            path_item_map[tuple(raw_path)] = item

        self.expandAll()

    def dropEvent(self, event):
        super().dropEvent(event)
        self.recalculate_giants_paths()
        # self.save_tree_to_registry()
        print("[INFO] Tree node moved. Giants paths recalculated.")

    def recalculate_giants_paths(self):
            """Walks the tree and recalculates column 1 path strings based on current UI positions."""
            
            def update_item_path(item, parent_raw_path):
                # Determine current item's index relative to its parent (or top-level)
                if item.parent() is None:
                    idx = self.indexOfTopLevelItem(item)
                    current_raw_path = [idx]
                else:
                    idx = item.parent().indexOfChild(item)
                    current_raw_path = parent_raw_path + [idx]
                
                # Format the Giants path string precisely according to depth
                if len(current_raw_path) == 1:
                    path_str = f"{current_raw_path[0]}>"
                elif len(current_raw_path) == 2:
                    path_str = f"{current_raw_path[0]}>{current_raw_path[1]}"
                else:
                    root_idx = current_raw_path[0]
                    sub_indices = "|".join(map(str, current_raw_path[1:]))
                    path_str = f"{root_idx}>{sub_indices}"
                
                # Update column 1 visually
                item.setText(1, path_str)
                
                # Recursively update all children with their new raw path context
                for child_idx in range(item.childCount()):
                    update_item_path(item.child(child_idx), current_raw_path)

            # Kick off the recursive walk across all top-level tree roots
            for top_idx in range(self.topLevelItemCount()):
                update_item_path(self.topLevelItem(top_idx), [])

    def _update_node_path(self, item, base_path):
            # Update column 1 visually with the correct Giants path string
            item.setText(1, base_path) 
            # Recursively update children
            child_count = item.childCount()
            for i in range(child_count):
                child_item = item.child(i)
                child_path = f"{base_path}|{i}"
                self._update_node_path(child_item, child_path)

    def save_tree_to_registry(self):
        nodes_data = self.engine.registry.LOCAL_PSK
        
        def process_item_node(item, parent_raw_path, index_in_parent):
            current_raw_path = parent_raw_path + [index_in_parent]
            
            if len(current_raw_path) == 1:
                current_path_str = f"{current_raw_path[0]}>"
            elif len(current_raw_path) == 2:
                current_path_str = f"{current_raw_path[0]}>{current_raw_path[1]}"
            else:
                current_path_str = f"{current_raw_path[0]}>" + "|".join(map(str, current_raw_path[1:]))

            psk_id = item.text(2)
            found_entry = nodes_data[psk_id] # Will KeyError if ID isn't found
            
            found_entry["name"] = item.text(0)
            found_entry["path"] = current_path_str
            found_entry["raw_path"] = ",".join(map(str, current_raw_path))

            for child_idx in range(item.childCount()):
                process_item_node(item.child(child_idx), current_raw_path, child_idx)

        for top_idx in range(self.topLevelItemCount()):
            process_item_node(self.topLevelItem(top_idx), [], top_idx)

        return True

    def on_item_clicked(self, item, column):
            # Extract values directly from the tree columns
            node_name = item.text(0)
            node_path = item.text(1)
            psk_id = item.text(2)
            
            print(f"[INFO] Clicked node: {node_name} | Path: {node_path} | PSK: {psk_id}")
            self.node_selected.emit(psk_id, node_name, node_path)
            # Update the QLabel widgets (assuming these are attributes on your window/widget)
            # UI.display_psk.setText(psk_id)
            # UI.display_psk_name.setText(node_name)
            # UI.display_psk_path.setText(node_path)

    def on_item_double_clicked(self, item, column):
            # Retrieve the node path stored in UserRole during population
            node_path = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
            node_name = item.text(0)
            
            print(f"[INFO] Double-clicked node: {node_name} with path: {node_path}")
            
    def open_node_details(self, node_name, node_path):
            # Example of launching your separate window
            # detail_window = MajikNodeDetailWindow(node_name, node_path, parent=self)
            # detail_window.exec() # or .show()
            pass

class Vector3DWidget(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.layout = QtWidgets.QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        
        # Always create the label container (hidden by default if empty)
        self.label = QtWidgets.QLabel()
        self.label.hide()
        self.layout.addWidget(self.label)
        
        self.spin_x = QtWidgets.QDoubleSpinBox()
        self.spin_y = QtWidgets.QDoubleSpinBox()
        self.spin_z = QtWidgets.QDoubleSpinBox()
        
        for spin in (self.spin_x, self.spin_y, self.spin_z):
            spin.setRange(-100000.0, 100000.0)
            spin.setDecimals(4)
            spin.setSingleStep(0.1)
            self.layout.addWidget(spin)

    def set_label(self, text):
        """Sets the label text dynamically after UI initialization."""
        print(f"set_label = {text}")
        self.label.setText(text)
        if text:
            self.label.show()
        else:
            self.label.hide()

    def set_vector_string(self, val_str):
        print(f"val_str = {val_str}")
        if not val_str:
            self.set_values(0.0, 0.0, 0.0)
            return
        try:
            parts = [float(x) for x in val_str.split()]
            if len(parts) == 3:
                self.set_values(parts[0], parts[1], parts[2])
        except (ValueError, AttributeError):
            self.set_values(0.0, 0.0, 0.0)

    def get_vector_string(self):
        return f"{self.spin_x.value()} {self.spin_y.value()} {self.spin_z.value()}"

    def set_values(self, x, y, z):
        self.spin_x.setValue(float(x))
        self.spin_y.setValue(float(y))
        self.spin_z.setValue(float(z))