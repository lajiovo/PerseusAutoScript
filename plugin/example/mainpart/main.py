from flask import Blueprint, jsonify

# 统一规范：
# 1. 路由变量名统一为 plugin_bp (或通过函数、特定命名导出， loader 支持多种常见规范如 plugin_bp, bp, xxx_bp 等)
# 2. 插件需定义 PLUGIN_NAME (自定义昵称/名称) 及相关元数据

PLUGIN_NAME = "示例插件 (Example Plugin)"
PLUGIN_VERSION = "1.0.0"

plugin_bp = Blueprint("example_plugin", __name__, url_prefix="/example")

@plugin_bp.route("/", methods=["GET"])
def example_index():
    return jsonify({
        "code": 200,
        "message": f"欢迎使用 {PLUGIN_NAME}！",
        "status": "success"
    })

@plugin_bp.route("/hello", methods=["GET"])
def example_hello():
    return jsonify({
        "code": 200,
        "data": "Hello from example plugin mainpart!"
    })
