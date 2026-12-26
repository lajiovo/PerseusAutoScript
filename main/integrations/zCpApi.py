import asyncio
import json
import threading
from flask import Blueprint
import integrations.xCpolar as zCpolar
from notify.xBarkCustom import PerseusNotifyMsg, PerseusErrorMsg, PerseusWarningMsg

cp_bp = Blueprint("cp_bp", __name__, url_prefix="/cp")

# 定时器、端口转发与公网地址状态
auto_stop_timer = None
timer_lock = threading.Lock()
forwarding_servers = []
cpurls = []


def _format_response(result_data, status_code=200):
    if isinstance(result_data, (dict, list)):
        body = json.dumps(result_data, ensure_ascii=False)
    else:
        body = str(result_data)
    return body, status_code, {"Content-Type": "application/json"}


def auto_stop_task():
    """后台延时执行的关闭函数"""
    global auto_stop_timer
    try:
        print("⏰ 30分钟倒计时已到，正在自动停止 Cpolar 隧道及端口转发...")
        stop_port_forwarding()
        zCpolar.stop_cpolar_tunnel()
        msg = "Cpolar 隧道及端口转发已在运行 30 分钟后自动停止"
        PerseusNotifyMsg(msg, "")
    except Exception as e:
        print(f"❌ Cpolar 自动停止异常: {e}")
        PerseusErrorMsg("Cpolar 自动停止异常", str(e))
    finally:
        with timer_lock:
            auto_stop_timer = None


def cancel_existing_timer():
    """取消已存在的定时器"""
    global auto_stop_timer
    with timer_lock:
        if auto_stop_timer is not None:
            auto_stop_timer.cancel()
            auto_stop_timer = None


# ==================== 端口转发的核心逻辑 ====================

async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
    """处理传入的 HTTP 连接，根据路径前缀路由分发至对应本地端口"""
    try:
        header_data = await reader.read(8192)
        if not header_data:
            writer.close()
            await writer.wait_closed()
            return

        request_str = header_data.decode("utf-8", errors="ignore")
        first_line = request_str.split("\r\n")[0] if "\r\n" in request_str else ""
        parts = first_line.split(" ")

        if len(parts) < 2:
            writer.close()
            await writer.wait_closed()
            return

        path = parts[1]

        if path == "/main" or path.startswith("/main/"):
            target_port = 25566
        elif path == "/bot" or path.startswith("/bot/"):
            target_port = 25566
        else:
            target_port = 22267

        target_reader, target_writer = await asyncio.open_connection("127.0.0.1", target_port)
        target_writer.write(header_data)
        await target_writer.drain()

        async def pipe(src_reader, dst_writer):
            try:
                while True:
                    data = await src_reader.read(4096)
                    if not data:
                        break
                    dst_writer.write(data)
                    await dst_writer.drain()
            except Exception:
                pass
            finally:
                try:
                    dst_writer.close()
                    await dst_writer.wait_closed()
                except Exception:
                    pass

        await asyncio.gather(
            pipe(reader, target_writer),
            pipe(target_reader, writer),
            return_exceptions=True,
        )
    except Exception:
        pass
    finally:
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass


def start_port_forwarding(port=25568):
    """在后台独立线程中启动端口转发监听任务"""
    stop_port_forwarding()

    def run_loop():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        async def main():
            server = await asyncio.start_server(handle_client, "0.0.0.0", port)
            forwarding_servers.append((server, loop))
            async with server:
                await server.serve_forever()

        try:
            loop.run_until_complete(main())
        except asyncio.CancelledError:
            pass
        finally:
            loop.close()

    t = threading.Thread(target=run_loop, daemon=True)
    t.start()
    print(f"🚀 端口转发服务已在 0.0.0.0:{port} 启动")


def stop_port_forwarding():
    """停止并关闭端口转发服务器"""
    global forwarding_servers
    for server, loop in forwarding_servers:
        try:
            server.close()
            loop.call_soon_threadsafe(loop.stop)
        except Exception as e:
            print(f"关闭端口转发服务出错: {e}")
    forwarding_servers.clear()
    print("🛑 端口转发服务已关闭")


# ==================== Cpolar 控制路由 ====================

@cp_bp.route("/start", methods=["GET", "POST"])
def handle_cp_start():
    """接收 /cp/start 请求：启动隧道、开启端口转发并等待公网地址上线，设置 30 分钟自动关闭"""
    global auto_stop_timer, cpurls
    try:
        start_port_forwarding(port=25568)

        urls = zCpolar.start_cpolar_tunnel(port=25568)
        if urls:
            cpurls = urls
            cancel_existing_timer()

            with timer_lock:
                auto_stop_timer = threading.Timer(1800, auto_stop_task)
                auto_stop_timer.daemon = True
                auto_stop_timer.start()

            msg = f"Cpolar 隧道启动成功，当前公网地址: {urls} (将在 30 分钟后自动关闭)"
            PerseusNotifyMsg(msg, "")
            PerseusNotifyMsg(f"\n Alas:\n {urls[0]} \n Bot \n{urls[0] + '/assets/index.html'}", "")
            return _format_response({"status": "ok", "message": msg, "urls": urls}, 200)
        else:
            stop_port_forwarding()
            PerseusWarningMsg(str({"status": "error", "message": "Cpolar 隧道启动失败或未响应"}), "")
            return _format_response({"status": "error", "message": "Cpolar 隧道启动失败或未响应"}, 500)
    except Exception as e:
        stop_port_forwarding()
        print(f"❌ Cpolar 启动异常: {e}")
        PerseusErrorMsg("Cpolar 启动异常", str(e))
        return _format_response({"status": "error", "message": f"Cpolar 启动失败: {str(e)}"}, 500)


@cp_bp.route("/stop", methods=["GET", "POST"])
def handle_cp_stop():
    """接收 /cp/stop 请求：停止隧道并结束端口转发任务"""
    try:
        cancel_existing_timer()
        stop_port_forwarding()
        zCpolar.stop_cpolar_tunnel()
        msg = "Cpolar 隧道及端口转发已成功停止"
        PerseusNotifyMsg(msg, "")
        return _format_response({"status": "ok", "message": msg}, 200)
    except Exception as e:
        print(f"❌ Cpolar 停止异常: {e}")
        PerseusErrorMsg("Cpolar 停止异常", str(e))
        return _format_response({"status": "error", "message": f"Cpolar 停止失败: {str(e)}"}, 500)


@cp_bp.route("/get", methods=["GET", "POST"])
def handle_cp_get():
    """接收 /cp/get 请求：查询当前公网地址"""
    try:
        global cpurls
        urls = cpurls
        if not urls:
            return _format_response({"status": "error", "message": "当前暂无可用的 Cpolar 公网地址"}, 404)
        formatted = f"\n Alas:\n {urls[0]} \n Bot \n{urls[0] + '/assets/index.html'}"
        PerseusNotifyMsg(formatted, "")
        return _format_response({"status": "ok", "urls": formatted}, 200)
    except Exception as e:
        print(f"❌ Cpolar 地址获取异常: {e}")
        return _format_response({"status": "error", "message": f"获取公网地址失败: {str(e)}"}, 500)
