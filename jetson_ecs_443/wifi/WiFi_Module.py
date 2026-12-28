"""接收 WiFi 转 UDP 数据，并转发到车云监控页面。"""

import argparse
import json
import os
import random
import re
import socket
import time
import queue
import threading
from datetime import datetime
from urllib import error, request
try:
    from .wifi_control_agent import WifiControlAgent
except ImportError:
    from wifi_control_agent import WifiControlAgent

try:
    from ..common.network_interface import interface_for_address
except ImportError:
    from common.network_interface import interface_for_address


# 可直接修改，也可通过同名环境变量覆盖。
UDP_IP = os.getenv("WIFI_UDP_HOST", os.getenv("WIFI_JETSON_ADDRESS", "192.168.4.100"))
UDP_PORT = int(os.getenv("WIFI_UDP_PORT", "6001"))
WIFI_DEVICE_HOST = os.getenv("WIFI_DEVICE_HOST", "192.168.4.201").strip()
WIFI_JETSON_ADDRESS = os.getenv("WIFI_JETSON_ADDRESS", "192.168.4.100").strip()
WIFI_NETWORK_INTERFACE = interface_for_address(
    WIFI_JETSON_ADDRESS, os.getenv("WIFI_NETWORK_INTERFACE", "")
)
WIFI_DIAGNOSTIC_INTERVAL_SECONDS = max(
    1.0, float(os.getenv("WIFI_DIAGNOSTIC_INTERVAL_SECONDS", "5"))
)
CLOUD_HTTP_URL = os.getenv("CLOUD_HTTP_URL", "http://127.0.0.1:8001").rstrip("/")
VEHICLE_ID = os.getenv("VEHICLE_ID", "VHC-001")
# 必须与 run_cloud.py 中的 INGEST_TOKEN 一致。
INGEST_TOKEN = os.getenv(
    "VEHICLE_INGEST_TOKEN",
    "vcl_687Nfse29GsoYlX0j8hPaK4ctMv_5g4nXBeYpy1Obu0",
)


def now_ms():
    return int(time.time() * 1000)


def bytes_to_hex(data):
    return " ".join("{:02x}".format(value) for value in data)


def make_test_text(sequence):
    return "SSID=VCL-TEST;RSSI={};CH={};TX={}Kbps;SEQ={}".format(
        random.randint(-86, -35),
        random.choice([1, 6, 11]),
        random.randint(120, 2400),
        sequence,
    )


def extract_rssi(text):
    match = re.search(r"(?:^|[;,\s])RSSI\s*[=:]\s*(-?\d+)", text, re.IGNORECASE)
    return int(match.group(1)) if match else None


def extract_sender_time_ms(text):
    """Read the optional A-computer timestamp carried through S32K unchanged."""
    match = re.search(r"(?:^|,)TS=(\d{10,16})(?:,|$)", text)
    return int(match.group(1)) if match else None


def send_test_packets(host, port, count, interval):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        for sequence in range(1, count + 1):
            text = make_test_text(sequence)
            sock.sendto(text.encode("utf-8"), (host, port))
            print("Test UDP sent to {}:{}  Data: {}".format(host, port, text))
            if sequence < count:
                time.sleep(interval)
    finally:
        sock.close()


def build_cloud_payload(data, addr, udp_received_at_ms=None):
    """Build telemetry using the Computer B TS value as the source timestamp."""
    text = data.decode("utf-8", errors="replace").strip()
    if udp_received_at_ms is None:
        udp_received_at_ms = now_ms()
    payload = {
        "udp_received_at_ms": udp_received_at_ms,
        "source": "{}:{}".format(addr[0], addr[1]),
        "text": text,
        "hex": bytes_to_hex(data),
        "byte_count": len(data),
    }
    rssi = extract_rssi(text)
    if rssi is not None:
        payload["rssi"] = rssi
    sender_time_ms = extract_sender_time_ms(text)
    if sender_time_ms is not None:
        payload["sender_time_ms"] = sender_time_ms
        payload["source_time_ms"] = sender_time_ms
        payload["timestamp_source"] = "computer_b_ts"
        payload["sender_to_edge_latency_ms"] = max(
            0, udp_received_at_ms - sender_time_ms
        )
    else:
        payload["source_time_ms"] = udp_received_at_ms
        payload["timestamp_source"] = "jetson_udp_receive"
    return payload


def forward_to_cloud(data, addr, udp_received_at_ms=None):
    payload = build_cloud_payload(data, addr, udp_received_at_ms)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    url = "{}/api/vehicles/{}/wifi".format(CLOUD_HTTP_URL, VEHICLE_ID)
    http_request = request.Request(
        url,
        data=body,
        headers={
            "Authorization": "Bearer {}".format(INGEST_TOKEN),
            "Content-Type": "application/json; charset=utf-8",
        },
        method="POST",
    )
    try:
        with request.urlopen(http_request, timeout=5) as response:
            return 200 <= response.status < 300
    except error.HTTPError as exc:
        print("Cloud rejected WiFi data: HTTP {} {}".format(exc.code, exc.reason))
    except (error.URLError, socket.timeout) as exc:
        print("Cloud forwarding failed: {}".format(exc))
    return False


class TelemetryUploader(threading.Thread):
    """HTTP never blocks UDP reception or control ACKs; queue is bounded."""
    def __init__(self):
        super().__init__(daemon=True)
        self.items = queue.Queue(maxsize=256)
        self.stopped = threading.Event()
        self.dropped = 0

    def enqueue(self, data, addr, at):
        try:
            self.items.put_nowait((data, addr, at))
        except queue.Full:
            self.dropped += 1
            print("[UPLOAD] Queue full; dropped={} (no silent overflow)".format(self.dropped), flush=True)

    def run(self):
        while not self.stopped.is_set():
            try:
                item = self.items.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                ok = forward_to_cloud(*item)
                print("CLOUD : {} backlog={}".format("accepted" if ok else "failed", self.items.qsize()), flush=True)
            except Exception as exc:
                print("[UPLOAD] {}".format(exc), flush=True)


def run_receiver(host, port, control_enabled=True):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 262144)
    sock.bind((host, port))
    sock.settimeout(1.0)
    uploader = TelemetryUploader()
    uploader.start()
    control = WifiControlAgent(sock, (WIFI_DEVICE_HOST, 6002), CLOUD_HTTP_URL, VEHICLE_ID, INGEST_TOKEN) if control_enabled else None
    if control:
        control.start()
        print("[CONTROL] Cloud polling active, downlink {}:6002".format(WIFI_DEVICE_HOST), flush=True)
    print("UDP receiver started, listening on {}:{}".format(host, port))
    print(
        "[WiFi LINK] S32K344 Ethernet {} -> cable/UDP -> switch -> "
        "Jetson {} {}:{}".format(
            WIFI_DEVICE_HOST,
            WIFI_NETWORK_INTERFACE,
            WIFI_JETSON_ADDRESS,
            port,
        )
    )
    print(
        "[WiFi RX CHECK] Listening on {}; expected source IP: {}".format(
            host, WIFI_DEVICE_HOST
        )
    )
    print("Forwarding WiFi data to {} (vehicle {})".format(CLOUD_HTTP_URL, VEHICLE_ID))
    print("Latency source: Computer B packet TS (no Jetson-to-ESP32 time sync)")
    print("Waiting for data...")

    started_at = time.monotonic()
    last_packet_at = None
    next_diagnostic_at = started_at + WIFI_DIAGNOSTIC_INTERVAL_SECONDS
    packet_count = 0

    try:
        while True:
            try:
                data, addr = sock.recvfrom(4096)
                udp_received_at_ms = now_ms()
            except socket.timeout:
                current_time = time.monotonic()
                if current_time >= next_diagnostic_at:
                    if last_packet_at is None:
                        print(
                            "[WiFi RX WAIT] No UDP packet received for {:.0f}s; "
                            "check {} -> {} {}:{}".format(
                                current_time - started_at,
                                WIFI_DEVICE_HOST,
                                WIFI_NETWORK_INTERFACE,
                                WIFI_JETSON_ADDRESS,
                                port,
                            )
                        )
                    else:
                        print(
                            "[WiFi RX WAIT] No new UDP packet for {:.0f}s; "
                            "received total={}".format(
                                current_time - last_packet_at,
                                packet_count,
                            )
                        )
                    next_diagnostic_at = current_time + WIFI_DIAGNOSTIC_INTERVAL_SECONDS
                continue
            packet_count += 1
            last_packet_at = time.monotonic()
            next_diagnostic_at = last_packet_at + WIFI_DIAGNOSTIC_INTERVAL_SECONDS
            timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            text = data.decode("utf-8", errors="replace").strip()
            if text.startswith("ACK,"):
                if control:
                    control.receive_ack(data, addr)
                print("[CONTROL ACK] {} from {} (excluded from telemetry)".format(text, addr), flush=True)
                continue
            print(
                "[WiFi RX OK] packet={} source={}:{} bytes={} received_at={}".format(
                    packet_count,
                    addr[0],
                    addr[1],
                    len(data),
                    timestamp,
                )
            )
            if WIFI_DEVICE_HOST and addr[0] != WIFI_DEVICE_HOST:
                print(
                    "[WiFi RX WARN] Unexpected source IP {}; expected S32K344 {}".format(
                        addr[0], WIFI_DEVICE_HOST
                    )
                )
            if text.startswith("SYNC,TS="):
                print("[WiFi RX SYNC] Synchronization packet received; telemetry upload skipped")
                continue
            line = "[{}] From {}:{}  Data: {}".format(timestamp, addr[0], addr[1], text)
            print(line)
            print("HEX   : {}".format(bytes_to_hex(data)))
            with open("wifi_udp_log.txt", "a", encoding="utf-8") as log_file:
                log_file.write(line + "\n")
            uploader.enqueue(data, addr, udp_received_at_ms)
            print("-" * 60)
    except KeyboardInterrupt:
        print("\nWiFi receiver stopped.")
    finally:
        uploader.stopped.set()
        uploader.join(timeout=6)
        if control:
            control.stopped.set()
            control.join(timeout=5)
        sock.close()


def main():
    parser = argparse.ArgumentParser(description="WiFi UDP receiver and cloud forwarder")
    parser.add_argument("--host", default=UDP_IP, help="UDP listen address")
    parser.add_argument("--port", type=int, default=UDP_PORT, help="UDP listen port")
    parser.add_argument("--no-control", action="store_true", help="receive telemetry only")
    parser.add_argument("--send-test", action="store_true", help="send random UDP test data and exit")
    parser.add_argument("--target-host", default="127.0.0.1", help="test packet target host")
    parser.add_argument("--count", type=int, default=1, help="number of test packets")
    parser.add_argument("--interval", type=float, default=0.5, help="seconds between test packets")
    args = parser.parse_args()
    if args.send_test:
        send_test_packets(args.target_host, args.port, max(1, args.count), max(0, args.interval))
    else:
        run_receiver(args.host, args.port, control_enabled=not args.no_control)


if __name__ == "__main__":
    main()
