#!/usr/bin/env python3
"""Start and supervise Jetson body, Bluetooth, GPS, WiFi, and camera uplinks.

Run on the Jetson from this directory:
    python3 start_edge.py

All settings can be overridden with environment variables; see README.md.
"""

import ipaddress
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

try:
    from .network_interface import interface_for_address
except ImportError:  # Direct execution from jetson_edge/.
    from network_interface import interface_for_address


BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / "logs"
NAVIGATION_FILE = BASE_DIR / "navigation_live.json"
NAVIGATION_UPLOADER_PATH = BASE_DIR / "navigation_uploader.py"
BODY_AGENT_PATH = BASE_DIR / "body_edge_agent.py"
BLUETOOTH_AGENT_PATH = BASE_DIR / "bluetooth_edge_agent.py"
RESTART_DELAY_SECONDS = 3
MAX_LOG_BYTES = 20 * 1024 * 1024
CLOUD_NETWORK_MODE = "ecs"  # "public"（cpolar）、"lan" 或 "ecs"
CLOUD_LAN_IP = ""  # lan 模式填写笔记本的局域网 IPv4
CLOUD_ECS_PUBLIC_IP = "8.137.118.230"  # ecs 模式填写实例运行后的公网 IPv4
DEFAULT_CLOUD_HTTP_URL = "https://icvseclxy.vip.cpolar.cn"
DEFAULT_CLOUD_WS_URL = "wss://icvsecvideo.vip.cpolar.cn"
DATA_PORT = 8001
VIDEO_PORT = 8002
DEFAULT_VEHICLE_INGEST_TOKEN = "vcl_687Nfse29GsoYlX0j8hPaK4ctMv_5g4nXBeYpy1Obu0"

@dataclass
class Component:
    name: str
    command: list
    environment: dict
    process: object = None
    log_handle: object = None
    restart_at: float = 0.0

    @property

    
    def log_path(self):
        return LOG_DIR / "{}.log".format(self.name)

    def rotate_log(self):
        path = self.log_path
        if not path.exists() or path.stat().st_size < MAX_LOG_BYTES:
            return
        backup = path.with_suffix(".log.1")
        try:
            backup.unlink()
        except FileNotFoundError:
            pass
        path.replace(backup)

    def start(self):
        self.rotate_log()
        self.log_handle = open(self.log_path, "a", encoding="utf-8", buffering=1)
        environment = os.environ.copy()
        environment.update(self.environment)
        environment["PYTHONUNBUFFERED"] = "1"
        self.process = subprocess.Popen(
            self.command,
            cwd=str(BASE_DIR),
            env=environment,
            stdout=self.log_handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        print("[START] {} pid={} log={}".format(self.name, self.process.pid, self.log_path))

    def stop(self):
        process = self.process
        if process is None:
            self.close_log()
            return
        if process.poll() is not None and os.name != "posix":
            self.close_log()
            return
        try:
            if os.name == "posix":
                process_group = process.pid
                os.killpg(process_group, signal.SIGTERM)
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline:
                    process.poll()
                    try:
                        os.killpg(process_group, 0)
                    except ProcessLookupError:
                        break
                    time.sleep(0.1)
                else:
                    # The Python agent may exit before its FFmpeg/GStreamer
                    # child. Ensure the complete session is not orphaned.
                    os.killpg(process_group, signal.SIGKILL)
                if process.poll() is None:
                    process.wait(timeout=2)
            else:
                process.terminate()
                process.wait(timeout=8)
        except (OSError, subprocess.TimeoutExpired):
            try:
                if os.name == "posix":
                    os.killpg(process.pid, signal.SIGKILL)
                else:
                    process.kill()
            except OSError:
                pass
        finally:
            self.close_log()

    def close_log(self):
        if self.log_handle is not None:
            self.log_handle.close()
            self.log_handle = None


def enabled(name, default="1"):
    return os.getenv(name, default).strip().lower() not in {"0", "false", "no", "off"}


def default_cloud_urls():
    mode = CLOUD_NETWORK_MODE.strip().lower()
    if mode == "public":
        return DEFAULT_CLOUD_HTTP_URL, DEFAULT_CLOUD_WS_URL
    if mode not in {"lan", "ecs"}:
        raise SystemExit("CLOUD_NETWORK_MODE 只能是 public、lan 或 ecs")
    address = CLOUD_LAN_IP.strip() if mode == "lan" else CLOUD_ECS_PUBLIC_IP.strip()
    setting = "CLOUD_LAN_IP" if mode == "lan" else "CLOUD_ECS_PUBLIC_IP"
    if not address:
        raise SystemExit("{} 模式请在 start_edge.py 中填写 {}".format(mode, setting))
    try:
        ipaddress.IPv4Address(address)
    except ipaddress.AddressValueError as exc:
        raise SystemExit("{} 必须是有效的 IPv4 地址".format(setting)) from exc
    if mode == "ecs":
        return "https://{}:{}".format(address, DATA_PORT), "wss://{}:{}".format(address, VIDEO_PORT)
    return "http://{}:{}".format(address, DATA_PORT), "ws://{}:{}".format(address, VIDEO_PORT)


def required_environment():
    cloud_http_url, cloud_ws_url = default_cloud_urls()
    ingest_token = (
        os.getenv("VEHICLE_INGEST_TOKEN", "").strip()
        or DEFAULT_VEHICLE_INGEST_TOKEN
    )
    return cloud_http_url, cloud_ws_url, ingest_token


def check_expected_body_address():
    if not enabled("BODY_ENABLED"):
        return
    expected = os.getenv("BODY_EXPECTED_ETH0_ADDRESS", "192.168.4.100/24").strip()
    configured_interface = os.getenv("BODY_NETWORK_INTERFACE", "").strip()
    if not expected or os.name != "posix":
        return
    ip_command = shutil.which("ip")
    if not ip_command:
        print("[WARN] 无法检查车身域网口：系统中没有 ip 命令；继续启动其他组件")
        return False
    command = [ip_command, "-4", "-o", "addr", "show"]
    if configured_interface:
        command.extend(["dev", configured_interface])
    result = subprocess.run(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
        check=False,
    )
    if result.returncode != 0 or expected not in result.stdout:
        target = configured_interface or "任一网口"
        print("[WARN] {} 未配置期望地址 {}；车身域可能不可用，继续启动其他组件".format(
            target, expected
        ))
        return False
    matching_line = next(
        (line for line in result.stdout.splitlines() if expected in line),
        "",
    )
    fields = matching_line.split()
    detected_interface = fields[1].rstrip(":") if len(fields) > 1 else configured_interface
    print("[CHECK] 车身域网口 {} 地址正确：{}".format(
        detected_interface or "未知", expected
    ))
    return True


def device_ping_targets():
    """Return the vehicle-side devices checked before component startup."""
    camera_urls = (
        os.getenv("CAMERA_1_RTSP_URL", "rtsp://192.168.4.88:8554/main"),
        os.getenv("CAMERA_2_RTSP_URL", "rtsp://192.168.4.86:8554/main"),
    )
    targets = []
    for index, camera_url in enumerate(camera_urls, start=1):
        host = urlsplit(camera_url).hostname
        if host:
            targets.append(("摄像头{}".format(index), host))
    targets.extend((
        ("车身", os.getenv("BODY_BOARD_HOST", "192.168.4.31").strip()),
        ("WiFi", os.getenv("WIFI_DEVICE_HOST", "192.168.4.201").strip()),
        ("蓝牙", os.getenv("BLUETOOTH_DEVICE_HOST", "192.168.4.20").strip()),
    ))
    return [(name, host) for name, host in targets if host]


def check_device_connectivity():
    """Ping vehicle devices, print every result, and continue on failures."""
    targets = device_ping_targets()
    ping_command = shutil.which("ping")
    print("=" * 64)
    print("Jetson 设备网络连通性检查")
    if not ping_command:
        print("[PING WARN] 系统中没有 ping 命令，跳过 {} 个设备检查".format(len(targets)))
        print("=" * 64)
        return {host: False for _name, host in targets}

    timeout_seconds = max(1, int(float(os.getenv("DEVICE_PING_TIMEOUT_SECONDS", "1"))))
    results = {}
    for name, host in targets:
        command = (
            [ping_command, "-c", "1", "-W", str(timeout_seconds), host]
            if os.name == "posix"
            else [ping_command, "-n", "1", "-w", str(timeout_seconds * 1000), host]
        )
        try:
            result = subprocess.run(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=timeout_seconds + 1,
            )
            reachable = result.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            reachable = False
        results[host] = reachable
        print("[PING {}] {:<8} {}".format("OK" if reachable else "FAIL", name, host))

    reachable_count = sum(1 for reachable in results.values() if reachable)
    print("[PING SUMMARY] 可达 {}/{}；不可达设备不会阻止其他组件启动".format(
        reachable_count, len(targets)
    ))
    print("=" * 64)
    return results


def configured_cameras():
    """Return the camera components configured for this edge deployment."""
    return [
        (
            "camera-001",
            "camera-001",
            os.getenv("CAMERA_1_RTSP_URL", "rtsp://192.168.4.88:8554/main"),
        ),
        (
            "camera-002",
            "camera-002",
            os.getenv("CAMERA_2_RTSP_URL", "rtsp://192.168.4.86:8554/main"),
        ),
    ]


def rtsp_endpoint_reachable(rtsp_url, timeout=1.0):
    """Check the RTSP TCP endpoint without starting a cloud uploader."""
    try:
        parsed = urlsplit(rtsp_url)
        host = parsed.hostname
        port = parsed.port or 554
    except ValueError:
        return False
    if not host:
        return False

    try:
        connection = socket.create_connection((host, port), timeout=timeout)
    except OSError:
        return False
    try:
        return True
    finally:
        connection.close()


def discover_reachable_camera_indexes(cameras=None):
    """Probe enabled cameras and return the one-based indexes that are online."""
    cameras = cameras or configured_cameras()
    enabled_cameras = [
        (index, name, camera_id, rtsp_url)
        for index, (name, camera_id, rtsp_url) in enumerate(cameras, start=1)
        if enabled("CAMERA_{}_ENABLED".format(index))
    ]
    if not enabled_cameras:
        print("[CAMERA DISCOVERY] no camera component is enabled")
        return set()

    try:
        attempts = max(1, int(os.getenv("CAMERA_DISCOVERY_ATTEMPTS", "5")))
        timeout = max(
            0.1, float(os.getenv("CAMERA_RTSP_PROBE_TIMEOUT_SECONDS", "1"))
        )
        retry_interval = max(
            0.0, float(os.getenv("CAMERA_DISCOVERY_INTERVAL_SECONDS", "1"))
        )
    except ValueError:
        raise SystemExit(
            "CAMERA_DISCOVERY_ATTEMPTS/CAMERA_RTSP_PROBE_TIMEOUT_SECONDS/"
            "CAMERA_DISCOVERY_INTERVAL_SECONDS must be numeric"
        )

    reachable = set()
    for attempt in range(1, attempts + 1):
        for index, _name, camera_id, rtsp_url in enabled_cameras:
            if index in reachable:
                continue
            if rtsp_endpoint_reachable(rtsp_url, timeout):
                reachable.add(index)
                print(
                    "[CAMERA PROBE OK] attempt={}/{} camera={} url={}".format(
                        attempt, attempts, camera_id, rtsp_url
                    )
                )
            else:
                print(
                    "[CAMERA PROBE FAIL] attempt={}/{} camera={} url={}".format(
                        attempt, attempts, camera_id, rtsp_url
                    )
                )
        if len(reachable) == len(enabled_cameras):
            break
        if attempt < attempts and retry_interval:
            time.sleep(retry_interval)

    if not reachable:
        print(
            "[CAMERA DISCOVERY] no RTSP endpoint is reachable; "
            "camera uploaders will not start"
        )
    elif len(reachable) > 1:
        print(
            "[CAMERA DISCOVERY WARN] multiple RTSP endpoints are reachable; "
            "all reachable camera uploaders will start"
        )
    return reachable


def resolve_edge_vehicle_id(reachable_camera_indexes, cameras=None):
    """Use the same vehicle identity for both cameras and all domains."""
    vehicle_id = os.getenv("EDGE_VEHICLE_ID", "VHC-001").strip() or "VHC-001"
    print("[EDGE IDENTITY] vehicle_id={} reachable_cameras={}".format(
        vehicle_id, len(reachable_camera_indexes)
    ))
    return vehicle_id


def print_domain_link_diagnostics():
    """Print expected body/Bluetooth packet paths in the supervisor terminal."""
    jetson_address = os.getenv("BODY_JETSON_ADDRESS", "192.168.4.100").strip()
    interface = interface_for_address(jetson_address, os.getenv("BODY_NETWORK_INTERFACE", ""))
    print("=" * 64)
    print("Jetson 车身域/蓝牙域链路诊断")
    if enabled("BODY_ENABLED"):
        body_host = os.getenv("BODY_BOARD_HOST", "192.168.4.31").strip()
        body_rx_port = os.getenv("BODY_UDP_PORT", "7100").strip()
        body_tx_port = os.getenv("BODY_CONTROL_PORT", "7101").strip()
        print("[BODY LINK] {} -> UDP -> {} {}:{}".format(
            body_host, interface, jetson_address, body_rx_port
        ))
        print("[BODY CTRL] {} {} -> UDP -> {}:{}".format(
            interface, jetson_address, body_host, body_tx_port
        ))
        print("[BODY LOG] tail -f {}".format(LOG_DIR / "body.log"))
    if enabled("BLUETOOTH_ENABLED"):
        bluetooth_address = os.getenv(
            "BLUETOOTH_JETSON_ADDRESS", jetson_address
        ).strip()
        bluetooth_interface = interface_for_address(
            bluetooth_address, os.getenv("BLUETOOTH_NETWORK_INTERFACE", "")
        )
        bluetooth_host = os.getenv("BLUETOOTH_DEVICE_HOST", "192.168.4.20").strip()
        bluetooth_rx_port = os.getenv("BLUETOOTH_UDP_PORT", "5000").strip()
        bluetooth_tx_port = os.getenv("BLUETOOTH_CONTROL_PORT", "5001").strip()
        print("[BT LINK] {} -> UDP -> {} {}:{}".format(
            bluetooth_host, bluetooth_interface, bluetooth_address,
            bluetooth_rx_port,
        ))
        print("[BT CTRL] {} {} -> UDP -> {}:{}".format(
            bluetooth_interface, bluetooth_address, bluetooth_host,
            bluetooth_tx_port,
        ))
        print("[BT LOG] tail -f {}".format(LOG_DIR / "bluetooth.log"))
    print("=" * 64)


def acquire_instance_lock():
    if os.name != "posix":
        return None
    import fcntl

    handle = open(BASE_DIR / "edge_supervisor.lock", "a+")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise SystemExit("start_edge.py 已经在运行，不能重复启动")
    return handle


def build_components(
    edge_session_id=None,
    edge_session_started_at_ms=None,
    reachable_camera_indexes=None,
    edge_vehicle_id=None,
):
    cloud_http_url, cloud_ws_url, ingest_token = required_environment()
    edge_session_id = edge_session_id or uuid.uuid4().hex
    edge_session_started_at_ms = edge_session_started_at_ms or int(time.time() * 1000)
    edge_vehicle_id = (
        edge_vehicle_id
        or os.getenv("EDGE_VEHICLE_ID", "").strip()
        or "VHC-001"
    )
    common_cloud_environment = {
        "CLOUD_HTTP_URL": cloud_http_url,
        "CLOUD_WS_URL": cloud_ws_url,
        "VEHICLE_INGEST_TOKEN": ingest_token,
        "EDGE_SESSION_ID": edge_session_id,
        "EDGE_SESSION_STARTED_AT_MS": str(edge_session_started_at_ms),
    }
    common_vehicle_environment = dict(common_cloud_environment)
    common_vehicle_environment.update({
        "VIDEO_MODE": os.getenv("VIDEO_MODE", "copy"),
        "RTSP_CODEC": os.getenv("RTSP_CODEC", "h265"),
        "VEHICLE_NAVIGATION_FILE": str(NAVIGATION_FILE),
    })
    for name in (
        "VIDEO_BUFFER_SECONDS",
        "VIDEO_SEND_TIMEOUT",
        "VIDEO_WS_OPEN_TIMEOUT_SECONDS",
        "VIDEO_WS_PING_INTERVAL_SECONDS",
        "VIDEO_WS_PING_TIMEOUT_SECONDS",
        "VIDEO_FRAGMENT_STALL_TIMEOUT_SECONDS",
        "VIDEO_FRAGMENT_STARTUP_TIMEOUT_SECONDS",
    ):
        if os.getenv(name):
            common_vehicle_environment[name] = os.environ[name]

    components = []
    if enabled("BODY_ENABLED"):
        if not BODY_AGENT_PATH.is_file():
            raise SystemExit("缺少车身域程序：{}".format(BODY_AGENT_PATH))
        body_environment = dict(common_cloud_environment)
        body_environment["VEHICLE_ID"] = os.getenv(
            "BODY_VEHICLE_ID", edge_vehicle_id
        )
        components.append(Component(
            name="body",
            command=[
                sys.executable, "-u", str(BODY_AGENT_PATH),
                "--mode", os.getenv("BODY_INPUT_MODE", "udp"),
                "--host", os.getenv("BODY_UDP_HOST", "0.0.0.0"),
                "--port", os.getenv("BODY_UDP_PORT", "7100"),
                "--board-host", os.getenv("BODY_BOARD_HOST", "192.168.4.31"),
                "--control-port", os.getenv("BODY_CONTROL_PORT", "7101"),
                "--control-timeout", os.getenv("BODY_CONTROL_TIMEOUT", "10"),
                "--control-retry-interval", os.getenv("BODY_CONTROL_RETRY_INTERVAL", "2"),
                "--control-max-attempts", os.getenv("BODY_CONTROL_MAX_ATTEMPTS", "3"),
                "--network-interface", interface_for_address(
                    os.getenv("BODY_JETSON_ADDRESS", "192.168.4.100"),
                    os.getenv("BODY_NETWORK_INTERFACE", ""),
                ),
                "--jetson-address", os.getenv("BODY_JETSON_ADDRESS", "192.168.4.100"),
                "--diagnostic-interval", os.getenv("BODY_DIAGNOSTIC_INTERVAL_SECONDS", "5"),
                "--serial-port", os.getenv("BODY_SERIAL_PORT", "/dev/ttyUSB0"),
                "--baudrate", os.getenv("BODY_SERIAL_BAUDRATE", "115200"),
                "--cloud", cloud_http_url,
                "--vehicle-id", body_environment["VEHICLE_ID"],
            ],
            environment=body_environment,
        ))

    gps_enabled = enabled("GPS_ENABLED")
    if gps_enabled:
        components.append(Component(
            name="gps",
            command=[
                sys.executable, "-u", str(BASE_DIR / "navigation_gps.py"),
                "--mode", "serial",
                "--nmea-device", os.getenv("GPS_DEVICE", "/dev/ttyTHS1"),
                "--nmea-baud", os.getenv("GPS_BAUD", "38400"),
                "--output", str(NAVIGATION_FILE),
            ],
            environment=dict(common_cloud_environment),
        ))

    ip_navigation_fallback_enabled = enabled("NAVIGATION_IP_FALLBACK_ENABLED")
    navigation_uploader_default = (
        "1" if gps_enabled or ip_navigation_fallback_enabled else "0"
    )
    if enabled("NAVIGATION_UPLOADER_ENABLED", navigation_uploader_default):
        if not NAVIGATION_UPLOADER_PATH.is_file():
            raise SystemExit("缺少导航上传程序：{}".format(NAVIGATION_UPLOADER_PATH))
        navigation_environment = dict(common_cloud_environment)
        navigation_environment.update({
            "VEHICLE_ID": edge_vehicle_id,
            "VEHICLE_NAVIGATION_FILE": str(NAVIGATION_FILE),
            "NAVIGATION_UPLOAD_INTERVAL_SECONDS": os.getenv(
                "NAVIGATION_UPLOAD_INTERVAL_SECONDS", "1"
            ),
            "NAVIGATION_HTTP_TIMEOUT_SECONDS": os.getenv(
                "NAVIGATION_HTTP_TIMEOUT_SECONDS", "5"
            ),
        })
        for name in (
            "NAVIGATION_IP_FALLBACK_ENABLED",
            "NAVIGATION_IP_GEO_URL",
            "NAVIGATION_IP_FALLBACK_AFTER_SECONDS",
            "NAVIGATION_IP_GEO_REFRESH_SECONDS",
            "NAVIGATION_IP_FALLBACK_UPLOAD_SECONDS",
            "NAVIGATION_IP_GEO_ACCURACY_M",
            "IPINFO_TOKEN",
        ):
            if os.getenv(name):
                navigation_environment[name] = os.environ[name]
        components.append(Component(
            name="navigation_uploader",
            command=[sys.executable, "-u", str(NAVIGATION_UPLOADER_PATH)],
            environment=navigation_environment,
        ))

    if enabled("WIFI_ENABLED"):
        wifi_environment = dict(common_cloud_environment)
        wifi_environment.update({
            "WIFI_UDP_HOST": os.getenv(
                "WIFI_UDP_HOST", os.getenv("WIFI_JETSON_ADDRESS", "192.168.4.100")
            ),
            "WIFI_UDP_PORT": os.getenv("WIFI_UDP_PORT", "6001"),
            "WIFI_DEVICE_HOST": os.getenv("WIFI_DEVICE_HOST", "192.168.4.201"),
            "WIFI_NETWORK_INTERFACE": interface_for_address(
                os.getenv("WIFI_JETSON_ADDRESS", "192.168.4.100"),
                os.getenv("WIFI_NETWORK_INTERFACE", ""),
            ),
            "WIFI_JETSON_ADDRESS": os.getenv("WIFI_JETSON_ADDRESS", "192.168.4.100"),
            "WIFI_DIAGNOSTIC_INTERVAL_SECONDS": os.getenv(
                "WIFI_DIAGNOSTIC_INTERVAL_SECONDS", "5"
            ),
            "VEHICLE_ID": os.getenv(
                "WIFI_VEHICLE_ID", edge_vehicle_id
            ),
        })
        components.append(Component(
            name="wifi",
            command=[sys.executable, "-u", str(BASE_DIR / "WiFi_Module.py")],
            environment=wifi_environment,
        ))

    if enabled("BLUETOOTH_ENABLED"):
        if not BLUETOOTH_AGENT_PATH.is_file():
            raise SystemExit("缺少蓝牙域程序：{}".format(BLUETOOTH_AGENT_PATH))
        bluetooth_environment = dict(common_cloud_environment)
        bluetooth_environment.update({
            "VEHICLE_ID": os.getenv(
                "BLUETOOTH_VEHICLE_ID", edge_vehicle_id
            ),
            "BLUETOOTH_UDP_HOST": os.getenv("BLUETOOTH_UDP_HOST", "0.0.0.0"),
            "BLUETOOTH_UDP_PORT": os.getenv("BLUETOOTH_UDP_PORT", "5000"),
            "BLUETOOTH_DEVICE_HOST": os.getenv("BLUETOOTH_DEVICE_HOST", "192.168.4.20"),
            "BLUETOOTH_NETWORK_INTERFACE": interface_for_address(
                os.getenv("BLUETOOTH_JETSON_ADDRESS", "192.168.4.100"),
                os.getenv("BLUETOOTH_NETWORK_INTERFACE", ""),
            ),
            "BLUETOOTH_JETSON_ADDRESS": os.getenv("BLUETOOTH_JETSON_ADDRESS", "192.168.4.100"),
            "BLUETOOTH_DIAGNOSTIC_INTERVAL_SECONDS": os.getenv(
                "BLUETOOTH_DIAGNOSTIC_INTERVAL_SECONDS", "5"
            ),
            "BLUETOOTH_CONTROL_PORT": os.getenv("BLUETOOTH_CONTROL_PORT", "5001"),
            "BLUETOOTH_CONTROL_POLL_SECONDS": os.getenv("BLUETOOTH_CONTROL_POLL_SECONDS", "0.5"),
            "BLUETOOTH_CONTROL_TIMEOUT_SECONDS": os.getenv("BLUETOOTH_CONTROL_TIMEOUT_SECONDS", "10"),
            "BLUETOOTH_TIME_SYNC_INTERVAL_SECONDS": os.getenv("BLUETOOTH_TIME_SYNC_INTERVAL_SECONDS", "5"),
            "BLUETOOTH_TIME_SYNC_MAX_AGE_SECONDS": os.getenv("BLUETOOTH_TIME_SYNC_MAX_AGE_SECONDS", "30"),
            "BLUETOOTH_TIME_SYNC_MAX_RTT_MS": os.getenv("BLUETOOTH_TIME_SYNC_MAX_RTT_MS", "500"),
            "BLUETOOTH_TIME_SYNC_REQUEST_TIMEOUT_SECONDS": os.getenv("BLUETOOTH_TIME_SYNC_REQUEST_TIMEOUT_SECONDS", "2"),
            "BLUETOOTH_TIME_SYNC_MAX_OFFSET_JUMP_MS": os.getenv("BLUETOOTH_TIME_SYNC_MAX_OFFSET_JUMP_MS", "100"),
        })
        for name in (
            "BLUETOOTH_QUEUE_SIZE",
            "BLUETOOTH_HTTP_TIMEOUT_SECONDS",
            "BLUETOOTH_SOURCE_PREFIX",
        ):
            if os.getenv(name):
                bluetooth_environment[name] = os.environ[name]
        components.append(Component(
            name="bluetooth",
            command=[sys.executable, "-u", str(BLUETOOTH_AGENT_PATH)],
            environment=bluetooth_environment,
        ))

    cameras = configured_cameras()
    for index, (name, camera_id, rtsp_url) in enumerate(cameras, start=1):
        if not enabled("CAMERA_{}_ENABLED".format(index)):
            continue
        if (
            reachable_camera_indexes is not None
            and index not in reachable_camera_indexes
        ):
            print(
                "[CAMERA SKIP] {} RTSP endpoint is unreachable: {}".format(
                    camera_id, rtsp_url
                )
            )
            continue
        print("[CAMERA SELECT] {} -> {}".format(camera_id, rtsp_url))
        environment = dict(common_vehicle_environment)
        environment.update({"VEHICLE_ID": edge_vehicle_id, "CAMERA_ID": camera_id, "RTSP_URL": rtsp_url})
        components.append(Component(
            name=name,
            command=[sys.executable, "-u", str(BASE_DIR / "run_vehicle_jetson.py")],
            environment=environment,
        ))
    return components


def main():
    check_expected_body_address()
    check_device_connectivity()
    reachable_camera_indexes = discover_reachable_camera_indexes()
    edge_vehicle_id = resolve_edge_vehicle_id(reachable_camera_indexes)
    LOG_DIR.mkdir(exist_ok=True)
    lock_handle = acquire_instance_lock()
    pid_path = BASE_DIR / "edge_supervisor.pid"
    pid_path.write_text(str(os.getpid()), encoding="ascii")
    edge_session_id = uuid.uuid4().hex
    edge_session_started_at_ms = int(time.time() * 1000)
    components = build_components(
        edge_session_id,
        edge_session_started_at_ms,
        reachable_camera_indexes,
        edge_vehicle_id,
    )
    print("Edge session: {} vehicle_id={}".format(
        edge_session_id, edge_vehicle_id
    ))
    print_domain_link_diagnostics()
    stopping = False

    def request_stop(_signum, _frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)

    print("Jetson 边缘端统一启动：{}".format(
        " + ".join(component.name for component in components) or "无启用组件"
    ))
    try:
        for component in components:
            component.start()
        while not stopping:
            now = time.monotonic()
            for component in components:
                if component.process is None:
                    if now >= component.restart_at:
                        component.start()
                    continue
                return_code = component.process.poll()
                if return_code is None:
                    continue
                print("[EXIT] {} code={}，{} 秒后重启".format(
                    component.name, return_code, RESTART_DELAY_SECONDS
                ))
                component.close_log()
                component.process = None
                component.restart_at = now + RESTART_DELAY_SECONDS
            time.sleep(1)
    finally:
        print("正在停止 Jetson 边缘端组件...")
        for component in reversed(components):
            component.stop()
        try:
            pid_path.unlink()
        except FileNotFoundError:
            pass
        if lock_handle is not None:
            lock_handle.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
