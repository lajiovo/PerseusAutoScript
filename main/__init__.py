import importlib
import sys
from pathlib import Path

# 获取 main 文件夹及 auto-azur 文件夹路径
MODULE_DIR = Path(__file__).resolve().parent
AUTO_AZUR_DIR = MODULE_DIR / "auto-azur"
for _dir in (str(AUTO_AZUR_DIR), str(MODULE_DIR)):
    if _dir not in sys.path:
        sys.path.insert(0, _dir)

# 兼容外部模块（如 QBot/morecmd.py）直接 import zPerseusLogger
import core.xPerseusLogger as _x_logger
sys.modules.setdefault("zPerseusLogger", _x_logger)

import zOnepush
