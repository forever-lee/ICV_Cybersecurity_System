#!/usr/bin/env python3
"""Start and supervise Jetson body, Bluetooth, GPS, WiFi, and camera uplinks.

Run on the Jetson from this directory:
    python3 start_edge.py

All settings can be overridden with environment variables; see README.md.
"""

import argparse
import ipaddress
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

try:
    from .common.network_interface import interface_for_address
except ImportError:  # Direct execution from jetson_ecs_443/.
    from common.network_interface import interface_for_address

try:
    from .body.body_component import build_body_components
    from .navigation.navigation_component import build_navigation_components
    from .wifi.wifi_component import build_wifi_components
    from .bluetooth.bluetooth_component import build_bluetooth_components
    from .video.video_component import build_video_components
except ImportError:  # Direct execution from jetson_ecs_443/.
    from body.body_component import build_body_components
    from navigation.navigation_component import build_navigation_components
    from wifi.wifi_component import build_wifi_components
    from bluetooth.bluetooth_component import build_bluetooth_components
    from video.video_component import build_video_components


BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / "logs"
NAVIGATION_FILE = BASE_DIR / "navigation_live.json"
NAVIGATION_UPLOADER_PATH = BASE_DIR / "navigation" / "navigation_uploader.py"
BODY_AGENT_PATH = BASE_DIR / "body" / "body_edge_agent.py"
BLUETOOTH_AGENT_PATH = BASE_DIR / "bluetooth" / "bluetooth_edge_agent.py"
RESTART_DELAY_SECONDS = 3
MAX_LOG_BYTES = 20 * 1024 * 1024
CLOUD_NETWORK_MODE = "ecs"  # "public"（cpolar）、"lan" 或 "ecs"
CLOUD_LAN_IP = ""  # lan 模式填写笔记本的局域网 IPv4
CLOUD_ECS_PUBLIC_IP = "47.109.71.25"  # ecs 模式填写实例运行后的公网 IPv4
DEFAULT_CLOUD_HTTP_URL = "https://icvseclxy.vip.cpolar.cn"
DEFAULT_CLOUD_WS_URL = "wss://icvsecvideo.vip.cpolar.cn"
DATA_PORT = 8001
VIDEO_PORT = 8002
DEFAULT_VEHICLE_INGEST_TOKEN = "vcl_687Nfse29GsoYlX0j8hPaK4ctMv_5g4nXBeYpy1Obu0"

class Component:
    def __init__(self, name, command, environment, work_dir=BASE_DIR, optional=False):
        self.name = name
        self.command = command
        self.environment = environment
        self.work_dir = work_dir
        self.optional = optional
        self.process = None
        self.log_handle = None
        self.restart_at = 0.0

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
            cwd=str(self.work_dir),
            stdin=subprocess.DEVNULL if self.optional else None,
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
        return "https://{}".format(address), "wss://{}".format(address)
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
    targets = []
    for index, (_, _, camera_url) in enumerate(configured_cameras(), start=1):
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
    cameras = []
    for index, host in enumerate(("192.168.4.87", "192.168.4.90", "192.168.4.91", "192.168.4.89"), start=1):
        camera_id = "camera-{:03d}".format(index)
        url = os.getenv("CAMERA_{}_RTSP_URL".format(index), "rtsp://{}:8554/main".format(host))
        cameras.append((camera_id, camera_id, url))
    return cameras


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
    """Use the same vehicle identity for all cameras and all domains."""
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
    video_only=False,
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
        "CLOUD_NETWORK_MODE": CLOUD_NETWORK_MODE.strip().lower(),
        "CLOUD_HTTP_URL": cloud_http_url,
        "CLOUD_WS_URL": cloud_ws_url,
        "VEHICLE_INGEST_TOKEN": ingest_token,
        "EDGE_SESSION_ID": edge_session_id,
        "EDGE_SESSION_STARTED_AT_MS": str(edge_session_started_at_ms),
    }
    components = []
    if not video_only:
        components.extend(build_body_components(Component, enabled, common_cloud_environment, edge_vehicle_id, interface_for_address, BODY_AGENT_PATH, cloud_http_url))
        components.extend(build_navigation_components(Component, enabled, common_cloud_environment, edge_vehicle_id, NAVIGATION_FILE, NAVIGATION_UPLOADER_PATH))
        components.extend(build_wifi_components(Component, enabled, common_cloud_environment, edge_vehicle_id, interface_for_address))
        components.extend(build_bluetooth_components(Component, enabled, common_cloud_environment, edge_vehicle_id, interface_for_address, BLUETOOTH_AGENT_PATH))
    components.extend(build_video_components(Component, enabled, common_cloud_environment, edge_vehicle_id, NAVIGATION_FILE, configured_cameras, reachable_camera_indexes))
    return components


def sender_components(args):
    code_dir = BASE_DIR.parent
    senders = []
    if args.wifi_sender:
        module = code_dir / "wifi_sender" / "bms_wifi_sender.py"
        if module.is_file():
            senders.append(Component("wifi_sender", [
                sys.executable, str(BASE_DIR / "start_wifi_sender.py"),
                args.wifi_interface, args.wifi_ssid,
            ], {}, work_dir=code_dir, optional=True))
        else:
            print("[SKIP] Wi-Fi sender missing: {}".format(module))
    if args.ble_sender:
        script = code_dir / "ble_sender" / "ble_s32_sender.py"
        if script.is_file():
            senders.append(Component("ble_sender", [
                os.getenv("BLE_SENDER_PYTHON") or sys.executable, str(script),
            ], {}, work_dir=script.parent, optional=True))
        else:
            print("[SKIP] BLE sender missing: {}".format(script))
    return senders


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video-only", action="store_true", help="probe cameras and start only video uploaders")
    parser.add_argument("--wifi-sender", action="store_true", help="connect Wi-Fi and start BMS sender")
    parser.add_argument("--ble-sender", action="store_true", help="start sibling ble_sender/ble_s32_sender.py")
    parser.add_argument("--wifi-interface", default="wlP7p1s0")
    parser.add_argument("--wifi-ssid", default="S32K344_WIFI")
    args = parser.parse_args()
    if args.video_only and (args.wifi_sender or args.ble_sender):
        parser.error("--video-only cannot be combined with sender options")
    if not args.video_only:
        check_expected_body_address()
        check_device_connectivity()
    reachable_camera_indexes = discover_reachable_camera_indexes()
    if args.video_only and not reachable_camera_indexes:
        return 1
    edge_vehicle_id = resolve_edge_vehicle_id(reachable_camera_indexes)
    LOG_DIR.mkdir(exist_ok=True)
    lock_handle = acquire_instance_lock()
    pid_path = BASE_DIR / "edge_supervisor.pid"
    pid_path.write_text(str(os.getpid()), encoding="ascii")
    edge_session_id = uuid.uuid4().hex
    edge_session_started_at_ms = int(time.time() * 1000)
    components = sender_components(args) + build_components(
        edge_session_id,
        edge_session_started_at_ms,
        reachable_camera_indexes,
        edge_vehicle_id,
        video_only=args.video_only,
    )
    print("Edge session: {} vehicle_id={}".format(
        edge_session_id, edge_vehicle_id
    ))
    if not args.video_only:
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
        for component in components[:]:
            try:
                component.start()
            except OSError as exc:
                if not component.optional:
                    raise
                component.close_log()
                components.remove(component)
                print("[SKIP] {}: {}".format(component.name, exc))
        while not stopping:
            now = time.monotonic()
            for component in components[:]:
                if component.process is None:
                    if now >= component.restart_at:
                        component.start()
                    continue
                return_code = component.process.poll()
                if return_code is None:
                    continue
                if component.optional:
                    component.stop()
                    components.remove(component)
                    print("[EXIT] {} code={} log={}；其余组件继续运行".format(
                        component.name, return_code, component.log_path))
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
