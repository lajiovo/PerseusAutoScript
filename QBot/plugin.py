import os
import importlib.util
from pathlib import Path
from config import zPath

def get_qbot_plugins(data_mgr=None):
    plugins_list = []
    plugin_root = zPath.PROJECT_ROOT / "plugin"
    if not plugin_root.exists() or not plugin_root.is_dir():
        return plugins_list

    for item in plugin_root.iterdir():
        if not item.is_dir() or item.name.startswith(".") or item.name == "__pycache__":
            continue

        qbotpart_path = item / "qbotpart" / "main.py"
        if not qbotpart_path.exists():
            continue

        try:
            module_name = f"plugin.{item.name}.qbotpart.main"
            spec = importlib.util.spec_from_file_location(module_name, str(qbotpart_path))
            if spec is None or spec.loader is None:
                continue
            
            plugin_mod = importlib.util.module_from_spec(spec)
            import sys
            sys.modules[module_name] = plugin_mod
            spec.loader.exec_module(plugin_mod)

            custom_nickname = getattr(plugin_mod, "PLUGIN_NAME", item.name)
            handler = None

            if hasattr(plugin_mod, "get_handler") and callable(plugin_mod.get_handler):
                try:
                    handler = plugin_mod.get_handler(data_mgr=data_mgr)
                except Exception:
                    handler = plugin_mod.get_handler()

            if handler is None:
                for attr_name in ("handler_instance", "handler", "plugin_handler"):
                    if hasattr(plugin_mod, attr_name):
                        handler = getattr(plugin_mod, attr_name)
                        break

            if handler is None and hasattr(plugin_mod, "handle"):
                handler = plugin_mod

            if handler is not None:
                if hasattr(handler, "data_mgr") and handler.data_mgr is None and data_mgr is not None:
                    handler.data_mgr = data_mgr

                plugins_list.append({
                    "name": custom_nickname,
                    "folder": item.name,
                    "handler": handler
                })
        except Exception:
            pass

    return plugins_list
