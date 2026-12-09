# _widgets.py
from PyQt6 import QtWidgets, QtCore
from PyQt6.QtCore import Qt, QSize, QEvent
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QTableWidget, QAbstractItemView
from  _mod_regs import load_mod_regs
from _yaml import load_yaml, save_yaml

class MajikTreeWidget(QtWidgets.QTreeWidget):
    node_selected = QtCore.pyqtSignal(str, str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.engine = None
        font = QFont("Consolas", 12)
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
            item = QtWidgets.QTreeWidgetItem([entry["name"], entry["node_path"], psk_id])
            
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

        def process_item_node(item, parent_raw_path, index_in_parent, parent_item=None):
            current_raw_path = parent_raw_path + [index_in_parent]

            # Calculate Giants path format (0>, 0>0, 0>0|1, etc.)
            if len(current_raw_path) == 1:
                current_path_str = f"{current_raw_path[0]}>"
            elif len(current_raw_path) == 2:
                current_path_str = f"{current_raw_path[0]}>{current_raw_path[1]}"
            else:
                current_path_str = f"{current_raw_path[0]}>" + "|".join(map(str, current_raw_path[1:]))

            psk_id = item.text(2)
            found_entry = nodes_data[psk_id]

            # Sync standard fields
            found_entry["name"] = item.text(0)
            found_entry["node_path"] = current_path_str
            found_entry["raw_path"] = ",".join(map(str, current_raw_path))

            # Sync Parent PSK ID
            found_entry["parent"] = parent_item.text(2) if parent_item else ""

            # Sync Children PSK IDs
            children_ids = []
            for child_idx in range(item.childCount()):
                child_item = item.child(child_idx)
                children_ids.append(child_item.text(2))
                
                # Recurse down, passing 'item' as the parent
                process_item_node(child_item, current_raw_path, child_idx, parent_item=item)

            found_entry["children"] = children_ids

        # Start recursion from root-level items
        for top_idx in range(self.topLevelItemCount()):
            process_item_node(self.topLevelItem(top_idx), [], top_idx, parent_item=None)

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

class Vector3DWidget(QtWidgets.QFrame):  # Keeps QFrame compatibility for Qt Designer
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.setLineWidth(0)
        self.setContentsMargins(0, 0, 0, 0)
        self.layout = QtWidgets.QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(0)
        font = QFont("Consolas", 12)

        # Main Header Label (hidden by default)
        self.header_label = QtWidgets.QLabel()
        self.header_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.header_label.setFont(font)
        self.header_label.hide()
        self.layout.addWidget(self.header_label)

        self.spin_x = QtWidgets.QDoubleSpinBox()
        self.spin_y = QtWidgets.QDoubleSpinBox()
        self.spin_z = QtWidgets.QDoubleSpinBox()
        self.sub_labels = []

        for spin in (self.spin_x, self.spin_y, self.spin_z):
            spin.setRange(-100000.0, 100000.0)
            spin.setDecimals(4)
            spin.setSingleStep(0.1)
            spin.setFont(font)
            spin.setFixedHeight(18)

            # Pair each spinbox with a hidden sub-label in a horizontal row
            row = QtWidgets.QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)

            sub_lbl = QtWidgets.QLabel()
            sub_lbl.setFont(font)
            sub_lbl.setFixedHeight(18)
            sub_lbl.hide()

            row.addWidget(sub_lbl)
            row.addWidget(spin)
            self.layout.addLayout(row)
            self.sub_labels.append(sub_lbl)
        self.spin_x.setFrame(False)
        self.spin_y.setFrame(False)
        self.spin_z.setFrame(True)
        self.spin_z.setFixedHeight(18)

    def set_label(self, text):
        if text:
            self.header_label.setText(text)
            self.header_label.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Preferred,
                QtWidgets.QSizePolicy.Policy.Fixed,  # Prevents vertical stretching
            )
            self.header_label.setFixedHeight(self.header_label.sizeHint().height())
            self.header_label.show()
        else:
            self.header_label.hide()

    def set_sub_labels(self, labels=None):
        """
        Sets individual labels beside X, Y, Z spinboxes.
        Pass a 3-item list/tuple (e.g. ["Smoothness", "Specular", "Metalness"]),
        or None/empty to hide them.
        """
        if not labels:
            for lbl in self.sub_labels:
                lbl.clear()
                lbl.hide()
            return

        for lbl, text in zip(self.sub_labels, labels):
            lbl.setText(str(text))
            if text:
                lbl.show()
            else:
                lbl.hide()

    def set_vector_string(self, val_str):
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

    def set_values(self, *args):
        if len(args) == 1 and isinstance(args[0], (list, tuple)):
            args = args[0]
        if len(args) >= 3:
            self.spin_x.setValue(float(args[0]))
            self.spin_y.setValue(float(args[1]))
            self.spin_z.setValue(float(args[2]))

class Vector4DWidget(QtWidgets.QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.setLineWidth(0)
        self.setContentsMargins(0, 0, 0, 0)
        self.layout = QtWidgets.QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(0)
        font = QFont("Consolas", 12)

        # Main Header Label (hidden by default)
        self.header_label = QtWidgets.QLabel()
        self.header_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.header_label.setFont(font)
        self.header_label.hide()
        self.layout.addWidget(self.header_label)

        self.spin_x = QtWidgets.QDoubleSpinBox()
        self.spin_y = QtWidgets.QDoubleSpinBox()
        self.spin_z = QtWidgets.QDoubleSpinBox()
        self.spin_w = QtWidgets.QDoubleSpinBox()
        self.sub_labels = []

        for spin in (self.spin_x, self.spin_y, self.spin_z, self.spin_w):
            spin.setRange(-100000.0, 100000.0)
            spin.setDecimals(4)
            spin.setSingleStep(0.1)
            spin.setFont(font)
            spin.setFixedHeight(18)

            # Pair each spinbox with a hidden sub-label in a horizontal row
            row = QtWidgets.QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)

            sub_lbl = QtWidgets.QLabel()
            sub_lbl.setFont(font)
            sub_lbl.setFixedHeight(18)
            sub_lbl.hide()

            row.addWidget(sub_lbl)
            row.addWidget(spin)
            self.layout.addLayout(row)
            self.sub_labels.append(sub_lbl)
        self.spin_x.setFrame(False)
        self.spin_y.setFrame(False)
        self.spin_z.setFrame(False)
        self.spin_w.setFrame(True)
        self.spin_w.setFixedHeight(18)

    def set_label(self, text):
        """Sets the main header label dynamically after UI initialization."""
        if text:
            self.header_label.setText(text)
            self.header_label.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Preferred,
                QtWidgets.QSizePolicy.Policy.Fixed,  # Prevents vertical stretching
            )
            self.header_label.setFixedHeight(self.header_label.sizeHint().height())
            self.header_label.show()
        else:
            self.header_label.hide()

    def set_sub_labels(self, labels=None):
        """
        Sets individual labels beside X, Y, Z, W spinboxes.
        Pass a 4-item list/tuple (e.g. ["R", "G", "B", "A"]),
        or None/empty to hide them.
        """
        if not labels:
            for lbl in self.sub_labels:
                lbl.clear()
                lbl.hide()
            return

        for lbl, text in zip(self.sub_labels, labels):
            lbl.setText(str(text))
            if text:
                lbl.show()
            else:
                lbl.hide()

    def set_vector_string(self, val_str):
        if not val_str:
            self.set_values(0.0, 0.0, 0.0, 0.0)
            return
        try:
            parts = [float(x) for x in val_str.split()]
            if len(parts) == 4:
                self.set_values(parts[0], parts[1], parts[2], parts[3])
        except (ValueError, AttributeError):
            self.set_values(0.0, 0.0, 0.0, 0.0)

    def get_vector_string(self):
        return f"{self.spin_x.value()} {self.spin_y.value()} {self.spin_z.value()} {self.spin_w.value()}"

    def set_values(self, *args):
        if len(args) == 1 and isinstance(args[0], (list, tuple)):
            args = args[0]
        if len(args) >= 4:
            self.spin_x.setValue(float(args[0]))
            self.spin_y.setValue(float(args[1]))
            self.spin_z.setValue(float(args[2]))
            self.spin_w.setValue(float(args[3]))

class SafeDropTableWidget(QTableWidget):
    def __init__(self, parent=None, editor_parent=None):
        super().__init__(parent)
        self.editor_parent = editor_parent

    def eventFilter(self, obj, event):
        # When user clicks or tabs into a cell QComboBox, select its row in the table
        if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.FocusIn):
            row = self.indexAt(obj.pos()).row()
            if row >= 0 and self.currentRow() != row:
                self.selectRow(row)
        return super().eventFilter(obj, event)

    def dropEvent(self, event):
        drop_indicator = self.dropIndicatorPosition()
        if drop_indicator == QAbstractItemView.DropIndicatorPosition.OnItem:
            event.ignore()
            return

        super().dropEvent(event)

        if self.editor_parent and hasattr(self.editor_parent, "sync_table_to_registry"):
            self.editor_parent.sync_table_to_registry()
