# _widgets.py
from PyQt6 import QtWidgets, QtCore
from  _local_regs import load_local_regs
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
            """
            Populates the tree using local PSK registry, sorting numerically 
            via raw_path integer lists and using raw_path tuples for clean hierarchy mapping.
            """
            self.clear()
            print(self.engine.env)
            mod_name = self.engine.env["MOD_NAME"]
            psk_registry = self.engine.registry.LOCAL_PSK
            if not psk_registry:
                return

            target_i3d = f"{mod_name}.i3d"
            available_i3d_files = list(psk_registry.keys())

            matching_i3d_key = None
            for key in available_i3d_files:
                if key == target_i3d or key == mod_name:
                    matching_i3d_key = key
                    break
            
            if not matching_i3d_key and len(available_i3d_files) == 1:
                matching_i3d_key = available_i3d_files[0]

            if not matching_i3d_key or matching_i3d_key not in psk_registry:
                print(f"[INFO] No matching i3d data found for '{target_i3d}' in local PSK registry.")
                return

            nodes_data = psk_registry[matching_i3d_key]
            if not nodes_data:
                return

            entries_to_process = []
            if isinstance(nodes_data, dict):
                # nodes_data is keyed by psk_id (e.g., {'4569': {entry_dict}})
                for psk_id, entry in nodes_data.items():
                    if isinstance(entry, dict):
                        # Ensure psk_id is attached or accessible in the entry processing
                        entry["_psk_id"] = str(psk_id)
                        entries_to_process.append(entry)
            elif isinstance(nodes_data, list):
                entries_to_process = nodes_data

            # Helper to normalize and get sort key from raw_path
            def get_sort_key(entry):
                raw = entry.get("raw_path")
                if isinstance(raw, list):
                    return raw
                elif isinstance(raw, str):
                    # Handle comma-separated string storage if applicable
                    return [int(x.strip()) for x in raw.split(",") if x.strip().isdigit()]
                
                # Fallback if raw_path is missing
                path_str = entry.get("path", "")
                return [int(t) for t in path_str.replace(">", "|").split("|") if t.isdigit()]

            sorted_entries = sorted(entries_to_process, key=get_sort_key)

            # Track items by tuple of raw_path for effortless parent lookup
            path_item_map = {}

            for entry in sorted_entries:
                node_name = entry.get("name", "Unnamed")
                node_path = entry.get("path", "")
                psk_id = entry.get("_psk_id", "")
                
                raw = entry.get("raw_path", [])
                if isinstance(raw, str):
                    raw_path = [int(x.strip()) for x in raw.split(",") if x.strip().isdigit()]
                else:
                    raw_path = list(raw)

                if not node_path or not psk_id:
                    continue

                # Create item with 3 columns: [Name, Path, PSK ID]
                item = QtWidgets.QTreeWidgetItem([node_name, node_path, psk_id])

                # Determine parent using raw_path tuple slicing (e.g., [0, 2, 1] parent is [0, 2])
                parent_item = None
                if len(raw_path) > 1:
                    parent_raw_path = tuple(raw_path[:-1])
                    parent_item = path_item_map.get(parent_raw_path)

                if parent_item:
                    parent_item.addChild(item)
                else:
                    self.addTopLevelItem(item)

                # Map this item's raw_path tuple for any future children
                path_item_map[tuple(raw_path)] = item

            self.expandAll()
            print(f"[INFO] Populated tree cleanly with {len(sorted_entries)} numerically sorted nodes from {matching_i3d_key}.")

    def dropEvent(self, event):
        super().dropEvent(event)
        self.recalculate_giants_paths()
        self.save_tree_to_registry()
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
            """
            Scans the current QTreeWidget state and updates the in-memory 
            psk_registry dictionary with new paths, raw_paths, and names 
            using column 2 for direct PSK ID lookups.
            """
            psk_registry = self.engine.registry.LOCAL_PSK
            mod_name = self.engine.env["MOD_NAME"]
            target_i3d = f"{mod_name}.i3d"
            
            # Locate the correct i3d dictionary in the registry
            if target_i3d not in psk_registry:
                keys = list(psk_registry.keys())
                if len(keys) == 1:
                    target_i3d = keys[0]
                else:
                    print(f"[ERROR] Could not find target i3d '{target_i3d}' in registry for saving.")
                    return False

            nodes_data = psk_registry[target_i3d]
            
            # Helper recursive function to walk the tree and generate paths
            def process_item_node(item, parent_raw_path, index_in_parent):
                # Build the current node's raw_path list
                current_raw_path = parent_raw_path + [index_in_parent]
                
                # Determine Giants path string format
                if len(current_raw_path) == 1:
                    current_path_str = f"{current_raw_path[0]}>"
                elif len(current_raw_path) == 2:
                    current_path_str = f"{current_raw_path[0]}>{current_raw_path[1]}"
                else:
                    root_idx = current_raw_path[0]
                    sub_indices = "|".join(map(str, current_raw_path[1:]))
                    current_path_str = f"{root_idx}>{sub_indices}"

                node_name = item.text(0)
                psk_id = item.text(2)  # Directly grab the PSK ID from column 2!
                
                # Direct O(1) dictionary lookup using the PSK ID key
                found_entry = nodes_data.get(psk_id)
                
                if found_entry:
                    found_entry["name"] = node_name
                    found_entry["path"] = current_path_str
                    found_entry["raw_path"] = current_raw_path
                else:
                    print(f"[WARNING] PSK ID '{psk_id}' from tree not found in registry nodes_data.")

                # Recursively process children
                for child_idx in range(item.childCount()):
                    child_item = item.child(child_idx)
                    process_item_node(child_item, current_raw_path, child_idx)

            # Loop through top-level items in the tree widget
            for top_idx in range(self.topLevelItemCount()):
                top_item = self.topLevelItem(top_idx)
                process_item_node(top_item, [], top_idx)

            print(f"[INFO] Tree state successfully serialized back into in-memory registry for {target_i3d}.")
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

    def on_save_clicked(self, mod_name):
        # 1. Serialize the tree state directly into the in-memory LOCAL_PSK dictionary
        success = self.MajikTreeWidget.save_tree_to_registry(self.engine.registry.LOCAL_PSK, mod_name)
        if not success:
            return
        # 2. Package all three local registries using the passed mod_name
        payload = {
            f"{mod_name}_PFKreg": self.engine.registry.LOCAL_PFK,
            f"{mod_name}_PMKreg": self.engine.registry.LOCAL_PMK,
            f"{mod_name}_PSKreg": self.engine.registry.LOCAL_PSK
        }
        # 3. Retrieve the path from the environment and save via save_yaml
        local_yaml = self.env.get("LOCAL_YAML") if self.env else None
        if local_yaml:
            save_yaml(local_yaml, payload)
            print(f"[INFO] Registry saved successfully to {local_yaml}.")
        else:
            print("[ERROR] LOCAL_YAML path is missing from environment.")

    def on_cancel_clicked(self):
        # Just re-populate from the existing in-memory registry, discarding UI edits
        self.MajikTreeWidget.populate_from_psk(self.engine.registry.LOCAL_PSK, self.current_mod_name)
        print("[INFO] UI edits discarded; tree reset from memory.")