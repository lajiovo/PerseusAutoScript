
import os
import sys
import json
import time
import queue
import threading
import subprocess
from pathlib import Path
from core.xConfig import get_config

# ============================================================
# 配置
# ============================================================

DSH_CLI = Path(get_config("dsh.sdk.dsh_cli"))

# 使用之前创建的临时 Home，不触碰桌面 Profile
DSH_HOME = Path(os.environ["TEMP"]) / "dsh-sdk-probe"

# 测试工作目录
WORKSPACE = Path.cwd()

# SDK 初始化所需的模型路由
PROVIDER = "deepseek-official"
MODEL = "deepseek-v4-flash"

START_TIMEOUT = 90

# ============================================================
# 检查
# ============================================================

if not DSH_CLI.exists():
    raise FileNotFoundError(f"找不到 DSH CLI: {DSH_CLI}")

DSH_HOME.mkdir(parents=True, exist_ok=True)

env = os.environ.copy()
env["DSH_HOME"] = str(DSH_HOME)

proxy = get_config("proxy.http")
for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
    env[key] = proxy

for key in ("http_proxy", "https_proxy", "all_proxy"):
    env[key] = proxy

# ============================================================
# 启动 DSH SDK Runtime
# ============================================================

print("[1/4] 正在启动 DSH SDK Runtime...")

command = f'call "{DSH_CLI}" --profile sdk'

proc = subprocess.Popen(
    command,
    shell=True,
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    text=True,
    encoding="utf-8",
    errors="replace",
    bufsize=1,
    cwd=str(WORKSPACE),
    env=env,
)

stdout_queue = queue.Queue()
stderr_queue = queue.Queue()


def read_stream(stream, output_queue):
    try:
        for line in iter(stream.readline, ""):
            output_queue.put(line)
    finally:
        output_queue.put(None)


threading.Thread(
    target=read_stream,
    args=(proc.stdout, stdout_queue),
    daemon=True,
).start()

threading.Thread(
    target=read_stream,
    args=(proc.stderr, stderr_queue),
    daemon=True,
).start()


def send_rpc(method, params=None, request_id=1):
    message = {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": method,
    }

    if params is not None:
        message["params"] = params

    proc.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
    proc.stdin.flush()


def receive_rpc(request_id, timeout=START_TIMEOUT):
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        try:
            line = stdout_queue.get(timeout=0.5)
        except queue.Empty:
            if proc.poll() is not None:
                raise RuntimeError(
                    f"DSH Runtime 已退出，exit code={proc.returncode}"
                )
            continue

        if line is None:
            raise RuntimeError("DSH Runtime stdout 已关闭")

        line = line.strip()

        if not line:
            continue

        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            print("[stdout 非 JSON]", line[:300])
            continue

        # 只处理当前请求的响应，通知消息暂时打印
        if message.get("id") == request_id:
            return message

        if "method" in message:
            print("[通知]", message["method"])

    raise TimeoutError(f"等待 JSON-RPC 响应超时: {request_id}")


# ============================================================
# 初始化协议
# ============================================================

try:
    print("[2/4] 正在发送 initialize 请求...")

    send_rpc(
        "initialize",
        {
            "cwd": str(WORKSPACE.resolve()),
            "provider": PROVIDER,
            "model": MODEL,
        },
        request_id=1,
    )

    response = receive_rpc(1)

    print("\n========== INITIALIZE RESPONSE ==========")
    print(json.dumps(response, ensure_ascii=False, indent=2))

    if "error" in response:
        print("\n[失败] Runtime 返回 JSON-RPC 错误")
    else:
        print("\n[成功] DSH SDK Runtime 初始化成功！")

        # ====================================================
        # 正常关闭
        # ====================================================

        print("[3/4] 正在发送 shutdown 请求...")

        send_rpc("shutdown", request_id=2)

        try:
            shutdown_response = receive_rpc(2, timeout=10)
            print("[shutdown]", shutdown_response)
        except Exception as e:
            print("[shutdown 响应]", e)

except Exception as e:
    print(f"\n[测试异常] {type(e).__name__}: {e}")

finally:
    print("[4/4] 清理子进程...")

    if proc.stdin and not proc.stdin.closed:
        proc.stdin.close()

    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.terminate()

        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

    print("DSH Runtime exit code:", proc.returncode)

    # 输出最近的 stderr 诊断信息
    errors = []

    while True:
        try:
            line = stderr_queue.get_nowait()
        except queue.Empty:
            break

        if line is None:
            break

        errors.append(line.rstrip())

    if errors:
        print("\n========== STDERR（末尾 30 行）==========")
        print("\n".join(errors[-30:]))

    print("\n测试结束。")
