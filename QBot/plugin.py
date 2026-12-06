import os
import importlib.util
from pathlib import Path
from config import zPath

def get_qbot_plugins():
    """
    扫描 plugin 目录下所有插件文件夹，
    寻找 plugin/<plugin_name>/qbotpart/main.py，
    导入其中定义的 QBot 插件模块，
    收集包含字典昵称（PLUGIN_NAME）与处理实例（handler_instance 或 handler）的字典项，
    统一汇集成 plugin 列表返回。
    """
    plugins_list = []
    plugin_root = zPath.PROJECT_ROOT / "plugin"
    if not plugin_root.exists() or not plugin_root.is_dir():
        print("plugin 目录不存在，跳过 QBot 插件加载。")
        return plugins_list

    for item in plugin_root.iterdir():
        if not item.is_dir():
            continue
        plugin_name = item.name
        if plugin_name.startswith(".") or plugin_name == "__pycache__":
            continue

        qbotpart_path = item / "qbotpart" / "main.py"
        if not qbotpart_path.exists():
            print(f"QBot 插件 [{plugin_name}] 未找到 qbotpart/main.py，跳过。")
            continue

        try:
            module_name = f"plugin.{plugin_name}.qbotpart.main"
            spec = importlib.util.spec_from_file_location(module_name, str(qbotpart_path))
            if spec is None or spec.loader is None:
                print(f"无法为 QBot 插件 [{plugin_name}] 创建模块加载规范。")
                continue
            
            plugin_mod = importlib.util.module_from_spec(spec)
            import sys
            sys.modules[module_name] = plugin_mod
            spec.loader.exec_module(plugin_mod)

            # 获取自定义昵称 PLUGIN_NAME，若无则使用插件文件夹名
            custom_nickname = getattr(plugin_mod, "PLUGIN_NAME", plugin_name)

            # 获取处理实例：支持 handler_instance, handler 或 plugin_handler
            handler = None
            for attr_name in ("handler_instance", "handler", "plugin_handler"):
                if hasattr(plugin_mod, attr_name):
                    handler = getattr(plugin_mod, attr_name)
                    break

            # 如果模块本身具有 handle 方法或可直接调用，也支持把模块自身作为实例
            if handler is None and hasattr(plugin_mod, "handle"):
                handler = plugin_mod

            if handler is not None:
                plugins_list.append({
                    "name": custom_nickname,
                    "folder": plugin_name,
                    "handler": handler
                })
                print(f"成功加载 QBot 插件: [{plugin_name}] (昵称: {custom_nickname})")
            else:
                print(f"QBot 插件 [{plugin_name}] 的 qbotpart/main.py 中未找到有效的处理实例（如 handler_instance）。")

        except Exception as e:
            print(f"加载 QBot 插件 [{plugin_name}] 发生异常: {e}")

    return plugins_list
