import os
import importlib.util
from pathlib import Path
from zPerseusLogger import logger
from zBPLoader import is_bp_enabled
from zPath import PROJECT_ROOT

def load_plugins(app):
    """
    遍历 plugin 目录下所有插件文件夹，
    寻找 plugin/<plugin_name>/mainpart/main.py，
    导入其中符合规范的 Blueprint 路由变量（例如 plugin_bp、bp 或以 _bp 结尾的变量），
    同时读取插件中定义的 PLUGIN_NAME（自定义昵称）等元数据，
    配合 zBPLoader 的开关控制（开关名为 plugin_<plugin_name> 或插件名本身），
    统一注册到 Flask app 中。
    """
    plugin_root = PROJECT_ROOT / "plugin"
    if not plugin_root.exists() or not plugin_root.is_dir():
        logger.info("plugin 目录不存在，跳过插件加载。")
        return

    # 确保 plugin 目录及父目录可以被正确当作包导入或动态加载
    for item in plugin_root.iterdir():
        if not item.is_dir():
            continue
        plugin_name = item.name
        # 忽略以 . 开头的隐藏文件夹或 __pycache__
        if plugin_name.startswith(".") or plugin_name == "__pycache__":
            continue

        mainpart_path = item / "mainpart" / "main.py"
        if not mainpart_path.exists():
            logger.debug(f"插件 [{plugin_name}] 未找到 mainpart/main.py，跳过。")
            continue

        # 检查功能开关：支持配置项 plugin_<plugin_name> 或 <plugin_name>
        switch_key = f"plugin_{plugin_name}"
        # 如果 zBPLoader 中未配置，is_bp_enabled 会自动将其初始化为 false 并保存
        if not is_bp_enabled(switch_key):
            logger.info(f"插件 [{plugin_name}] 对应的 Blueprint 开关 [{switch_key}] 未开启，跳过加载。")
            continue

        try:
            # 动态加载 plugin.<plugin_name>.mainpart.main 模块
            module_name = f"plugin.{plugin_name}.mainpart.main"
            spec = importlib.util.spec_from_file_location(module_name, str(mainpart_path))
            if spec is None or spec.loader is None:
                logger.error(f"无法为插件 [{plugin_name}] 创建模块加载规范。")
                continue
            
            plugin_mod = importlib.util.module_from_spec(spec)
            # 放入 sys.modules 中，防止相对导入等问题
            import sys
            sys.modules[module_name] = plugin_mod
            spec.loader.exec_module(plugin_mod)

            # 获取自定义昵称 PLUGIN_NAME，若无则使用插件文件夹名
            custom_nickname = getattr(plugin_mod, "PLUGIN_NAME", plugin_name)

            # 寻找 Blueprint 路由变量：
            # 规范要求：路由变量名统一为 plugin_bp，也兼容 bp 或以 _bp 结尾的变量
            bp_obj = None
            bp_var_name = None
            
            # 优先查找标准约定的 plugin_bp
            if hasattr(plugin_mod, "plugin_bp"):
                bp_obj = getattr(plugin_mod, "plugin_bp")
                bp_var_name = "plugin_bp"
            elif hasattr(plugin_mod, "bp"):
                bp_obj = getattr(plugin_mod, "bp")
                bp_var_name = "bp"
            else:
                # 查找任何以 _bp 结尾的 Flask Blueprint 对象
                for attr_name in dir(plugin_mod):
                    if attr_name.endswith("_bp"):
                        attr_val = getattr(plugin_mod, attr_name)
                        # 判断是否为 flask.Blueprint
                        from flask import Blueprint
                        if isinstance(attr_val, Blueprint):
                            bp_obj = attr_val
                            bp_var_name = attr_name
                            break

            if bp_obj is not None:
                app.register_blueprint(bp_obj)
                logger.success(f"成功加载并注册插件 [{plugin_name}]（昵称: {custom_nickname}）的 Blueprint: {bp_var_name}")
            else:
                logger.error(f"插件 [{plugin_name}] 的 main.py 中未找到符合规范的 Blueprint 路由变量（如 plugin_bp）。")

        except Exception as e:
            logger.exception(f"加载插件 [{plugin_name}] 发生异常: {e}")
