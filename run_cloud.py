"""PyCharm 直接运行：启动云端服务与监控网页。"""

import ipaddress
import os
import socket
from contextlib import ExitStack
import subprocess
import sys
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
ASSET_DIR = BASE_DIR / "icv-assets"

# ======================== 可修改配置 ========================
HOST = "0.0.0.0"
PORT = 8001
VIDEO_PORT = 8002
# ================= 智能座舱服务器资源 =================
COCKPIT_VIDEO_DIR = str(ASSET_DIR / "videos")
COCKPIT_EXPECTED_IMAGE_DIR = str(ASSET_DIR / "expected")

CAN_LOG_DIR = str(ASSET_DIR / "blf")
CAN_DBC_PATH = str(ASSET_DIR / "dbc")
CAN_MATRIX_PATH = str(ASSET_DIR / "dbc" / "通信矩阵" / "2028Pch05_整合通信矩阵.xlsx")

CAN_FLOW_MAX_REPLAY_FRAMES = 6000
# ====================================================
# 网络模式：public 使用 cpolar；lan 和 ecs 需在后端与 Jetson 上填写相同的目标 IP。
CLOUD_NETWORK_MODE = "public"  # "public"（cpolar）、"lan" 或 "ecs"
CLOUD_LAN_IP = ""  # lan 模式填写笔记本的局域网 IPv4
CLOUD_ECS_PUBLIC_IP = "8.137.118.230"  # ecs 模式填写实例运行后的公网 IPv4
CLOUD_ECS_CERT_FILE = BASE_DIR / ".tls" / "fullchain.pem"
CLOUD_ECS_KEY_FILE = BASE_DIR / ".tls" / "privkey.pem"
PUBLIC_DATA_URL = "https://icvseclxy.vip.cpolar.cn"
PUBLIC_VIDEO_WS_URL = "wss://icvsecvideo.vip.cpolar.cn"


def cloud_urls(mode, lan_ip, ecs_ip=""):
    mode = mode.strip().lower()
    if mode == "public":
        return PUBLIC_DATA_URL, PUBLIC_VIDEO_WS_URL
    if mode not in {"lan", "ecs"}:
        raise SystemExit("CLOUD_NETWORK_MODE 只能是 public、lan 或 ecs")
    address = lan_ip if mode == "lan" else ecs_ip
    setting = "CLOUD_LAN_IP" if mode == "lan" else "CLOUD_ECS_PUBLIC_IP"
    if not address:
        raise SystemExit("{} 模式请在 run_cloud.py 中填写 {}".format(mode, setting))
    try:
        ipaddress.IPv4Address(address)
    except ipaddress.AddressValueError as exc:
        raise SystemExit("{} 必须是有效的 IPv4 地址".format(setting)) from exc
    if mode == "ecs":
        # Browsers and remote agents share the HTTPS reverse proxy on 443.
        return "https://{}".format(address), "wss://{}".format(address)
    return "http://{}:{}".format(address, PORT), "ws://{}:{}".format(address, VIDEO_PORT)


PUBLIC_DASHBOARD_URL, VIDEO_PUBLIC_WS_URL = cloud_urls(
    CLOUD_NETWORK_MODE, CLOUD_LAN_IP, CLOUD_ECS_PUBLIC_IP
)

# WebScan 平台公网地址。测试工具页面通过后端 /webscan 入口内嵌该服务。
WEBSCAN_PUBLIC_URL = os.getenv(
    "WEBSCAN_PUBLIC_URL", "https://7bc8928e.r7.nas.cpolar.cn"
)

# 三端默认令牌保持一致；公网部署可通过环境变量覆盖。
DEFAULT_INGEST_TOKEN = "vcl_687Nfse29GsoYlX0j8hPaK4ctMv_5g4nXBeYpy1Obu0"
INGEST_TOKEN = os.getenv("VEHICLE_INGEST_TOKEN", "").strip() or DEFAULT_INGEST_TOKEN

# 公网页面的独立访问口令，不要与车端上传令牌混用。
DASHBOARD_ACCESS_TOKEN = "autocan4023"

# 网页点击攻击按钮时按需启动本机 CANoe 代理；手动关闭 CANoe 后代理退出。
# 云端与 CANoe 分处两台电脑时，可设为 0 并在 CANoe 电脑上手动运行代理。
CANOE_ENABLED = os.getenv("CANOE_ENABLED", "0").strip().lower() not in {"0", "false", "no", "off"}
CANOE_AGENT_AUTOSTART_ON_ATTACK = os.getenv(
    "CANOE_AGENT_AUTOSTART_ON_ATTACK", "0"
).strip().lower() in {"1", "true", "yes", "on"}
CANOE_CONFIG_PATH = os.getenv(
    "CANOE_CONFIG_PATH",
    str(BASE_DIR / "canoe_gateway" / "canoe_attack.cfg"),
)

# 超过多少秒没有收到车端数据，判定车辆离线。
OFFLINE_AFTER_SECONDS = 20

# 蓝牙网页启停必须经 Jetson/K344/BLE 硬件链路取得发送端 ACK。
BLUETOOTH_CONTROL_MODE = "hardware"

# 低延迟试验：保留 8 个 500 毫秒片段，约 4 秒回放窗口。
FMP4_BUFFER_SEGMENTS = 8

# 高德开放平台申请的“Web 端（JS API）”Key 与安全密钥。
# 本机/PyCharm 调试可直接填在引号内；环境变量存在时会覆盖这里的值。
# 生产环境建议把安全密钥放在反向代理中，并只设置 AMAP_SERVICE_HOST。
AMAP_JS_KEY = os.getenv("AMAP_JS_KEY", "e42382dff12a247360729d11fdfc39c0")  # 例如："你的 Web 端 Key"
AMAP_SECURITY_JS_CODE = os.getenv("AMAP_SECURITY_JS_CODE", "8cdd0c19bda74e5c369bfce4283fa11a")  # 例如："你的安全密钥"
AMAP_SERVICE_HOST = os.getenv("AMAP_SERVICE_HOST", "")
# ===========================================================File: Save



# server.py 在导入时读取这些配置，因此必须先设置环境变量。
os.environ["VEHICLE_INGEST_TOKEN"] = INGEST_TOKEN
os.environ["DASHBOARD_ACCESS_TOKEN"] = DASHBOARD_ACCESS_TOKEN
selected_ip = CLOUD_LAN_IP if CLOUD_NETWORK_MODE == "lan" else CLOUD_ECS_PUBLIC_IP
os.environ["DATA_PUBLIC_HOST"] = selected_ip if CLOUD_NETWORK_MODE != "public" else "icvseclxy.vip.cpolar.cn"
os.environ["VIDEO_PUBLIC_HOST"] = selected_ip if CLOUD_NETWORK_MODE != "public" else "icvsecvideo.vip.cpolar.cn"
os.environ["VIDEO_PUBLIC_WS_URL"] = VIDEO_PUBLIC_WS_URL
os.environ["DATA_LOCAL_PORT"] = str(PORT)
os.environ["VIDEO_LOCAL_PORT"] = str(VIDEO_PORT)
os.environ["COCKPIT_VIDEO_DIR"] = COCKPIT_VIDEO_DIR
os.environ["COCKPIT_EXPECTED_IMAGE_DIR"] = COCKPIT_EXPECTED_IMAGE_DIR

os.environ["CAN_LOG_DIR"] = CAN_LOG_DIR
os.environ["CAN_DBC_PATH"] = CAN_DBC_PATH
os.environ["CAN_MATRIX_PATH"] = CAN_MATRIX_PATH
os.environ["CAN_FLOW_MAX_REPLAY_FRAMES"] = str(
    CAN_FLOW_MAX_REPLAY_FRAMES
)
os.environ["CANOE_ENABLED"] = "1" if CANOE_ENABLED else "0"
os.environ["CANOE_AGENT_AUTOSTART_ON_ATTACK"] = (
    "1" if CANOE_AGENT_AUTOSTART_ON_ATTACK else "0"
)
os.environ["CANOE_CONFIG_PATH"] = CANOE_CONFIG_PATH
os.environ["CANOE_AGENT_CLOUD_URL"] = "http://127.0.0.1:{}".format(PORT)
os.environ["CANOE_AGENT_VEHICLE_ID"] = "VHC-001"
os.environ["OFFLINE_AFTER_SECONDS"] = str(OFFLINE_AFTER_SECONDS)
os.environ["BLUETOOTH_CONTROL_MODE"] = BLUETOOTH_CONTROL_MODE
os.environ["FMP4_BUFFER_SEGMENTS"] = str(FMP4_BUFFER_SEGMENTS)
os.environ["AMAP_JS_KEY"] = AMAP_JS_KEY
os.environ["AMAP_SECURITY_JS_CODE"] = AMAP_SECURITY_JS_CODE
os.environ["AMAP_SERVICE_HOST"] = AMAP_SERVICE_HOST
os.environ["WEBSCAN_PUBLIC_URL"] = WEBSCAN_PUBLIC_URL

import uvicorn


if __name__ == "__main__":
    ecs_tls = CLOUD_NETWORK_MODE.strip().lower() == "ecs"
    bind_host = "127.0.0.1" if ecs_tls else HOST
    if ecs_tls:
        for cert_path in (CLOUD_ECS_CERT_FILE, CLOUD_ECS_KEY_FILE):
            if not cert_path.is_file():
                raise SystemExit("ECS HTTPS 缺少证书文件：{}".format(cert_path))
    tx_viewer = None
    if os.name == "nt" and os.getenv("BLUETOOTH_TX_VIEWER", "1") != "0":
        viewer_env = os.environ.copy()
        viewer_env["BLUETOOTH_TX_VIEWER_PORT"] = str(PORT)
        viewer_env["BLUETOOTH_TX_VIEWER_TOKEN"] = DASHBOARD_ACCESS_TOKEN
        try:
            tx_viewer = subprocess.Popen(
                [sys.executable, str(BASE_DIR / "backend" / "bluetooth" / "bluetooth_tx_viewer.py")],
                env=viewer_env,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except OSError as exc:
            print("蓝牙 TX 展示窗口未能打开：{}".format(exc), flush=True)
    print("=" * 64)
    print("V-SHIELD 智能网联汽车攻防平台正在启动")
    print("本机访问：{}://127.0.0.1:{}".format("https" if ecs_tls else "http", PORT))
    print("网络模式：{}".format(CLOUD_NETWORK_MODE))
    print("数据与网页：{}".format(PUBLIC_DASHBOARD_URL))
    if ecs_tls:
        print("视频播放与 Jetson 上传：{}（HTTPS 443 反向代理）".format(VIDEO_PUBLIC_WS_URL))
        print("CANoe 代理与 Jetson 数据上传：{}".format(PUBLIC_DASHBOARD_URL))
        print("后端监听：{}:{}、{}:{}（仅本机）".format(bind_host, PORT, bind_host, VIDEO_PORT))
    else:
        print("视频上传与播放：{} -> 本机 {}".format(VIDEO_PUBLIC_WS_URL, VIDEO_PORT))
    print("公网访问口令：{}".format(DASHBOARD_ACCESS_TOKEN))
    print("CANoe按需启动：网页攻击按钮（配置：{}）".format(CANOE_CONFIG_PATH))
    print("请保持此窗口运行；视频与定位由 Jetson 边缘端上传")
    print("=" * 64)
    try:
        # One Uvicorn process serves both ports, so video and telemetry share
        # the same in-memory vehicle registry and short-lived video tickets.
        with ExitStack() as listeners:
            sockets = [
                listeners.enter_context(socket.create_server((bind_host, port), backlog=2048))
                for port in (PORT, VIDEO_PORT)
            ]
            config = uvicorn.Config(
                "server:app",
                host=bind_host,
                port=PORT,
                reload=False,
                log_level="info",
                ws_ping_interval=30.0,
                ws_ping_timeout=90.0,
                ssl_certfile=str(CLOUD_ECS_CERT_FILE) if ecs_tls else None,
                ssl_keyfile=str(CLOUD_ECS_KEY_FILE) if ecs_tls else None,
            )
            uvicorn.Server(config).run(sockets=sockets)
    finally:
        if tx_viewer is not None and tx_viewer.poll() is None:
            tx_viewer.terminate()
