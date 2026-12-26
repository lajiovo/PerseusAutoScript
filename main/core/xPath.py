from pathlib import Path

def get_project_root():
    current = Path(__file__).resolve().parent

    # 情况1：当前目录就是 main
    if current.name.lower() == "main":
        return current.parent

    # 情况2：当前目录的上一级就是 main
    if current.parent.name.lower() == "main":
        return current.parent.parent

    # 情况3：当前目录下存在 main 文件夹
    main_dir = current / "main"
    if main_dir.is_dir():
        return current

    # 默认返回当前目录
    return current


# 获取目录
PROJECT_ROOT = get_project_root()
print(PROJECT_ROOT)