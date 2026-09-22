# _yaml.py
# Centralized YAML helpers for MajikModder V2

import yaml
import os

def load_yaml(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def save_yaml(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            yaml.safe_dump(data, f, sort_keys=False)
        print(f"Saved YAML: {path}")
    except Exception as e:
        print(f"Failed to save YAML: {path}")
        print(f"Error: {e}")
