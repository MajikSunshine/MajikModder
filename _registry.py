# _registry.py

class Registry:
    def __init__(self):
        self.GLOBAL_PFK = None
        self.GLOBAL_PMK = None
        self.GLOBAL_PSK = None
        self.MOD_PFK = None
        self.MOD_PMK = None
        self.MOD_PSK = None
        self.LOCAL_PSK = None

class Engine:
    def __init__(self):
        self.env = None
        self.registry = None
