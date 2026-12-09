"""Cloud relay and V-SHIELD connected-vehicle cybersecurity console."""

import argparse
import asyncio
import base64
import binascii
import importlib.util
import io
import ipaddress
import json
import logging
import math
import os
import random
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
from collections import deque
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import quote, unquote

import cv2
import numpy as np
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.websockets import WebSocketState

from stream_protocol import (
    FMP4_HEADER_SIZE,
    FMP4_KIND_INIT,
    FMP4_KIND_MEDIA,
    HEADER_SIZE,
    now_ms,
    unpack_fmp4,
    unpack_frame,
)
from wifi_ids import detect_wifi_intrusion, parse_charging_packet, detect_wifi_rate
from wifi_control import WifiControl
from tunnel_ports import DATA_LOCAL_PORT, VIDEO_LOCAL_PORT, tunnel_route_allowed
from video_ticket import issue_video_ticket, verify_video_ticket
from cloud_protocol import parse_bluetooth_ack as parse_bluetooth_device_ack, parse_bluetooth_message_ack, MAX_MESSAGE_BYTES
from body_blf_monitor import MAX_UPLOAD_BYTES, summarize_blf, vector_monitor, edge_monitor_for
from can_log_service import (
    CanLogDependencyError,
    CanLogError,
    CanLogNotFoundError,
    CanLogValidationError,
    get_can_log_service,
)


BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
REFERENCE_LIBRARY_DIR = (STATIC_DIR / "reference-library").resolve()
COCKPIT_VIDEO_DIR = Path(
    os.getenv("COCKPIT_VIDEO_DIR") or BASE_DIR.parent / "实车测试视频"
).resolve()
COCKPIT_EXPECTED_IMAGE_DIR = Path(
    os.getenv("COCKPIT_EXPECTED_IMAGE_DIR") or BASE_DIR.parent / "测试expected图片"
).resolve()
COCKPIT_VIDEO_EXTENSIONS = {".mp4", ".m4v", ".webm", ".mov"}
COCKPIT_EXPECTED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
INGEST_TOKEN = os.getenv("VEHICLE_INGEST_TOKEN", "change-me-in-production")
DASHBOARD_ACCESS_TOKEN = os.getenv("DASHBOARD_ACCESS_TOKEN", "")
DATA_PUBLIC_HOST = os.getenv("DATA_PUBLIC_HOST", "icvseclxy.vip.cpolar.cn").lower()
VIDEO_PUBLIC_HOST = os.getenv("VIDEO_PUBLIC_HOST", "icvsecvideo.vip.cpolar.cn").lower()
VIDEO_PUBLIC_WS_URL = os.getenv("VIDEO_PUBLIC_WS_URL", "wss://icvsecvideo.vip.cpolar.cn").rstrip("/")
VIDEO_TICKET_SECRET = secrets.token_bytes(32)
OFFLINE_AFTER_SECONDS = float(os.getenv("OFFLINE_AFTER_SECONDS", "4"))
MAX_FRAME_BYTES = int(os.getenv("MAX_FRAME_BYTES", str(4 * 1024 * 1024)))
BLUETOOTH_OFFLINE_AFTER_SECONDS = float(os.getenv("BLUETOOTH_OFFLINE_AFTER_SECONDS", "10"))
BLUETOOTH_CONTROL_OFFLINE_AFTER_SECONDS = float(
    os.getenv("BLUETOOTH_CONTROL_OFFLINE_AFTER_SECONDS", "5")
)
BLUETOOTH_CONTROL_EXPIRY_SECONDS = max(10.0, float(
    os.getenv("BLUETOOTH_CONTROL_EXPIRY_SECONDS", "15")
))
BLUETOOTH_CONTROL_MODE = os.getenv("BLUETOOTH_CONTROL_MODE", "hardware").strip().lower()
MAX_BLUETOOTH_TEXT_BYTES = int(os.getenv("MAX_BLUETOOTH_TEXT_BYTES", "2048"))
WIFI_OFFLINE_AFTER_SECONDS = float(os.getenv("WIFI_OFFLINE_AFTER_SECONDS", "10"))
MAX_WIFI_TEXT_BYTES = int(os.getenv("MAX_WIFI_TEXT_BYTES", "4096"))
NAVIGATION_OFFLINE_AFTER_SECONDS = float(os.getenv("NAVIGATION_OFFLINE_AFTER_SECONDS", "10"))
AMAP_JS_KEY = os.getenv("AMAP_JS_KEY", "").strip()
AMAP_SECURITY_JS_CODE = os.getenv("AMAP_SECURITY_JS_CODE", "").strip()
AMAP_SERVICE_HOST = os.getenv("AMAP_SERVICE_HOST", "").strip()
CLOUD_FRAME_BUFFER_FRAMES = max(30, int(os.getenv("CLOUD_FRAME_BUFFER_FRAMES", "300")))
# Keep a continuity window for temporary cpolar/mobile-network stalls. At the
# default 1-second fragment duration this costs roughly 5-6 MB per vehicle at
# 2.2 Mbps, while avoiding visible timeline gaps after short interruptions.
FMP4_BUFFER_SEGMENTS = max(4, int(os.getenv("FMP4_BUFFER_SEGMENTS", "20")))
BODY_DATA_TIMEOUT_SECONDS = float(os.getenv("BODY_DATA_TIMEOUT_SECONDS", "10"))
BODY_EVENT_HOLD_SECONDS = 5
BODY_EVENT_TIMEOUT_MS = 8000
BODY_CONTROL_TIMEOUT_MS = int(os.getenv("BODY_CONTROL_TIMEOUT_MS", "10000"))
BODY_CANOE_ATTACK_TIMEOUT_MS = int(os.getenv("BODY_CANOE_ATTACK_TIMEOUT_MS", "30000"))
BODY_CANOE_ATTACK_TYPES = (
    "CAN消息重放",
    "有线通信安全类工具",
    "获取车辆控制权限",
    "车辆通信协议攻击",
    "UDS",
    "有线通信协议及接口攻击",
)
BODY_CANOE_DEFAULT_ATTACK_TYPE = "CAN消息重放"
CANOE_AGENT_AUTOSTART_ON_ATTACK = os.getenv(
    "CANOE_AGENT_AUTOSTART_ON_ATTACK", "0"
).strip().lower() in {"1", "true", "yes", "on"}
CANOE_CONFIG_PATH = Path(os.getenv(
    "CANOE_CONFIG_PATH", str(BASE_DIR / "canoe_gateway" / "canoe_attack.cfg")
)).expanduser().resolve()
CANOE_AGENT_CLOUD_URL = os.getenv(
    "CANOE_AGENT_CLOUD_URL", "http://127.0.0.1:8001"
).strip().rstrip("/")
CANOE_AGENT_VEHICLE_ID = os.getenv("CANOE_AGENT_VEHICLE_ID", "VHC-001").strip()
CANOE_AGENT_LOG_PATH = Path(os.getenv(
    "CANOE_AGENT_LOG_PATH", str(BASE_DIR / "logs" / "canoe_attack_agent.log")
)).expanduser().resolve()
MAX_COMPARISON_IMAGE_BYTES = int(os.getenv("MAX_COMPARISON_IMAGE_BYTES", str(MAX_FRAME_BYTES)))
HMI_COMPARISON_PATH = os.getenv("HMI_COMPARISON_PATH", "").strip()
CAN_FLOW_MAX_REPLAY_FRAMES = max(
    1, min(10000, int(os.getenv("CAN_FLOW_MAX_REPLAY_FRAMES", "6000")))
)
S32_COMPACT_TIME_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-_"
S32_COMPACT_TIME_PATTERN = re.compile(r"^(S32K344_HELLO_\d{2})([0-9A-Za-z_-]{3})$")
S32_SOURCE_TIME_PATTERN = re.compile(r"(?:^|;)TS=(\d{13})(?=;|$)")
S32_SHORT_ABNORMAL_PATTERN = re.compile(r"^S32K344_ABNORMAL_(\d{2})$")
S32_NORMAL_PATTERN = re.compile(r"^S32K344_HELLO_\d{2,4}$")
S32_ABNORMAL_PATTERN = re.compile(
    r"^S32K344_ABNORMAL_\d{4};TYPE=BLE_ATTACK;LEVEL=HIGH$"
)

_HMI_COMPARE_FUNCTION = None
_HMI_COMPARE_SOURCE = None
HMI_COMPARISON_RUNTIME = {
    "status": "starting",
    "source": None,
    "error": None,
    "loaded_at_ms": 0,
}

_CANOE_AGENT_PROCESS = None
_CANOE_AGENT_LOG_HANDLE = None
_CANOE_AGENT_LOCK = threading.Lock()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
LOGGER = logging.getLogger("vehicle-cloud")
CAN_LOG_SERVICE = get_can_log_service(BASE_DIR)


class VehicleState:
    def __init__(self, vehicle_id):
        self.vehicle_id = vehicle_id
        self.frame = None
        self.frame_buffer = deque(maxlen=CLOUD_FRAME_BUFFER_FRAMES)
        self.sequence = -1
        self.last_seen_monotonic = 0.0
        self.last_seen_ms = 0
        self.connected = False
        self.source_address = None
        self.metrics = {
            "vehicle_id": vehicle_id,
            "status": "offline",
            "transport": "WebSocket / JPEG",
            "schema_version": 1,
        }
        self.domains = {
            "video": {"status": "active"},
            "chassis": {"status": "reserved"},
            "powertrain": {"status": "reserved"},
            "body": {"status": "reserved"},
            "cockpit": {"status": "reserved"},
            "adas": {"status": "reserved"},
        }
        self.history = deque(maxlen=180)
        self.frame_arrivals = deque(maxlen=300)
        self.condition = asyncio.Condition()
        self.ingest_lock = asyncio.Lock()
        self.ingest_websocket = None
        self.fmp4_init = None
        self.fmp4_fragments = deque(maxlen=FMP4_BUFFER_SEGMENTS)
        self.fmp4_condition = asyncio.Condition()
        self.fmp4_ingest_lock = asyncio.Lock()
        self.fmp4_ingest_websocket = None
        self.fmp4_connected = False
        self.viewer_count = 0
        self.received_frames = 0
        self.invalid_frames = 0
        self.last_sequence = None
        self.cloud_dropped_frames = 0
        self.bluetooth_sequence = 0
        self.bluetooth_last_seen_ms = 0
        self.bluetooth_latest = None
        self.bluetooth_history = deque(maxlen=60)
        self.bluetooth_traffic_history = deque(maxlen=60)
        self.bluetooth_abnormal_count = 0
        self.bluetooth_latest_abnormal = None
        self.bluetooth_abnormal_history = deque(maxlen=60)
        self.bluetooth_abnormal_fingerprints = set()
        self.bluetooth_abnormal_fingerprint_order = deque()
        self.bluetooth_control_sequence = 0
        self.bluetooth_control_last_seen_ms = 0
        self.bluetooth_control_state = "unknown"
        self.bluetooth_control_pending = None
        self.bluetooth_control_last_ack = None
        self.bluetooth_control_mode = BLUETOOTH_CONTROL_MODE
        self.bluetooth_local_session = None
        self.bluetooth_local_revision = -1
        self.bluetooth_local_ble_connected = False
        self.wifi_sequence = 0
        self.wifi_charge_count = 0
        self.wifi_charge_history = deque(maxlen=12)
        self.wifi_last_seen_ms = 0
        self.wifi_latest = None
        self.wifi_history = deque(maxlen=60)
        self.wifi_ids_last_good_soc = None
        self.wifi_ids_last_good_sequence = None
        self.wifi_ids_alert_count = 0
        self.wifi_ids_latest_alert = None
        self.wifi_control = WifiControl()
        self.body_sequence = 0
        self.body_frame_history = deque(maxlen=80)
        self.body_alerts = deque(maxlen=40)
        self.body_intrusion_alerts = deque(maxlen=20)
        self.body_intrusion_count = 0
        self.body_latest_intrusion = None
        # CANoe system variables are configured as signed Int32. Keep the
        # cloud idempotency key positive and representable by COM/CAPL.
        self.body_canoe_attack_sequence = now_ms() & 0x7FFFFFFF
        self.body_canoe_attack_command = None
        self.body_canoe_agent_last_seen_ms = 0
        self.body_last_seen_ms = 0
        # Seed from wall clock so a cloud restart does not reuse the last K3
        # idempotency key and accidentally turn a new action into a duplicate.
        self.body_event_sequence = now_ms() & 0xFFFFFFFF
        self.body_event_command = None
        self.body_control_sequence = now_ms() & 0xFFFFFFFF
        self.body_control = {
            "sequence": 0,
            "action": "start",
            "desired_state": "running",
            "status": "idle",
            "requested_at_ms": None,
            "dispatched_at_ms": None,
            "acknowledged_at_ms": None,
            "error": "",
        }
        self.navigation = None
        self.navigation_session_id = None
        self.navigation_session_started_at_ms = 0
        self.navigation_history = []
        self.navigation_last_key = None

    def online(self):
        return (self.connected or self.fmp4_connected) and (time.monotonic() - self.last_seen_monotonic) < OFFLINE_AFTER_SECONDS

    def snapshot(self, include_navigation_history=False):
        data = dict(self.metrics)
        domains = dict(self.domains)
        domains["body"] = self.body_snapshot()
        data.update(
            {
                "vehicle_id": self.vehicle_id,
                "status": "online" if self.online() else "offline",
                "last_seen_ms": self.last_seen_ms,
                "viewer_count": self.viewer_count,
                "received_frames": self.received_frames,
                "cloud_dropped_frames": self.cloud_dropped_frames,
                "invalid_frames": self.invalid_frames,
                "domains": domains,
                "bluetooth": self.bluetooth_snapshot(),
                "wifi": self.wifi_snapshot(),
                "navigation": self.navigation_snapshot(),
                "navigation_session_id": self.navigation_session_id,
                "navigation_history_count": len(self.navigation_history),
            }
        )
        if include_navigation_history:
            data["navigation_history"] = list(self.navigation_history)
        data["cockpit_stream"] = self.cockpit_stream_snapshot(data["status"])
        return data

    def begin_navigation_session(self, session_id, started_at_ms=0):
        session_id = str(session_id or "").strip()[:64]
        if not session_id:
            return False
        try:
            started_at_ms = int(started_at_ms or 0)
        except (TypeError, ValueError):
            started_at_ms = 0
        if session_id == self.navigation_session_id:
            return False
        self.navigation_session_id = session_id
        self.navigation_session_started_at_ms = max(0, started_at_ms)
        self.navigation = None
        self.navigation_history = []
        self.navigation_last_key = None
        return True

    def record_navigation(self, payload, session_id=None, session_started_at_ms=0):
        self.begin_navigation_session(session_id, session_started_at_ms)
        navigation = normalize_navigation(payload)
        if (
            self.navigation_session_started_at_ms
            and navigation["captured_at_ms"] < self.navigation_session_started_at_ms
        ):
            return False
        self.navigation = navigation
        point_key = (
            navigation["captured_at_ms"],
            navigation["longitude"],
            navigation["latitude"],
        )
        if point_key != self.navigation_last_key:
            self.navigation_history.append(dict(navigation))
            self.navigation_last_key = point_key
        return True

    def cockpit_stream_snapshot(self, status):
        """Expose the existing video relay metrics to the cockpit test page."""
        fields = (
            "stream_mode", "transport", "codec", "encoder", "pipeline",
            "sequence", "width", "height", "fps", "encoded_fps",
            "bitrate_kbps", "upload_kbps", "segment_bytes", "segment_seconds",
            "ingest_latency_ms", "queue_seconds", "queue_dropped_fragments",
            "queue_dropped_frames", "capture_reconnects", "agent_reconnects",
            "source_status",
        )
        stream = {key: self.metrics[key] for key in fields if key in self.metrics}
        stream.update({
            "vehicle_id": self.vehicle_id,
            "status": status,
            "last_seen_ms": self.last_seen_ms,
            "received_frames": self.received_frames,
            "cloud_dropped_frames": self.cloud_dropped_frames,
            "invalid_frames": self.invalid_frames,
            "viewer_count": self.viewer_count,
            "ingest_connected": self.fmp4_connected,
            "init_received": self.fmp4_init is not None,
            "buffered_fragments": len(self.fmp4_fragments),
        })
        return stream

    def navigation_snapshot(self):
        if not self.navigation:
            return None
        data = dict(self.navigation)
        captured_at_ms = data.get("captured_at_ms", 0)
        data["status"] = (
            "online"
            if captured_at_ms and now_ms() - captured_at_ms < NAVIGATION_OFFLINE_AFTER_SECONDS * 1000
            else "stale"
        )
        return data

    def bluetooth_snapshot(self):
        online = bool(
            self.bluetooth_last_seen_ms
            and now_ms() - self.bluetooth_last_seen_ms < BLUETOOTH_OFFLINE_AFTER_SECONDS * 1000
        )
        return {
            "status": "online" if online else "offline",
            "last_seen_ms": self.bluetooth_last_seen_ms,
            "packet_count": self.bluetooth_sequence,
            "latest": self.bluetooth_latest,
            "history": list(self.bluetooth_history)[:12],
            "traffic_history": list(self.bluetooth_traffic_history)[:12],
            "abnormal_count": self.bluetooth_abnormal_count,
            "latest_abnormal": self.bluetooth_latest_abnormal,
            "abnormal_history": list(self.bluetooth_abnormal_history)[:12],
            "control": self.bluetooth_control_snapshot(),
        }

    def bluetooth_control_snapshot(self):
        self.expire_bluetooth_control()
        agent_online = bool(
            self.bluetooth_control_last_seen_ms
            and now_ms() - self.bluetooth_control_last_seen_ms
            < BLUETOOTH_CONTROL_OFFLINE_AFTER_SECONDS * 1000
        )
        pending = self.bluetooth_control_pending
        return {
            "mode": self.bluetooth_control_mode,
            "agent_status": "online" if agent_online else "offline",
            "last_seen_ms": self.bluetooth_control_last_seen_ms,
            "state": self.bluetooth_control_state,
            "status": pending.get("status") if pending else (
                self.bluetooth_control_last_ack.get("status")
                if self.bluetooth_control_last_ack else "idle"
            ),
            "pending": bool(pending),
            "pending_command": pending.get("command") if pending else None,
            "pending_text": pending.get("text") if pending and pending.get("command") == "message" else None,
            "pending_id": pending.get("id") if pending else None,
            "expires_at_ms": pending.get("expires_at_ms") if pending else None,
            "last_ack": self.bluetooth_control_last_ack,
            "ble_connected": self.bluetooth_local_ble_connected if self.bluetooth_control_mode == "local_sender" else None,
        }

    def expire_bluetooth_control(self):
        pending = self.bluetooth_control_pending
        if pending and now_ms() >= pending["expires_at_ms"]:
            self.bluetooth_control_last_ack = {
                "id": pending["id"], "command": pending["command"],
                "status": "expired", "message": "未收到发送端确认",
                "acknowledged_at_ms": now_ms(),
            }
            self.bluetooth_control_pending = None

    def wifi_snapshot(self):
        online = bool(
            self.wifi_last_seen_ms
            and now_ms() - self.wifi_last_seen_ms < WIFI_OFFLINE_AFTER_SECONDS * 1000
        )
        control = self.wifi_control.snapshot()
        history = [dict(record, direction="RX") for record in self.wifi_history]
        history.extend(control["history"])
        history.sort(key=lambda record: record["received_at_ms"], reverse=True)
        return {
            "status": "online" if online else "offline",
            "last_seen_ms": self.wifi_last_seen_ms,
            "packet_count": self.wifi_sequence,
            "charge_count": self.wifi_charge_count,
            "charge_history": list(self.wifi_charge_history),
            "latest_charge": self.wifi_charge_history[0] if self.wifi_charge_history else None,
            "rx_count": self.wifi_sequence + control["rx_count"],
            "tx_count": control["tx_count"],
            "traffic_history": history[:80],
            "receive_rate_pps": getattr(self, "wifi_receive_rate", 0),
            "latest": self.wifi_latest,
            "history": list(self.wifi_history)[:12],
            "control": control,
            "ids": {
                "status": "alert" if self.wifi_ids_latest_alert else "normal",
                "alert_count": self.wifi_ids_alert_count,
                "latest_alert": self.wifi_ids_latest_alert,
            },
        }

    def body_snapshot(self):
        body = dict(self.domains.get("body") or {})
        snapshot_at_ms = now_ms()
        age_ms = snapshot_at_ms - self.body_last_seen_ms if self.body_last_seen_ms else None
        online = age_ms is not None and age_ms <= BODY_DATA_TIMEOUT_SECONDS * 1000
        link = dict(body.get("link") or {})
        if not online:
            link.update({"mcu_status": "timeout", "edge_status": "timeout", "upload_status": "timeout"})
        link.update({
            "cloud_status": "online" if online else "timeout",
            "last_upload_at_ms": self.body_last_seen_ms or None,
            "age_ms": age_ms,
        })
        body["status"] = "online" if online else "offline"
        body["connected"] = online
        body["link"] = link

        command = self.body_event_command
        if command and command.get("status") in {"pending", "executing"}:
            if snapshot_at_ms - command["requested_at_ms"] >= BODY_EVENT_TIMEOUT_MS:
                command["status"] = "timeout"
                command["completed_at_ms"] = snapshot_at_ms
                command["error"] = "K3真实CAN回读超时"
        control = self.body_control
        if control.get("status") in {"queued", "delivering"}:
            requested_at_ms = int(control.get("requested_at_ms") or 0)
            if requested_at_ms and snapshot_at_ms - requested_at_ms >= BODY_CONTROL_TIMEOUT_MS:
                control["status"] = "expired"
                control["completed_at_ms"] = snapshot_at_ms
                control["error"] = "等待K3真实状态确认超时"
        canoe_attack = self.body_canoe_attack_command
        if canoe_attack and canoe_attack.get("status") in {"queued", "injecting"}:
            requested_at_ms = int(canoe_attack.get("requested_at_ms") or 0)
            if requested_at_ms and snapshot_at_ms - requested_at_ms >= BODY_CANOE_ATTACK_TIMEOUT_MS:
                canoe_attack["status"] = "timeout"
                canoe_attack["completed_at_ms"] = snapshot_at_ms
                canoe_attack["error"] = "{}秒内未收到K3/Jetson真实篡改报文".format(
                    max(1, BODY_CANOE_ATTACK_TIMEOUT_MS // 1000)
                )
        if canoe_attack:
            restore_due_at_ms = int(canoe_attack.get("restore_due_at_ms") or 0)
            canoe_attack["active"] = bool(
                canoe_attack.get("status") in {"queued", "injecting"}
                or (
                    canoe_attack.get("status") == "detected"
                    and restore_due_at_ms > snapshot_at_ms
                )
            )
        body["event_command"] = dict(command) if command else None
        intrusion_alerts = [
            alert for alert in self.body_intrusion_alerts
            if snapshot_at_ms - int(alert.get("created_at_ms") or 0) <= 60000
        ]
        alerts = intrusion_alerts + list(self.body_alerts)
        if self.body_last_seen_ms and not online:
            alerts.insert(0, {
                "key": "link:timeout", "level": "critical", "title": "车身数据超时",
                "detail": "S32K344或Jetson上传链路已超过{}秒无数据".format(BODY_DATA_TIMEOUT_SECONDS),
                "created_at_ms": self.body_last_seen_ms + int(BODY_DATA_TIMEOUT_SECONDS * 1000),
            })
        body["alerts"] = alerts[:12]
        body["frame_count"] = self.body_sequence
        frame_history = list(self.body_frame_history)
        latest_frame = frame_history[0] if frame_history else None
        if latest_frame and str(latest_frame.get("can_id") or "").lower() == "0x180":
            simulation_step = latest_frame.get("simulation_step")
            if simulation_step is not None:
                periodic_group = body_periodic_group(simulation_step)
                profile = BODY_SIGNAL_GROUPS[periodic_group]
                # The K3 raw periodic frame remains 0x180.  Only the Web
                # overview is projected to the logical group selected by the
                # K3 simulation step; raw history remains unchanged.
                latest_frame = dict(latest_frame)
                latest_frame.update({
                    "can_id": profile["can_id"],
                    "frame_name": profile["frame_name"],
                    "cycle_ms": profile["cycle_ms"],
                    "send_type": "周期触发/逻辑分组",
                    "event": "周期状态刷新",
                    "data_hex": body_payload_bytes(
                        body, int(latest_frame.get("sequence") or 0), periodic_group
                    ),
                    "overview_only": True,
                    "overview_source": "K3周期阶段映射",
                    "raw_can_id": "0x180",
                })
        if command:
            command_status = str(command.get("status") or "")
            completed_at_ms = int(command.get("completed_at_ms") or 0)
            event_window_active = command_status in {"pending", "executing"} or (
                command_status == "succeeded"
                and completed_at_ms > 0
                and snapshot_at_ms < completed_at_ms + int(command.get(
                    "hold_seconds", BODY_EVENT_HOLD_SECONDS
                )) * 1000
            )
            event_can_id = BODY_EVENT_CAN_IDS.get(str(command.get("action") or ""))
            requested_at_ms = int(command.get("requested_at_ms") or 0)
            if event_window_active and event_can_id:
                event_frame = next((
                    frame for frame in frame_history
                    if str(frame.get("can_id") or "").lower() == event_can_id.lower()
                    and int(frame.get("cloud_receive_time_ms") or 0) >= requested_at_ms
                ), None)
                if event_frame:
                    latest_frame = event_frame
                elif command_status in {"pending", "executing", "succeeded"} and latest_frame:
                    # Some K3 builds acknowledge the real CAN0 readback but
                    # only expose the periodic 0x180 frame in their UDP raw
                    # frame slot. Keep history truthful and create a separate
                    # overview-only frame. Pending frames are explicitly marked
                    # as unconfirmed; they must not look like hardware success.
                    event_group = BODY_EVENT_GROUPS.get(str(command.get("action") or ""))
                    profile = BODY_SIGNAL_GROUPS.get(event_group or "")
                    if profile:
                        latest_frame = dict(latest_frame)
                        latest_frame.update({
                            "can_id": profile["can_id"],
                            "frame_name": profile["frame_name"],
                            "cycle_ms": 0,
                            "send_type": (
                                "Web事件触发/CAN回读" if command_status == "succeeded"
                                else "Web事件待K3确认"
                            ),
                            "event": "{}（{}）".format(
                                command.get("label") or "车身事件",
                                "已确认" if command_status == "succeeded" else "等待回读",
                            ),
                            "data_hex": body_payload_bytes(
                                body, int(latest_frame.get("sequence") or 0), event_group
                            ),
                            "overview_only": True,
                            "overview_source": (
                                "K3真实事件确认" if command_status == "succeeded"
                                else "Web命令待确认"
                            ),
                            "event_pending": command_status != "succeeded",
                        })
        body["latest_frame"] = latest_frame
        visible_frames = frame_history[:8]
        recent_intrusion = next(
            (
                frame for frame in frame_history
                if frame.get("is_intrusion")
                and snapshot_at_ms - int(frame.get("cloud_receive_time_ms") or 0) <= 60000
            ),
            None,
        )
        if recent_intrusion and recent_intrusion not in visible_frames:
            if len(visible_frames) >= 8:
                visible_frames[-1] = recent_intrusion
            else:
                visible_frames.append(recent_intrusion)
        body["frame_history"] = visible_frames
        body["intrusion"] = {
            "count": self.body_intrusion_count,
            "latest": dict(self.body_latest_intrusion) if self.body_latest_intrusion else None,
        }
        body["canoe_attack"] = dict(canoe_attack) if canoe_attack else None
        body["canoe_attack_types"] = list(BODY_CANOE_ATTACK_TYPES)
        body["canoe_agent_online"] = bool(
            self.body_canoe_agent_last_seen_ms
            # The agent waits up to eight seconds for the five-second CAPL
            # restore window, so a five-second heartbeat threshold flickers
            # offline during every successful injection.
            and snapshot_at_ms - self.body_canoe_agent_last_seen_ms < 15000
        )
        body["transmission_control"] = dict(control)
        return body


class Registry:
    def __init__(self):
        self.vehicles = {}
        self.camera_streams = {}

    def get_camera(self, vehicle_id, camera_id="camera-001"):
        vehicle_id = normalize_vehicle_id(vehicle_id)
        camera_id = normalize_camera_id(camera_id)
        if camera_id == "camera-001":
            return self.get(vehicle_id)
        key = (vehicle_id, camera_id)
        if key not in self.camera_streams:
            self.camera_streams[key] = VehicleState(vehicle_id)
        return self.camera_streams[key]

    def get(self, vehicle_id):
        vehicle_id = normalize_vehicle_id(vehicle_id)
        if vehicle_id not in self.vehicles:
            self.vehicles[vehicle_id] = VehicleState(vehicle_id)
        return self.vehicles[vehicle_id]


def normalize_vehicle_id(value):
    cleaned = "".join(ch for ch in value.upper() if ch.isalnum() or ch in "-_")[:40]
    if not cleaned:
        raise HTTPException(status_code=400, detail="invalid vehicle id")
    return cleaned


def normalize_camera_id(value):
    if value not in {"camera-001", "camera-002"}:
        raise HTTPException(status_code=400, detail="invalid camera id")
    return value


def camera_metrics_snapshot(vehicle_id, camera_id, include_navigation_history=False):
    vehicle = registry.get(vehicle_id)
    data = vehicle.snapshot(include_navigation_history)
    if camera_id == "camera-001":
        data["camera_id"] = camera_id
        return data
    camera = registry.get_camera(vehicle_id, camera_id)
    for key in data["cockpit_stream"]:
        if key != "vehicle_id":
            data.pop(key, None)
    video = camera.cockpit_stream_snapshot("online" if camera.online() else "offline")
    data.update(video)
    data.update({key: camera.metrics[key] for key in video if key in camera.metrics})
    data["cockpit_stream"] = video
    data["camera_id"] = camera_id
    return data


def create_video_ticket(vehicle_id, camera_id):
    vehicle_id = normalize_vehicle_id(vehicle_id)
    camera_id = normalize_camera_id(camera_id)
    return issue_video_ticket(VIDEO_TICKET_SECRET, vehicle_id, camera_id)


def valid_video_ticket(ticket, vehicle_id, camera_id):
    return verify_video_ticket(VIDEO_TICKET_SECRET, ticket, vehicle_id, camera_id)


def bearer_token(headers):
    value = headers.get("authorization", "")
    if value.lower().startswith("bearer "):
        return value[7:].strip()
    return ""


def token_matches(actual, expected):
    return bool(actual and expected and secrets.compare_digest(str(actual), str(expected)))


def require_local_bluetooth_sender(request):
    """The sender and cloud run on one laptop; never expose this IPC over LAN."""
    try:
        address = ipaddress.ip_address(request.client.host)
    except (AttributeError, TypeError, ValueError):
        raise HTTPException(status_code=403, detail="local sender only")
    if not address.is_loopback:
        raise HTTPException(status_code=403, detail="local sender only")


def comparison_algorithm_candidates():
    candidates = []
    if HMI_COMPARISON_PATH:
        configured = Path(HMI_COMPARISON_PATH).expanduser()
        candidates.append(configured if configured.is_absolute() else BASE_DIR / configured)
    candidates.extend(
        (
            BASE_DIR / "hmi_comparison.py",
            BASE_DIR.parent / "expected和actual算法" / "AI_Apple_Bad" / "hmi_comparison.py",
        )
    )
    return candidates


def get_hmi_compare_function():
    """Load the Expected/Actual algorithm without duplicating its implementation."""

    global _HMI_COMPARE_FUNCTION, _HMI_COMPARE_SOURCE
    if _HMI_COMPARE_FUNCTION is not None:
        return _HMI_COMPARE_FUNCTION

    source_path = next(
        (path.resolve() for path in comparison_algorithm_candidates() if path.is_file()),
        None,
    )
    if source_path is None:
        searched = ", ".join(str(path) for path in comparison_algorithm_candidates())
        raise RuntimeError("未找到 hmi_comparison.py；已检查：{}".format(searched))

    module_name = "_vshield_hmi_comparison"
    specification = importlib.util.spec_from_file_location(module_name, str(source_path))
    if specification is None or specification.loader is None:
        raise RuntimeError("无法加载图像比对算法：{}".format(source_path))
    module = importlib.util.module_from_spec(specification)
    sys.modules[module_name] = module
    try:
        specification.loader.exec_module(module)
    except Exception:
        sys.modules.pop(module_name, None)
        raise
    compare_function = getattr(module, "compare_frames", None)
    if not callable(compare_function):
        raise RuntimeError("图像比对算法未提供 compare_frames：{}".format(source_path))
    _HMI_COMPARE_FUNCTION = compare_function
    _HMI_COMPARE_SOURCE = source_path
    LOGGER.info("hmi_comparison_loaded source=%s", source_path)
    return _HMI_COMPARE_FUNCTION


def canoe_agent_process_running():
    process = _CANOE_AGENT_PROCESS
    return bool(process is not None and process.poll() is None)


def ensure_canoe_agent_started():
    """Start the local CANoe bridge on demand from the Web attack button."""
    global _CANOE_AGENT_PROCESS, _CANOE_AGENT_LOG_HANDLE

    if os.name != "nt":
        raise RuntimeError("CANoe自动启动仅支持安装CANoe的Windows主机")
    if not CANOE_CONFIG_PATH.is_file():
        raise RuntimeError("找不到CANoe配置：{}".format(CANOE_CONFIG_PATH))
    script_path = BASE_DIR / "canoe_gateway" / "canoe_attack_agent.py"
    if not script_path.is_file():
        raise RuntimeError("找不到CANoe代理：{}".format(script_path))

    with _CANOE_AGENT_LOCK:
        if canoe_agent_process_running():
            return {
                "started": False,
                "already_running": True,
                "pid": _CANOE_AGENT_PROCESS.pid,
            }

        if _CANOE_AGENT_LOG_HANDLE is not None:
            try:
                _CANOE_AGENT_LOG_HANDLE.close()
            except Exception:
                pass
            _CANOE_AGENT_LOG_HANDLE = None

        CANOE_AGENT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        _CANOE_AGENT_LOG_HANDLE = CANOE_AGENT_LOG_PATH.open(
            "a", encoding="utf-8", buffering=1
        )
        environment = os.environ.copy()
        environment.update({
            "CLOUD_HTTP_URL": CANOE_AGENT_CLOUD_URL,
            "VEHICLE_ID": CANOE_AGENT_VEHICLE_ID,
            "VEHICLE_INGEST_TOKEN": INGEST_TOKEN,
            "CANOE_CONFIG_PATH": str(CANOE_CONFIG_PATH),
            "PYTHONUNBUFFERED": "1",
        })
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            _CANOE_AGENT_PROCESS = subprocess.Popen(
                [sys.executable, str(script_path)],
                cwd=str(BASE_DIR),
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=_CANOE_AGENT_LOG_HANDLE,
                stderr=subprocess.STDOUT,
                creationflags=creationflags,
            )
        except Exception:
            _CANOE_AGENT_LOG_HANDLE.close()
            _CANOE_AGENT_LOG_HANDLE = None
            raise
        LOGGER.info(
            "canoe_agent_started pid=%s config=%s log=%s",
            _CANOE_AGENT_PROCESS.pid,
            CANOE_CONFIG_PATH,
            CANOE_AGENT_LOG_PATH,
        )
        return {
            "started": True,
            "already_running": False,
            "pid": _CANOE_AGENT_PROCESS.pid,
            "log_path": str(CANOE_AGENT_LOG_PATH),
        }


def stop_managed_canoe_agent():
    global _CANOE_AGENT_PROCESS, _CANOE_AGENT_LOG_HANDLE
    with _CANOE_AGENT_LOCK:
        if canoe_agent_process_running():
            _CANOE_AGENT_PROCESS.terminate()
            try:
                _CANOE_AGENT_PROCESS.wait(timeout=3)
            except subprocess.TimeoutExpired:
                _CANOE_AGENT_PROCESS.kill()
        _CANOE_AGENT_PROCESS = None
        if _CANOE_AGENT_LOG_HANDLE is not None:
            try:
                _CANOE_AGENT_LOG_HANDLE.close()
            except Exception:
                pass
        _CANOE_AGENT_LOG_HANDLE = None


def comparison_runtime_snapshot():
    return {
        "status": HMI_COMPARISON_RUNTIME["status"],
        "source": HMI_COMPARISON_RUNTIME["source"],
        "error": HMI_COMPARISON_RUNTIME["error"],
        "loaded_at_ms": HMI_COMPARISON_RUNTIME["loaded_at_ms"],
    }


def initialize_hmi_comparison():
    HMI_COMPARISON_RUNTIME.update(status="starting", source=None, error=None, loaded_at_ms=0)
    try:
        compare_function = get_hmi_compare_function()
    except Exception as error:
        HMI_COMPARISON_RUNTIME.update(status="error", error=str(error))
        LOGGER.exception("hmi_comparison_startup_failure")
        return None
    HMI_COMPARISON_RUNTIME.update(
        status="ready",
        source=_HMI_COMPARE_SOURCE.name if _HMI_COMPARE_SOURCE else "hmi_comparison.py",
        error=None,
        loaded_at_ms=now_ms(),
    )
    LOGGER.info("hmi_comparison_ready waiting_for_images=true")
    return compare_function


def decode_comparison_image(data_url):
    if not isinstance(data_url, str):
        raise HTTPException(status_code=400, detail="actual_image must be a base64 image data URL")
    header, separator, encoded = data_url.partition(",")
    if not separator or not header.lower().startswith("data:image/") or ";base64" not in header.lower():
        raise HTTPException(status_code=400, detail="actual_image must be a base64 image data URL")
    if len(encoded) > ((MAX_COMPARISON_IMAGE_BYTES + 2) // 3) * 4 + 16:
        raise HTTPException(status_code=413, detail="actual image is too large")
    try:
        image_bytes = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail="actual_image contains invalid base64 data")
    if not image_bytes or len(image_bytes) > MAX_COMPARISON_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="actual image is empty or too large")
    image = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise HTTPException(status_code=400, detail="actual_image is not a supported image")
    return image


def resolve_reference_image(reference_url):
    if not isinstance(reference_url, str):
        raise HTTPException(status_code=400, detail="expected_image must be a reference-library URL")
    clean_path = reference_url.split("?", 1)[0].replace("\\", "/")
    roots = (
        ("/static/reference-library/", REFERENCE_LIBRARY_DIR),
        ("/api/cockpit/expected/", COCKPIT_EXPECTED_IMAGE_DIR),
    )
    match = next(((prefix, root) for prefix, root in roots if clean_path.startswith(prefix)), None)
    if match is None:
        raise HTTPException(
            status_code=400,
            detail="expected_image must come from the configured cockpit reference library",
        )
    prefix, root = match
    relative_path = unquote(clean_path[len(prefix):])
    candidate = (root / relative_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid expected_image path")
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="expected image was not found")
    encoded = np.fromfile(str(candidate), dtype=np.uint8)
    image = cv2.imdecode(encoded, cv2.IMREAD_COLOR)
    if image is None:
        raise HTTPException(status_code=400, detail="expected image is not readable")
    return candidate, image


def public_reference_image_url(path):
    resolved = Path(path).resolve()
    for prefix, root in (
        ("/static/reference-library/", REFERENCE_LIBRARY_DIR),
        ("/api/cockpit/expected/", COCKPIT_EXPECTED_IMAGE_DIR),
    ):
        try:
            relative_path = resolved.relative_to(root)
        except ValueError:
            continue
        return prefix + quote(relative_path.as_posix())
    raise ValueError("reference image is outside configured libraries")


def encode_comparison_preview(image):
    ok, encoded = cv2.imencode(".jpg", image, (cv2.IMWRITE_JPEG_QUALITY, 88))
    if not ok:
        return None
    return "data:image/jpeg;base64," + base64.b64encode(encoded.tobytes()).decode("ascii")


def finite_number(payload, keys, minimum, maximum, required=False):
    for key in keys:
        if key not in payload or payload[key] is None:
            continue
        try:
            value = float(payload[key])
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="{} must be numeric".format(keys[0]))
        if not math.isfinite(value) or not minimum <= value <= maximum:
            raise HTTPException(
                status_code=400,
                detail="{} must be between {} and {}".format(keys[0], minimum, maximum),
            )
        return value
    if required:
        raise HTTPException(status_code=400, detail="{} is required".format(keys[0]))
    return None


def normalize_navigation(payload):
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="navigation payload must be an object")
    latitude = finite_number(payload, ("latitude", "lat"), -90, 90, required=True)
    longitude = finite_number(payload, ("longitude", "lng", "lon"), -180, 180, required=True)
    speed_kph = finite_number(payload, ("speed_kph", "speed"), 0, 500)
    heading_deg = finite_number(payload, ("heading_deg", "heading"), 0, 360)
    accuracy_m = finite_number(payload, ("accuracy_m", "accuracy"), 0, 100000)
    try:
        captured_at_ms = int(payload.get("captured_at_ms") or now_ms())
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="captured_at_ms must be an integer")
    if captured_at_ms <= 0 or captured_at_ms > now_ms() + 60000:
        raise HTTPException(status_code=400, detail="captured_at_ms is outside the accepted range")
    coordinate_system = str(payload.get("coordinate_system", "WGS84")).upper().replace("-", "")
    if coordinate_system not in {"WGS84", "GCJ02"}:
        raise HTTPException(status_code=400, detail="coordinate_system must be WGS84 or GCJ02")
    return {
        "latitude": round(latitude, 7),
        "longitude": round(longitude, 7),
        "speed_kph": round(speed_kph, 1) if speed_kph is not None else None,
        "heading_deg": round(heading_deg % 360, 1) if heading_deg is not None else None,
        "accuracy_m": round(accuracy_m, 1) if accuracy_m is not None else None,
        "coordinate_system": coordinate_system,
        "source": str(payload.get("source", "GNSS"))[:32],
        "captured_at_ms": captured_at_ms,
        "received_at_ms": now_ms(),
    }


BODY_SIGNAL_GROUPS = {
    "door": {
        "fields": ("Door_FL", "Door_FR", "Door_RL", "Door_RR"),
        "can_id": "0x351", "frame_name": "BodyDoorStatus",
        "pdu_name": "BodyDoorStatusPdu", "cycle_ms": 100,
    },
    "lock": {
        "fields": ("CentralLockState",),
        "can_id": "0x352", "frame_name": "CentralLockStatus",
        "pdu_name": "CentralLockStatusPdu", "cycle_ms": 500,
    },
    "light": {
        "fields": ("LowBeam", "HighBeam", "TurnLeft", "TurnRight", "Hazard"),
        "can_id": "0x353", "frame_name": "BodyLightStatus",
        "pdu_name": "BodyLightStatusPdu", "cycle_ms": 50,
    },
}

BODY_TEST_ACTIONS = {
    "door_fl": ("Door_FL", "左前门"),
    "door_fr": ("Door_FR", "右前门"),
    "door_rl": ("Door_RL", "左后门"),
    "door_rr": ("Door_RR", "右后门"),
    "central_lock": ("CentralLockState", "中央门锁"),
    "low_beam": ("LowBeam", "近光灯"),
    "high_beam": ("HighBeam", "远光灯"),
    "turn_left": ("TurnLeft", "左转向灯"),
    "turn_right": ("TurnRight", "右转向灯"),
    "hazard": ("Hazard", "双闪"),
}

BODY_EVENT_CAN_IDS = {
    "door_fl": "0x351",
    "door_fr": "0x351",
    "door_rl": "0x351",
    "door_rr": "0x351",
    "central_lock": "0x352",
    "low_beam": "0x353",
    "high_beam": "0x353",
    "turn_left": "0x353",
    "turn_right": "0x353",
    "hazard": "0x353",
}

BODY_EVENT_GROUPS = {
    "door_fl": "door",
    "door_fr": "door",
    "door_rl": "door",
    "door_rr": "door",
    "central_lock": "lock",
    "low_beam": "light",
    "high_beam": "light",
    "turn_left": "light",
    "turn_right": "light",
    "hazard": "light",
}


def body_periodic_group(simulation_step):
    """Map K3's periodic demo step to the logical Web overview group."""
    step = int(simulation_step or 0)
    if 1 <= step <= 4:
        return "door"
    if 5 <= step <= 9:
        return "light"
    return "lock"

def body_switch(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value == 1
    return str(value).strip().lower() in {"1", "true", "on", "open", "opened", "active"}


def body_payload_bytes(body, sequence, group_name):
    doors = sum(
        (1 << index) if body_switch(body.get(field, False)) else 0
        for index, field in enumerate(BODY_SIGNAL_GROUPS["door"]["fields"])
    ) if group_name == "door" else 0
    lock = 1 if str(body.get("CentralLockState", "unlocked")).lower() == "locked" else 0
    if group_name != "lock":
        lock = 0
    lights = sum(
        (1 << index) if body_switch(body.get(field, False)) else 0
        for index, field in enumerate(BODY_SIGNAL_GROUPS["light"]["fields"])
    ) if group_name == "light" else 0
    values = [doors, lock, lights, 0, 0, 0, sequence & 0x0F]
    values.append(sum(values) & 0xFF)
    return " ".join("{:02X}".format(value) for value in values)


def extract_body_signals(payload):
    signal_payload = payload.get("signals") if isinstance(payload.get("signals"), dict) else {}
    values, validity, reasons = {}, {}, {}
    for group in BODY_SIGNAL_GROUPS.values():
        for field in group["fields"]:
            if field in signal_payload:
                raw = signal_payload[field]
            elif field in payload:
                raw = payload[field]
            else:
                continue
            if isinstance(raw, dict):
                values[field] = raw.get("value")
                validity[field] = bool(raw.get("valid", True))
                reasons[field] = str(raw.get("reason", ""))[:120]
            else:
                values[field] = raw
                validity[field] = bool(payload.get("valid", True))
                reasons[field] = str(payload.get("invalid_reason", ""))[:120]
    return values, validity, reasons


def normalize_raw_can_frame(payload, fallback_can_id, fallback_data_hex):
    raw = payload.get("raw_frame") if isinstance(payload.get("raw_frame"), dict) else payload
    value = raw.get("can_id", fallback_can_id)
    try:
        can_id_number = int(str(value), 0)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="can_id must be a decimal or hexadecimal integer")
    if not 0 <= can_id_number <= 0x1FFFFFFF:
        raise HTTPException(status_code=400, detail="can_id is outside the CAN/CAN-FD range")
    data_hex = str(raw.get("data_hex", fallback_data_hex)).replace("0x", "").replace(",", " ").strip()
    try:
        data = bytes.fromhex(data_hex)
    except ValueError:
        raise HTTPException(status_code=400, detail="data_hex must contain hexadecimal bytes")
    try:
        dlc = int(raw.get("dlc", len(data)))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="dlc must be an integer")
    if not 0 <= dlc <= 64 or len(data) != dlc:
        raise HTTPException(status_code=400, detail="dlc must match the number of data_hex bytes")
    return "0x{:X}".format(can_id_number), dlc, " ".join("{:02X}".format(item) for item in data)


def body_alerts(body, validity, reasons, timestamp):
    alerts = []
    for field, valid in validity.items():
        if not valid:
            alerts.append({
                "key": "invalid:{}".format(field), "level": "warning", "title": "信号无效",
                "detail": "{} {}".format(field, reasons.get(field) or "未通过有效性校验"),
                "created_at_ms": timestamp,
            })
    if str(body.get("can_status", "normal")).lower() not in {"normal", "ok", "online", "active"}:
        alerts.append({
            "key": "can:abnormal", "level": "critical", "title": "CAN通信异常",
            "detail": "当前CAN状态：{}".format(body.get("can_status")), "created_at_ms": timestamp,
        })
    door_open = any(body_switch(body.get(field, False)) for field in BODY_SIGNAL_GROUPS["door"]["fields"])
    if str(body.get("CentralLockState", "")).lower() == "locked" and door_open:
        alerts.append({
            "key": "conflict:locked-door-open", "level": "warning", "title": "车门状态冲突",
            "detail": "中央门锁已锁止，但仍检测到开启车门", "created_at_ms": timestamp,
        })
    if body_switch(body.get("Hazard", False)) and not (
        body_switch(body.get("TurnLeft", False)) and body_switch(body.get("TurnRight", False))
    ):
        alerts.append({
            "key": "conflict:hazard", "level": "warning", "title": "灯光状态冲突",
            "detail": "双闪开启时左右转向灯状态不一致", "created_at_ms": timestamp,
        })
    return alerts


def detect_canoe_body_tamper(state, frame, body, received_at_ms):
    """Confirm the attack only from a valid K3/Jetson raw CAN readback."""
    command = state.body_canoe_attack_command
    if command and command.get("can_id") == "0x211":
        return None
    if not command or command.get("status") not in {"injecting", "detected"}:
        return None
    if received_at_ms < int(command.get("requested_at_ms") or 0):
        return None
    if received_at_ms - int(command.get("requested_at_ms") or 0) > BODY_CANOE_ATTACK_TIMEOUT_MS:
        return None
    if str(frame.get("can_id", "")).lower() != "0x351" or int(frame.get("dlc") or 0) != 8:
        return None
    try:
        raw_bytes = bytes.fromhex(str(frame.get("data_hex", "")))
    except ValueError:
        return None
    if len(raw_bytes) != 8:
        return None
    if not (raw_bytes[0] & 0x01):
        return None
    if str(body.get("CentralLockState", "")).lower() != "locked":
        return None

    attack_type = str(command.get("attack_type") or BODY_CANOE_DEFAULT_ATTACK_TYPE)
    frame.update({
        "is_intrusion": True,
        "intrusion_type": "door_fl_tamper",
        "intrusion_label": "CANoe左前门状态篡改",
        "attack_type": attack_type,
        "intrusion_reason": "中央门锁已锁止，但左前门处于开启状态",
        "anomaly_location": "Byte 0 · Bit 0（Door_FL）：0 → 1",
    })
    state.body_intrusion_count += 1
    state.body_latest_intrusion = {
        "type": "door_fl_tamper",
        "label": frame["intrusion_label"],
        "attack_type": attack_type,
        "reason": frame["intrusion_reason"],
        "can_id": frame["can_id"],
        "data_hex": frame["data_hex"],
        "anomaly_location": frame["anomaly_location"],
        "path": "CANoe → K3 → Jetson → 云端",
        "created_at_ms": received_at_ms,
        "sequence": frame["sequence"],
    }
    first_detection = command.get("status") != "detected"
    if first_detection:
        command["status"] = "detected"
        command["detected_at_ms"] = received_at_ms
        command["completed_at_ms"] = received_at_ms
        command["detected_frame"] = dict(state.body_latest_intrusion)
        command["error"] = ""
    if not first_detection:
        return None
    alert = {
        "key": "conflict:locked-door-open",
        "level": "critical",
        "title": "检测到{}".format(attack_type),
        "detail": "{}：中央门锁已锁止，但左前门状态为开启".format(attack_type),
        "can_id": frame["can_id"],
        "data_hex": frame["data_hex"],
        "anomaly_location": frame["anomaly_location"],
        "created_at_ms": received_at_ms,
    }
    state.body_intrusion_alerts.appendleft(alert)
    return alert


def record_body_update(state, payload, is_test=False):
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="body payload must be an object")
    previous = dict(state.domains.get("body") or {})
    received_at_ms = now_ms()
    try:
        captured_at_ms = int(payload.get("captured_at_ms") or received_at_ms)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="captured_at_ms must be an integer")
    if captured_at_ms <= 0 or captured_at_ms > received_at_ms + 60000:
        raise HTTPException(status_code=400, detail="captured_at_ms is outside the accepted range")

    reported_fields, validity, invalid_reasons = extract_body_signals(payload)
    body = dict(previous)
    changed_at = dict(previous.get("signal_changed_at_ms") or {})
    for field, value in reported_fields.items():
        if previous.get(field) != value:
            changed_at[field] = captured_at_ms
        body[field] = value
    link_input = payload.get("link") if isinstance(payload.get("link"), dict) else {}
    try:
        udp_received_at_ms = int(
            link_input.get("udp_received_at_ms", captured_at_ms)
        )
    except (TypeError, ValueError):
        udp_received_at_ms = captured_at_ms
    if udp_received_at_ms <= 0 or udp_received_at_ms > received_at_ms + 60000:
        udp_received_at_ms = captured_at_ms
    try:
        board_sent_at_ms = int(link_input.get("board_sent_at_ms") or 0)
    except (TypeError, ValueError):
        board_sent_at_ms = 0
    timestamp_synchronized = bool(
        link_input.get("timestamp_synchronized")
        and board_sent_at_ms > 0
        and board_sent_at_ms <= received_at_ms + 1000
    )
    latency_origin_ms = (
        board_sent_at_ms if timestamp_synchronized else udp_received_at_ms
    )
    source = str(payload.get("source", previous.get("source", "S32K344-CAN")))[:80]
    interface_path = str(payload.get("interface_path", link_input.get(
        "interface_path", "S32K344/CAN → Ethernet → Jetson → HTTPS"
    )))[:160]
    body.update({
        "status": "online",
        "can_status": payload.get("can_status", previous.get("can_status", "normal")),
        "captured_at_ms": captured_at_ms,
        "updated_at_ms": received_at_ms,
        "source": source,
        "device_id": str(payload.get("device_id", previous.get("device_id", "S32K344-001")))[:64],
        "signal_validity": dict(previous.get("signal_validity") or {}, **validity),
        "signal_invalid_reasons": dict(previous.get("signal_invalid_reasons") or {}, **invalid_reasons),
        "signal_changed_at_ms": changed_at,
        "latest_change_at_ms": max(changed_at.values()) if changed_at else captured_at_ms,
        "link": {
            "mcu_status": str(link_input.get("mcu_status", "online"))[:24],
            "edge_status": str(link_input.get("edge_status", "online"))[:24],
            "upload_status": str(link_input.get("upload_status", "online"))[:24],
            "edge_received_at_ms": int(link_input.get("edge_received_at_ms", received_at_ms)),
            "udp_received_at_ms": udp_received_at_ms,
            "board_sent_at_ms": board_sent_at_ms or None,
            "timestamp_synchronized": timestamp_synchronized,
            "latency_scope": str(link_input.get(
                "latency_scope", "capture_to_cloud_ingest"
            ))[:64],
            "interface_path": interface_path,
        },
        "data_mode": "test" if is_test else "real",
    })
    if "transmission_enabled" in payload:
        body["transmission_enabled"] = bool(payload["transmission_enabled"])
    for transient in ("frame_history", "latest_frame", "frame_count", "alerts"):
        body.pop(transient, None)
    state.domains["body"] = body
    state.body_last_seen_ms = received_at_ms
    apply_body_event_ack(state, payload, body, received_at_ms)
    apply_body_transmission_ack(state, payload, body, received_at_ms)

    alerts = body_alerts(body, body["signal_validity"], body["signal_invalid_reasons"], received_at_ms)
    state.body_alerts.clear()
    state.body_alerts.extend(alerts)

    created_frames = []
    raw_supplied = isinstance(payload.get("raw_frame"), dict) or "can_id" in payload or "data_hex" in payload
    groups = []
    if raw_supplied:
        profile = next((item for item in BODY_SIGNAL_GROUPS.values() if item["can_id"].lower() == str(
            (payload.get("raw_frame") or payload).get("can_id", "")
        ).lower()), None)
        groups = [("raw", profile or {"can_id": "0x0", "frame_name": "UnknownBodyFrame", "cycle_ms": 0}, reported_fields)]
    else:
        for group_name, profile in BODY_SIGNAL_GROUPS.items():
            values = {key: value for key, value in reported_fields.items() if key in profile["fields"]}
            if values:
                groups.append((group_name, profile, values))

    for group_name, profile, group_values in groups:
        state.body_sequence += 1
        fallback_hex = body_payload_bytes(body, state.body_sequence, group_name) if group_name != "raw" else ""
        can_id, dlc, data_hex = normalize_raw_can_frame(payload, profile["can_id"], fallback_hex)
        frame_valid = bool(payload.get("valid", True)) and all(validity.get(key, True) for key in group_values)
        frame = {
            "sequence": state.body_sequence,
            "event": " / ".join(group_values.keys()) or "RAW_FRAME",
            "can_id": can_id,
            "frame_name": str((payload.get("raw_frame") or payload).get("frame_name", profile["frame_name"]))[:64],
            "cycle_ms": int((payload.get("raw_frame") or payload).get("cycle_ms", profile.get("cycle_ms", 0)) or 0),
            "send_type": str((payload.get("raw_frame") or payload).get("send_type", "周期+事件触发"))[:32],
            "dlc": dlc, "data_hex": data_hex, "signal_changes": group_values,
            "vehicle_time_ms": captured_at_ms, "cloud_receive_time_ms": received_at_ms,
            "latency_ms": int(max(0, received_at_ms - latency_origin_ms)),
            "valid": frame_valid,
            "invalid_reason": "" if frame_valid else str(payload.get("invalid_reason", "信号或报文有效性校验失败"))[:160],
            "device_id": body["device_id"], "interface_path": interface_path,
            "source": source, "test": bool(is_test),
        }
        if payload.get("simulation_step") is not None:
            frame["simulation_step"] = max(0, min(255, int(payload["simulation_step"])))
        if raw_supplied and frame_valid:
            detect_canoe_body_tamper(state, frame, body, received_at_ms)
        state.body_frame_history.appendleft(frame)
        created_frames.append(frame)
    return state.body_snapshot(), created_frames


def body_event_target_matches(body, field, target):
    if field == "CentralLockState":
        return (str(body.get(field, "")).lower() == "locked") == bool(target)
    return body_switch(body.get(field, False)) == bool(target)


def queue_body_event_command(state, action):
    """Queue a real K3 command; never fabricate telemetry or a CAN frame."""
    if action not in BODY_TEST_ACTIONS:
        raise HTTPException(status_code=400, detail="unsupported body event action")
    field, label = BODY_TEST_ACTIONS[action]
    current = state.domains.get("body") or {}
    current_on = (
        str(current.get(field, "unlocked")).lower() == "locked"
        if field == "CentralLockState"
        else body_switch(current.get(field, False))
    )
    state.body_event_sequence = (state.body_event_sequence + 1) & 0xFFFFFFFF
    if state.body_event_sequence == 0:
        state.body_event_sequence = 1
    state.body_event_command = {
        "sequence": state.body_event_sequence,
        "action": action,
        "field": field,
        "label": label,
        "target": not current_on,
        "hold_seconds": BODY_EVENT_HOLD_SECONDS,
        "status": "pending",
        "requested_at_ms": now_ms(),
        "dispatched_at_ms": None,
        "completed_at_ms": None,
        "error": "",
    }
    return dict(state.body_event_command)


def apply_body_event_ack(state, payload, body, received_at_ms):
    ack = payload.get("control_ack")
    command = state.body_event_command
    if not isinstance(ack, dict) or not command:
        return
    try:
        sequence = int(ack.get("sequence") or 0)
    except (TypeError, ValueError):
        return
    if sequence != command["sequence"]:
        return
    result = str(ack.get("result") or "unknown")
    if result in {"applied", "duplicate"} and body_event_target_matches(
        body, command["field"], command["target"]
    ):
        command["status"] = "succeeded"
        command["completed_at_ms"] = received_at_ms
        command["error"] = ""
    elif result == "restored" and command.get("status") == "succeeded":
        command["status"] = "restored"
        command["restored_at_ms"] = received_at_ms
    elif result in {"rejected", "unknown"}:
        command["status"] = "failed"
        command["completed_at_ms"] = received_at_ms
        command["error"] = "K3拒绝或无法识别控制命令"


def apply_body_transmission_ack(state, payload, body, received_at_ms):
    ack = payload.get("transmission_ack")
    command = state.body_control
    if not isinstance(ack, dict) or command.get("status") not in {"queued", "delivering"}:
        return
    try:
        sequence = int(ack.get("sequence") or 0)
    except (TypeError, ValueError):
        return
    if sequence != command.get("sequence") or ack.get("action") != command.get("action"):
        return

    result = str(ack.get("result") or "unknown")
    if result == "error":
        command["status"] = "error"
        command["completed_at_ms"] = received_at_ms
        command["error"] = "K3拒绝控制命令：{}".format(ack.get("error") or "unknown")
        return
    if result not in {"applied", "duplicate"}:
        return

    target_enabled = command["action"] == "start"
    if bool(body.get("transmission_enabled")) != target_enabled:
        command["status"] = "error"
        command["completed_at_ms"] = received_at_ms
        command["error"] = "K3确认状态与控制目标不一致"
        return
    command["status"] = "applied"
    command["acknowledged_at_ms"] = received_at_ms
    command["completed_at_ms"] = received_at_ms
    command["actual_state"] = "running" if target_enabled else "stopped"
    command["error"] = ""


def login_page():
    return """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>V-SHIELD · 访问验证</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#060d18;color:#e8f3fa;font-family:Segoe UI,Microsoft YaHei,sans-serif;background-image:linear-gradient(#20d6e705 1px,transparent 1px),linear-gradient(90deg,#20d6e705 1px,transparent 1px),radial-gradient(circle at 50% 30%,#17649626,transparent 40%);background-size:36px 36px,36px 36px,auto}form{width:min(370px,calc(100% - 40px));padding:36px;background:#0b1829ee;border:1px solid #20d6e72b;border-radius:10px;box-shadow:0 25px 80px #0008}small{color:#20d6e7;letter-spacing:.18em}h2{margin:8px 0;font-size:24px;letter-spacing:.12em}p{color:#71879a;font-size:12px;line-height:1.7}input,button{width:100%;box-sizing:border-box;border-radius:5px;padding:13px;margin-top:10px;font:inherit}input{color:#fff;background:#071321;border:1px solid #6fabdb24;outline:none}input:focus{border-color:#20d6e766}button{border:1px solid #20d6e766;background:#20d6e71a;color:#aef8fc;font-weight:600;cursor:pointer}</style></head>
<body><form action="/" method="get"><small>VEHICLE CYBER RANGE</small><h2>V-SHIELD</h2><p>智能网联汽车攻防平台已启用访问保护，请输入云端启动窗口显示的访问口令。</p><input name="access_token" type="password" autocomplete="current-password" placeholder="访问口令" required autofocus><button type="submit">进入安全运营中心</button></form></body></html>"""


registry = Registry()
app = FastAPI(title="V-SHIELD Vehicle Cybersecurity Platform", version="2.0.0")

class TunnelRouteGate:
    """Apply the same host/path policy to HTTP and WebSocket requests."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in {"http", "websocket"}:
            return await self.app(scope, receive, send)
        local_port = (scope.get("server") or (None, None))[1]
        if not tunnel_route_allowed(local_port, scope.get("path", "")):
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 4403})
            else:
                response = JSONResponse({"detail": "route unavailable on this tunnel"}, status_code=404)
                await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _media_files(root, extensions):
    if not root.is_dir():
        return []
    return sorted(
        (
            path for path in root.iterdir()
            if path.is_file() and path.suffix.lower() in extensions
        ),
        key=lambda path: path.name.casefold(),
    )


def _safe_media_file(root, file_name, extensions):
    if not isinstance(file_name, str) or not file_name or Path(file_name).name != file_name:
        raise HTTPException(status_code=400, detail="invalid media file name")
    candidate = (root / file_name).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid media file path")
    if candidate.suffix.lower() not in extensions or not candidate.is_file():
        raise HTTPException(status_code=404, detail="media file was not found")
    return candidate

# WebScan 独立部署，通过测试工具页面中的同源入口跳转到实际服务。
WEBSCAN_PUBLIC_URL = os.getenv(
    "WEBSCAN_PUBLIC_URL", ""
).strip()


@app.get("/webscan", include_in_schema=False)
async def open_webscan():
    if not WEBSCAN_PUBLIC_URL:
        raise HTTPException(status_code=503, detail="WebScan service is not configured")
    return RedirectResponse(url=WEBSCAN_PUBLIC_URL, status_code=302)


@app.on_event("startup")
async def start_hmi_comparison_runtime():
    """Warm the comparison engine without blocking the other vehicle domains."""

    await asyncio.to_thread(initialize_hmi_comparison)


@app.on_event("shutdown")
async def stop_canoe_agent_runtime():
    """Do not leave a hidden CANoe bridge process after the cloud exits."""

    await asyncio.to_thread(stop_managed_canoe_agent)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    public_path = request.url.path in {
        "/healthz", "/readyz", "/public/live/VHC-001",
    }
    domain_ingest = request.method == "POST" and "/domains/" in request.url.path
    body_inspector_ingest = (
        request.method == "POST" and request.url.path.endswith("/body/edge-monitor")
    )
    bluetooth_ingest = request.method == "POST" and (
        request.url.path.endswith("/bluetooth")
        or request.url.path.endswith("/bluetooth/timing")
        or request.url.path.endswith("/bluetooth/control/ack")
    )
    bluetooth_control_poll = (
        request.method == "GET" and request.url.path.endswith("/bluetooth/control/next")
    )
    bluetooth_local_ipc = "/bluetooth/local/" in request.url.path and request.method in {"GET", "POST"}
    wifi_ingest = request.method == "POST" and request.url.path.endswith("/wifi")
    wifi_edge_control = (
        (request.method == "GET" and request.url.path.endswith("/wifi/control/next"))
        or (request.method == "POST" and request.url.path.endswith("/wifi/control/ack"))
    )
    navigation_ingest = request.method == "POST" and request.url.path.endswith("/navigation")
    canoe_agent = request.method == "POST" and (
        request.url.path.endswith("/body/canoe-attack/next")
        or request.url.path.endswith("/body/canoe-attack/ack")
        or request.url.path.endswith("/body/canoe-attack/frame")
    )
    if (
        DASHBOARD_ACCESS_TOKEN
        and not public_path
        and not domain_ingest
        and not body_inspector_ingest
        and not bluetooth_ingest
        and not bluetooth_control_poll
        and not bluetooth_local_ipc
        and not wifi_ingest
        and not wifi_edge_control
        and not navigation_ingest
        and not canoe_agent
    ):
        query_token = request.query_params.get("access_token", "")
        if token_matches(query_token, DASHBOARD_ACCESS_TOKEN):
            response = RedirectResponse(url="/", status_code=303)
            forwarded_proto = request.headers.get("x-forwarded-proto", request.url.scheme)
            response.set_cookie(
                "vcl_access",
                DASHBOARD_ACCESS_TOKEN,
                max_age=43200,
                httponly=True,
                secure=forwarded_proto == "https",
                samesite="strict",
            )
            return response
        if not token_matches(request.cookies.get("vcl_access", ""), DASHBOARD_ACCESS_TOKEN):
            return HTMLResponse(login_page(), status_code=401)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path != "/webscan":
        response.headers["X-Frame-Options"] = "DENY"
    # 高德 JS API 的域名白名单校验需要跨域请求携带当前站点来源。
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Cache-Control"] = "no-store"
    return response


# Added after the HTTP security middleware so port filtering runs first.
app.add_middleware(TunnelRouteGate)


@app.get("/")
async def dashboard():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/public/live/VHC-001")
async def public_vhc001_live():
    """Token-free, video-only viewer for the explicitly published vehicle."""
    html = (STATIC_DIR / "public_vhc001.html").read_text(encoding="utf-8")
    return HTMLResponse(html.replace('"__VIDEO_WS_BASE__"', json.dumps(VIDEO_PUBLIC_WS_URL)))


@app.get("/healthz")
async def healthz():
    return {
        "status": "ok",
        "time_ms": now_ms(),
        "vehicles": len(registry.vehicles),
        "hmi_comparison": comparison_runtime_snapshot(),
    }


@app.get("/readyz")
async def readyz():
    if not STATIC_DIR.exists():
        return JSONResponse(
            {"status": "not_ready", "hmi_comparison": comparison_runtime_snapshot()},
            status_code=503,
        )
    comparison = comparison_runtime_snapshot()
    return {
        "status": "ready" if comparison["status"] == "ready" else "degraded",
        "hmi_comparison": comparison,
    }


@app.get("/api/cockpit/comparison/status")
async def cockpit_comparison_status():
    return comparison_runtime_snapshot()


@app.get("/api/cockpit/videos")
async def cockpit_video_catalog():
    """List selectable real-car videos without exposing arbitrary files."""

    videos = []
    for path in _media_files(COCKPIT_VIDEO_DIR, COCKPIT_VIDEO_EXTENSIONS):
        stat = path.stat()
        videos.append({
            "name": path.name,
            "size_bytes": int(stat.st_size),
            "modified_at_ms": int(stat.st_mtime * 1000),
            "url": "/api/cockpit/videos/{}".format(quote(path.name)),
        })
    return {"videos": videos, "count": len(videos)}


@app.get("/api/cockpit/videos/{file_name}")
async def cockpit_video_file(file_name: str):
    path = _safe_media_file(
        COCKPIT_VIDEO_DIR, unquote(file_name), COCKPIT_VIDEO_EXTENSIONS
    )
    media_type = {
        ".mp4": "video/mp4",
        ".m4v": "video/mp4",
        ".webm": "video/webm",
        ".mov": "video/quicktime",
    }.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(str(path), media_type=media_type)


@app.get("/api/cockpit/expected/{file_name}")
async def cockpit_expected_image(file_name: str):
    path = _safe_media_file(
        COCKPIT_EXPECTED_IMAGE_DIR,
        unquote(file_name),
        COCKPIT_EXPECTED_IMAGE_EXTENSIONS,
    )
    media_type = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
        ".bmp": "image/bmp",
    }.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(str(path), media_type=media_type)


@app.get("/api/cockpit/can-flow/catalog")
async def cockpit_can_flow_catalog():
    """Discover BLF files and return cockpit function-level CAN mappings."""

    try:
        return await asyncio.to_thread(CAN_LOG_SERVICE.catalog)
    except (CanLogDependencyError, CanLogError) as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except Exception as exc:
        LOGGER.exception("cockpit_can_flow_catalog_failure")
        raise HTTPException(status_code=500, detail="无法扫描实车 CAN 日志") from exc


@app.get("/api/cockpit/can-flow/replay")
async def cockpit_can_flow_replay(log_id: str, feature_id: str, limit: int = 4000):
    """Return a bounded replay containing only frames related to one function."""

    if limit > CAN_FLOW_MAX_REPLAY_FRAMES:
        raise HTTPException(
            status_code=400,
            detail="limit 不能超过 {}".format(CAN_FLOW_MAX_REPLAY_FRAMES),
        )
    try:
        replay = await asyncio.to_thread(
            CAN_LOG_SERVICE.replay, log_id, feature_id, limit
        )
    except CanLogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except CanLogValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except (CanLogDependencyError, CanLogError) as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except Exception as exc:
        LOGGER.exception(
            "cockpit_can_flow_replay_failure log_id=%s feature_id=%s",
            log_id,
            feature_id,
        )
        raise HTTPException(status_code=500, detail="无法生成 CAN 日志回放") from exc

    frames = replay.get("frames") or []
    replay["duration_ms"] = int(frames[-1].get("offset_ms", 0)) if frames else 0
    replay["matched_frame_count"] = int(replay.get("matched_frames", 0))
    replay["sampled_frame_count"] = int(replay.get("returned_frames", len(frames)))
    replay["message_ids"] = sorted(
        {frame.get("can_id") for frame in frames if frame.get("can_id")},
        key=lambda value: int(value[2:], 16),
    )
    replay["message_count"] = len(replay["message_ids"])
    return replay


@app.get("/api/config/map")
async def map_config():
    return {
        "provider": "amap",
        "enabled": bool(AMAP_JS_KEY),
        "key": AMAP_JS_KEY,
        "security_js_code": AMAP_SECURITY_JS_CODE if not AMAP_SERVICE_HOST else "",
        "service_host": AMAP_SERVICE_HOST,
    }


@app.get("/api/video-ticket")
async def video_ticket(vehicle_id: str = "VHC-001", camera_id: str = "camera-001"):
    vehicle_id = normalize_vehicle_id(vehicle_id)
    camera_id = normalize_camera_id(camera_id)
    return {
        "ticket": create_video_ticket(vehicle_id, camera_id),
        "ws_base": VIDEO_PUBLIC_WS_URL,
        "expires_in_seconds": 60,
    }


@app.get("/api/vehicles")
async def vehicles():
    values = [state.snapshot() for state in registry.vehicles.values()]
    if not values:
        values = [registry.get("VHC-001").snapshot()]
    return {"vehicles": values, "server_time_ms": now_ms()}


@app.get("/api/vehicles/{vehicle_id}/metrics")
async def vehicle_metrics(vehicle_id: str):
    return registry.get(vehicle_id).snapshot()


@app.get("/api/vehicles/{vehicle_id}/history")
async def vehicle_history(vehicle_id: str):
    return {"vehicle_id": vehicle_id, "samples": list(registry.get(vehicle_id).history)}


@app.post("/api/vehicles/{vehicle_id}/cockpit/compare")
async def compare_cockpit_images(vehicle_id: str, request: Request):
    """Compare a local reference image with a captured or uploaded HMI frame."""

    state = registry.get(vehicle_id)
    maximum_json_bytes = ((MAX_COMPARISON_IMAGE_BYTES + 2) // 3) * 4 + 65536
    try:
        content_length = int(request.headers.get("content-length", "0"))
    except ValueError:
        content_length = 0
    if content_length > maximum_json_bytes:
        raise HTTPException(status_code=413, detail="comparison payload is too large")
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="invalid JSON payload")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="comparison payload must be an object")

    expected_path, expected_image = resolve_reference_image(payload.get("expected_image"))
    actual_image = decode_comparison_image(payload.get("actual_image"))
    try:
        compare_function = _HMI_COMPARE_FUNCTION or initialize_hmi_comparison()
        if compare_function is None:
            raise RuntimeError(HMI_COMPARISON_RUNTIME["error"] or "图像比对算法未就绪")
        result = await asyncio.to_thread(compare_function, expected_image, actual_image)
    except HTTPException:
        raise
    except (RuntimeError, ImportError) as error:
        LOGGER.error("hmi_comparison_unavailable error=%s", error)
        raise HTTPException(status_code=503, detail=str(error))
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    except Exception as error:
        LOGGER.exception("hmi_comparison_failure vehicle_id=%s", state.vehicle_id)
        raise HTTPException(status_code=500, detail="图像比对失败：{}".format(error))

    alignment = result.alignment
    return {
        "vehicle_id": state.vehicle_id,
        "case_id": str(payload.get("case_id", ""))[:80],
        "step_index": payload.get("step_index"),
        "algorithm": "hmi_comparison.compare_frames",
        "status": result.status,
        "passed": bool(result.passed),
        "similarity": round(float(result.similarity), 4),
        "ms_ssim": round(float(result.structural_similarity), 4),
        "color_similarity": round(float(result.color_similarity), 4),
        "difference_ratio": round(float(result.difference_ratio), 4),
        "valid_ratio": round(float(result.valid_ratio), 4),
        "mean_delta_e": round(float(result.mean_delta_e), 4),
        "p95_delta_e": round(float(result.p95_delta_e), 4),
        "alignment": {
            "success": bool(alignment.success),
            "status": alignment.status,
            "method": alignment.method,
            "confidence": round(float(alignment.confidence), 4),
        },
        "difference_boxes": [list(map(int, box)) for box in result.boxes],
        "critical_failures": list(result.critical_failures),
        "annotated_actual": encode_comparison_preview(result.annotated),
        "expected": {
            "src": public_reference_image_url(expected_path),
            "width": int(expected_image.shape[1]),
            "height": int(expected_image.shape[0]),
        },
        "actual": {
            "width": int(actual_image.shape[1]),
            "height": int(actual_image.shape[0]),
        },
    }


@app.post("/api/vehicles/{vehicle_id}/body/blf")
async def analyze_body_blf(vehicle_id: str, request: Request):
    normalize_vehicle_id(vehicle_id)
    if request.headers.get("content-type", "").split(";")[0] != "application/octet-stream":
        raise HTTPException(status_code=415, detail="请上传 BLF 文件")
    declared = request.headers.get("content-length")
    if declared and int(declared) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="BLF 文件超过 64 MB")
    data = await request.body()
    if not data.startswith(b"LOGG"):
        raise HTTPException(status_code=400, detail="不是有效的 BLF 文件")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="BLF 文件超过 64 MB")
    try:
        return summarize_blf(io.BytesIO(data))
    except Exception as exc:
        raise HTTPException(status_code=400, detail="BLF 解析失败：{}".format(exc)) from exc


@app.get("/api/vehicles/{vehicle_id}/body/edge-monitor")
async def body_edge_monitor_state(vehicle_id: str):
    return edge_monitor_for(normalize_vehicle_id(vehicle_id)).snapshot()


@app.post("/api/vehicles/{vehicle_id}/body/edge-monitor")
async def body_edge_monitor_ingest(vehicle_id: str, request: Request):
    vehicle_id = normalize_vehicle_id(vehicle_id)
    if bearer_token(request.headers) != INGEST_TOKEN:
        raise HTTPException(status_code=401, detail="invalid ingest token")
    payload = await request.json()
    frames = payload.get("frames") if isinstance(payload, dict) else None
    if not isinstance(frames, list) or len(frames) > 256:
        raise HTTPException(status_code=400, detail="invalid inspector frame batch")
    try:
        for frame in frames:
            if not isinstance(frame, dict) or int(frame.get("can_id", -1)) not in (0x1D1, 0x228):
                raise ValueError("invalid CAN ID")
            if len(bytes.fromhex(str(frame.get("data_hex", "")))) != 8:
                raise ValueError("invalid CAN data")
            if not isinstance(frame.get("received_at_ms"), (int, float)):
                raise ValueError("invalid receive timestamp")
        return edge_monitor_for(vehicle_id).ingest(frames)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/vehicles/{vehicle_id}/body/vector-monitor")
async def body_vector_monitor_state(vehicle_id: str):
    normalize_vehicle_id(vehicle_id)
    return vector_monitor.snapshot()


@app.post("/api/vehicles/{vehicle_id}/body/vector-monitor")
async def body_vector_monitor_control(vehicle_id: str, request: Request):
    normalize_vehicle_id(vehicle_id)
    payload = await request.json()
    if payload.get("action") == "stop":
        return vector_monitor.stop()
    if payload.get("action") != "start":
        raise HTTPException(status_code=400, detail="未知的监听操作")
    try:
        channel = int(payload.get("channel", 0))
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="无效的 Vector 通道")
    if not 0 <= channel <= 31:
        raise HTTPException(status_code=400, detail="Vector 通道须为 0 至 31")
    return vector_monitor.start(channel)


@app.get("/api/vehicles/{vehicle_id}/body/history")
async def body_history(vehicle_id: str, limit: int = 100):
    vehicle_id = normalize_vehicle_id(vehicle_id)
    limit = max(1, min(80, int(limit)))
    records = []
    for frame in list(registry.get(vehicle_id).body_frame_history)[:limit]:
        records.append({
            "sequence": frame["sequence"],
            "can_id": frame["can_id"],
            "dlc": frame["dlc"],
            "data_hex": frame["data_hex"],
            "signals": dict(frame.get("signal_changes", {})),
            "captured_at_ms": frame["vehicle_time_ms"],
            "received_at_ms": frame["cloud_receive_time_ms"],
            "valid": bool(frame.get("valid", True)),
            "invalid_reason": frame.get("invalid_reason", ""),
            "device_id": frame.get("device_id", ""),
            "interface_path": frame.get("interface_path", ""),
            "source": frame.get("source", ""),
            "is_test": bool(frame.get("test", False)),
            "is_intrusion": bool(frame.get("is_intrusion", False)),
            "intrusion_type": frame.get("intrusion_type", ""),
            "intrusion_reason": frame.get("intrusion_reason", ""),
        })
    return {"vehicle_id": vehicle_id, "count": len(records), "frames": records}


@app.post("/api/vehicles/{vehicle_id}/navigation")
async def update_navigation(vehicle_id: str, request: Request):
    if bearer_token(request.headers) != INGEST_TOKEN:
        raise HTTPException(status_code=401, detail="invalid ingest token")
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="invalid JSON payload")
    state = registry.get(vehicle_id)
    state.record_navigation(
        payload,
        payload.get("edge_session_id"),
        payload.get("edge_session_started_at_ms", 0),
    )
    return {"accepted": True, "vehicle_id": state.vehicle_id, "navigation": state.navigation}


@app.post("/api/vehicles/{vehicle_id}/domains/{domain}")
async def update_domain(vehicle_id: str, domain: str, request: Request):
    if bearer_token(request.headers) != INGEST_TOKEN:
        raise HTTPException(status_code=401, detail="invalid ingest token")
    state = registry.get(vehicle_id)
    domain = domain.lower()[:32]
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="invalid JSON payload")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="domain payload must be an object")
    if domain == "body":
        body, frames = record_body_update(state, payload)
        return {
            "accepted": True, "vehicle_id": state.vehicle_id, "domain": domain,
            "body": body, "frames": frames,
        }
    state.domains[domain] = dict(payload, updated_at_ms=now_ms(), status=payload.get("status", "active"))
    return {"accepted": True, "vehicle_id": state.vehicle_id, "domain": domain}


@app.post("/api/vehicles/{vehicle_id}/body/event")
@app.post("/api/vehicles/{vehicle_id}/body/test")
async def trigger_body_event(vehicle_id: str, request: Request):
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    action = str(payload.get("action", "door_fl"))
    if action not in BODY_TEST_ACTIONS:
        raise HTTPException(status_code=400, detail="unsupported body event action")
    state = registry.get(vehicle_id)
    state.body_snapshot()
    canoe_command = state.body_canoe_attack_command
    if canoe_command and canoe_command.get("active"):
        raise HTTPException(status_code=409, detail="CANoe attack is active")
    command = queue_body_event_command(state, action)
    return {
        "accepted": True, "vehicle_id": state.vehicle_id, "action": action,
        "label": command["label"], "value": command["target"],
        "command": command, "body": state.body_snapshot(), "frames": [],
    }


@app.post("/api/vehicles/{vehicle_id}/body/canoe-attack")
async def trigger_body_canoe_attack(vehicle_id: str, request: Request):
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    attack_type = str(payload.get("attack", "door_fl_tamper")).strip().lower()
    if attack_type != "door_fl_tamper":
        raise HTTPException(status_code=400, detail="only door_fl_tamper is supported")
    attack_label = str(
        payload.get("attack_type") or BODY_CANOE_DEFAULT_ATTACK_TYPE
    ).strip()
    if attack_label not in BODY_CANOE_ATTACK_TYPES:
        raise HTTPException(status_code=400, detail="unsupported CAN attack type")
    state = registry.get(vehicle_id)
    current_body = state.body_snapshot()
    current = state.body_canoe_attack_command
    if current and current.get("active"):
        raise HTTPException(status_code=409, detail="a CANoe attack command is already active")
    event_command = state.body_event_command
    if event_command and event_command.get("status") in {"pending", "executing"}:
        raise HTTPException(status_code=409, detail="a body event command is already active")
    agent_launch = {
        "enabled": CANOE_AGENT_AUTOSTART_ON_ATTACK,
        "started": False,
        "already_running": bool(current_body.get("canoe_agent_online")),
    }
    if CANOE_AGENT_AUTOSTART_ON_ATTACK and not current_body.get("canoe_agent_online"):
        try:
            agent_launch.update(ensure_canoe_agent_started())
        except Exception as exc:
            LOGGER.exception("canoe_agent_autostart_failure")
            raise HTTPException(
                status_code=503,
                detail="CANoe代理自动启动失败：{}".format(exc),
            )
    state.body_canoe_attack_sequence = (state.body_canoe_attack_sequence + 1) & 0x7FFFFFFF
    if state.body_canoe_attack_sequence == 0:
        state.body_canoe_attack_sequence = 1
    state.body_canoe_attack_command = {
        "sequence": state.body_canoe_attack_sequence,
        "attack": attack_type,
        "attack_type": attack_label,
        "can_id": "0x211",
        "status": "queued",
        "requested_at_ms": now_ms(),
        "acknowledged_at_ms": None,
        "detected_at_ms": None,
        "completed_at_ms": None,
        "restore_due_at_ms": None,
        "detected_frame": None,
        "error": "",
        "baseline_hex": None,
        "baseline_received_at_ms": None,
    }
    return {
        "accepted": True,
        "vehicle_id": state.vehicle_id,
        "agent_launch": agent_launch,
        "command": dict(state.body_canoe_attack_command),
        "body": state.body_snapshot(),
    }


@app.post("/api/vehicles/{vehicle_id}/body/canoe-attack/frame")
async def ingest_body_canoe_attack_frame(vehicle_id: str, request: Request):
    """Compare two CAN1 readbacks from one isolated CANoe 0x211 request."""
    if bearer_token(request.headers) != INGEST_TOKEN:
        raise HTTPException(status_code=401, detail="invalid ingest token")
    payload = await request.json()
    frames = payload.get("frames") if isinstance(payload, dict) else None
    if not isinstance(frames, list) or len(frames) > 128:
        raise HTTPException(status_code=400, detail="invalid 0x211 frame batch")
    state = registry.get(vehicle_id)
    command = state.body_canoe_attack_command
    for frame in frames:
        try:
            if not isinstance(frame, dict) or int(frame.get("can_id", -1)) != 0x211:
                raise ValueError("invalid CAN ID")
            data = bytes.fromhex(str(frame.get("data_hex", "")))
            if len(data) != 8:
                raise ValueError("0x211 must have DLC 8")
            received_at_ms = int(frame.get("received_at_ms"))
        except (ValueError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not command or command.get("status") not in {"queued", "injecting"}:
            continue
        if received_at_ms < int(command.get("requested_at_ms") or 0):
            continue
        if command.get("baseline_hex") is None:
            command["baseline_hex"] = data.hex(" ").upper()
            command["baseline_received_at_ms"] = received_at_ms
            continue
        baseline = bytes.fromhex(command["baseline_hex"])
        changed = [i for i in range(8) if baseline[i] != data[i]]
        if len(changed) != 1 or changed[0] not in {1, 2, 3}:
            continue
        byte_index = changed[0]
        mask = baseline[byte_index] ^ data[byte_index]
        if byte_index == 1 and mask != 0x02:
            continue
        if byte_index == 3 and mask not in {0x01, 0x02}:
            continue
        if byte_index in {1, 2}:
            changed_functions = ["动力总成真实轮端扭矩"]
        elif mask == 0x01:
            changed_functions = ["ESP扭矩请求激活"]
        else:
            changed_functions = ["动力总成扭矩失效"]
        command["status"] = "detected"
        command["detected_at_ms"] = now_ms()
        command["completed_at_ms"] = command["detected_at_ms"]
        command["restore_due_at_ms"] = command["detected_at_ms"] + 1000
        command["error"] = ""
        command["detected_frame"] = {
            "can_id": "0x211",
            "attack_type": command["attack_type"],
            "baseline_hex": command["baseline_hex"],
            "data_hex": data.hex(" ").upper(),
            "changed_bytes": changed,
            "changed_functions": changed_functions,
            "anomaly_location": "Byte {} · Bit {}".format(
                byte_index, byte_index * 8 + mask.bit_length() - 1),
            "reason": "CAN1 回传的 0x211 与同次攻击基线帧相比，{}发生变化".format(
                "、".join(changed_functions)),
            "source": "CANoe CAN1 → S32K344 CAN1 接收 → Jetson → 云端",
        }
    return {"accepted": True, "command": dict(command) if command else None}


@app.post("/api/vehicles/{vehicle_id}/body/canoe-attack/next")
async def next_body_canoe_attack(vehicle_id: str, request: Request):
    if bearer_token(request.headers) != INGEST_TOKEN:
        raise HTTPException(status_code=401, detail="invalid ingest token")
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    try:
        last_sequence = max(0, int(payload.get("last_sequence", 0)))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="last_sequence must be an integer")
    state = registry.get(vehicle_id)
    state.body_canoe_agent_last_seen_ms = now_ms()
    state.body_snapshot()
    command = state.body_canoe_attack_command
    pending = bool(
        command
        and command.get("status") == "queued"
        and int(command.get("sequence") or 0) != last_sequence
    )
    return {
        "accepted": True,
        "vehicle_id": state.vehicle_id,
        "pending": pending,
        "command": dict(command) if pending else None,
    }


@app.post("/api/vehicles/{vehicle_id}/body/canoe-attack/ack")
async def acknowledge_body_canoe_attack(vehicle_id: str, request: Request):
    if bearer_token(request.headers) != INGEST_TOKEN:
        raise HTTPException(status_code=401, detail="invalid ingest token")
    try:
        payload = await request.json()
        sequence = int(payload.get("sequence", 0))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="sequence must be an integer")
    agent_status = str(payload.get("status", "")).strip().lower()
    if agent_status not in {"injecting", "failed"}:
        raise HTTPException(status_code=400, detail="status must be injecting or failed")
    state = registry.get(vehicle_id)
    state.body_canoe_agent_last_seen_ms = now_ms()
    command = state.body_canoe_attack_command
    if not command or sequence != int(command.get("sequence") or 0):
        raise HTTPException(status_code=409, detail="attack sequence does not match")
    if command.get("status") == "detected":
        return {"accepted": True, "command": dict(command)}
    if agent_status == "injecting":
        command["status"] = "injecting"
        command["acknowledged_at_ms"] = now_ms()
        command["restore_due_at_ms"] = command["acknowledged_at_ms"] + 5000
        command["active"] = True
        command["error"] = ""
    else:
        command["status"] = "timeout"
        command["completed_at_ms"] = now_ms()
        command["error"] = str(payload.get("error") or "CANoe代理启动注入失败")[:240]
    return {"accepted": True, "command": dict(command)}


@app.post("/api/vehicles/{vehicle_id}/body/transmission")
async def set_body_transmission(vehicle_id: str, request: Request):
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    action = str(payload.get("action", "")).strip().lower()
    if action not in {"start", "stop"}:
        raise HTTPException(status_code=400, detail="action must be start or stop")
    state = registry.get(vehicle_id)
    state.body_control_sequence = (state.body_control_sequence + 1) & 0xFFFFFFFF
    if state.body_control_sequence == 0:
        state.body_control_sequence = 1
    state.body_control = {
        "sequence": state.body_control_sequence,
        "action": action,
        "desired_state": "running" if action == "start" else "stopped",
        "status": "queued",
        "requested_at_ms": now_ms(),
        "dispatched_at_ms": None,
        "acknowledged_at_ms": None,
        "completed_at_ms": None,
        "actual_state": None,
        "error": "",
    }
    return {
        "accepted": True,
        "vehicle_id": state.vehicle_id,
        "control": dict(state.body_control),
        "body": state.body_snapshot(),
    }


@app.post("/api/vehicles/{vehicle_id}/domains/body/control")
async def poll_body_transmission(vehicle_id: str, request: Request):
    if bearer_token(request.headers) != INGEST_TOKEN:
        raise HTTPException(status_code=401, detail="invalid ingest token")
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    state = registry.get(vehicle_id)
    try:
        last_sequence = max(0, int(payload.get("last_sequence", 0)))
        dispatched_sequence = max(0, int(payload.get("dispatched_sequence", 0)))
        last_event_sequence = max(0, int(payload.get("last_event_sequence", 0)))
        dispatched_event_sequence = max(0, int(payload.get("dispatched_event_sequence", 0)))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="command sequences must be integers")
    state.body_snapshot()
    if (
        dispatched_sequence == state.body_control["sequence"]
        and dispatched_sequence > 0
        and state.body_control["status"] == "queued"
    ):
        state.body_control["status"] = "delivering"
        state.body_control["dispatched_at_ms"] = now_ms()
    command = dict(state.body_control)
    event_command = state.body_event_command
    if event_command and dispatched_event_sequence == event_command["sequence"]:
        if event_command["status"] == "pending":
            event_command["status"] = "executing"
            event_command["dispatched_at_ms"] = now_ms()
    return {
        "accepted": True,
        "vehicle_id": state.vehicle_id,
        "pending": command["status"] in {"queued", "delivering"},
        "command": command,
        "event_pending": bool(
            event_command
            and event_command["status"] in {"pending", "executing"}
        ),
        "event_command": dict(event_command) if event_command else None,
    }


def bluetooth_abnormal_reason(payload, text, parsed=None):
    """Return a displayable reason when a Bluetooth packet is marked abnormal."""
    truthy = {"1", "true", "yes", "on", "abnormal", "anomaly", "alert", "error", "fault"}
    for container in (payload, payload.get("parsed"), parsed):
        if not isinstance(container, dict):
            continue
        for key in ("abnormal", "is_abnormal", "anomaly", "alarm", "alert"):
            value = container.get(key)
            if value is True or (value is not None and str(value).strip().lower() in truthy):
                return "设备显式异常标记"
        for key in ("type", "status", "state", "level", "event"):
            value = str(container.get(key, "")).strip().lower()
            if value in {
                "abnormal", "anomaly", "alert", "error", "fault", "attack",
                "invalid", "warning", "critical",
            }:
                return "设备状态：{}".format(value.upper())

    message = str(text).strip()
    if any(keyword in message for keyword in ("异常", "告警", "故障", "攻击")):
        return "报文包含中文异常标识"
    marker = re.search(
        r"(?:^|[^A-Z0-9])"
        r"(?<!NOT_)(?<!NO_)"
        r"(ABNORMAL(?:_FRAME)?|ANOMALY|ALERT|FAULT|ATTACK|INVALID|WARN(?:ING)?|ERR(?:OR)?(?:_FRAME)?)"
        r"(?!\s*[:=]\s*(?:0|FALSE|NO|OFF)(?:$|[^A-Z0-9]))"
        r"(?:$|[^A-Z0-9])",
        message.upper(),
    )
    return "报文异常标识：{}".format(marker.group(1)) if marker else None


def bluetooth_number(value, minimum, maximum):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number < minimum or number > maximum:
        return None
    return int(number) if number.is_integer() else round(number, 2)


def bluetooth_text_number(text, field_names, minimum, maximum):
    pattern = r"(?:^|[;,\s])(?:{})\s*[=:]\s*(-?\d+(?:\.\d+)?)".format(
        "|".join(field_names)
    )
    match = re.search(pattern, str(text), re.IGNORECASE)
    return bluetooth_number(match.group(1), minimum, maximum) if match else None


def normalize_s32_bluetooth_text(text):
    """Strip transport-only timing metadata from an S32 telemetry frame."""
    compact_match = S32_COMPACT_TIME_PATTERN.fullmatch(text)
    if compact_match:
        tick = 0
        for character in compact_match.group(2):
            tick = (tick << 6) | S32_COMPACT_TIME_ALPHABET.index(character)
        return compact_match.group(1), None, tick, True

    timestamp_match = S32_SOURCE_TIME_PATTERN.search(text)
    if timestamp_match:
        clean_text = S32_SOURCE_TIME_PATTERN.sub("", text).strip(";")
        return clean_text, int(timestamp_match.group(1)), None, True

    short_abnormal_match = S32_SHORT_ABNORMAL_PATTERN.fullmatch(text)
    if short_abnormal_match:
        clean_text = "S32K344_ABNORMAL_{:04d};TYPE=BLE_ATTACK;LEVEL=HIGH".format(
            int(short_abnormal_match.group(1))
        )
        return clean_text, None, None, True
    return text, None, None, False


def is_valid_s32_bluetooth_text(text):
    return bool(S32_NORMAL_PATTERN.fullmatch(text) or S32_ABNORMAL_PATTERN.fullmatch(text))


def record_bluetooth_packet(state, payload, is_test=False):
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="bluetooth payload must be an object")

    text = payload.get("text", payload.get("data", ""))
    if isinstance(text, (dict, list)):
        parsed = text
        text = json.dumps(text, ensure_ascii=False, separators=(",", ":"))
    else:
        parsed = payload.get("parsed") if isinstance(payload.get("parsed"), dict) else None
        text = str(text)
    source = str(payload.get("source", "BLE-UDP"))[:80]
    text, embedded_source_time_ms, embedded_source_tick_ms, timing_removed = (
        normalize_s32_bluetooth_text(text)
    )
    if source.startswith(("S32K344-ETH@", "BLE-GATEWAY@")) and not is_valid_s32_bluetooth_text(text):
        raise HTTPException(status_code=422, detail="incomplete S32K344 bluetooth frame")
    encoded = text.encode("utf-8")
    if len(encoded) > MAX_BLUETOOTH_TEXT_BYTES:
        raise HTTPException(status_code=413, detail="bluetooth payload is too large")

    hex_text = "" if timing_removed else str(payload.get("hex", "")).strip().lower()
    if not hex_text:
        hex_text = " ".join("{:02x}".format(value) for value in encoded)
    hex_text = " ".join(hex_text.split())[: MAX_BLUETOOTH_TEXT_BYTES * 3]

    state.bluetooth_sequence += 1
    state.bluetooth_last_seen_ms = now_ms()
    abnormal_reason = bluetooth_abnormal_reason(payload, text, parsed)
    rssi = bluetooth_number(payload.get("rssi"), -127, 20)
    if rssi is None:
        rssi = bluetooth_text_number(text, ("RSSI",), -127, 20)
    source_time_ms = bluetooth_number(
        payload.get("source_time_ms", embedded_source_time_ms), 1, 9999999999999
    )
    source_tick_ms = bluetooth_number(
        payload.get("source_tick_ms", embedded_source_tick_ms), 0, (1 << 18) - 1
    )
    udp_received_at_ms = bluetooth_number(payload.get("udp_received_at_ms"), 1, 9999999999999)
    sync_rtt_ms = bluetooth_number(payload.get("sync_rtt_ms"), 0, 500)
    clock_offset_ms = bluetooth_number(payload.get("clock_offset_ms"), -1e15, 1e15)
    sync_id = bluetooth_number(payload.get("sync_id"), 1, (1 << 32) - 1)
    sender_sequence = bluetooth_number(payload.get("sender_sequence"), 0, (1 << 32) - 1)
    source_tick_us = bluetooth_number(payload.get("source_tick_us"), 1, (1 << 64) - 1)
    cloud_clock_offset_ms = bluetooth_number(
        payload.get("cloud_clock_offset_ms"), -1000000, 1000000
    )
    cloud_clock_rtt_ms = bluetooth_number(payload.get("cloud_clock_rtt_ms"), 0, 100)
    cloud_clock_age_ms = bluetooth_number(payload.get("cloud_clock_age_ms"), 0, 30000)
    clock_unsynced = True
    latency_ms = None
    latency_quality = "awaiting_sync"
    latency_reason = "awaiting_sync"
    is_synthetic = bool(is_test or payload.get("test"))
    mapped = (
        not is_synthetic and source.startswith("S32K344-ETH@") and
        payload.get("latency_quality") == "synced" and
        all(value is not None for value in (
            source_time_ms, udp_received_at_ms, sync_rtt_ms, clock_offset_ms,
            sync_id, sender_sequence, source_tick_us
        ))
    )
    if mapped:
        source_to_jetson_ms = udp_received_at_ms - source_time_ms
        cloud_clock_valid = all(value is not None for value in (
            cloud_clock_offset_ms, cloud_clock_rtt_ms, cloud_clock_age_ms
        ))
        # Both sender timestamps are in Jetson's clock domain. Convert them to
        # the cloud clock domain using a fresh, independent /healthz probe.
        jetson_to_cloud_ms = (
            state.bluetooth_last_seen_ms - udp_received_at_ms - cloud_clock_offset_ms
            if cloud_clock_valid else None
        )
        elapsed_ms = (
            state.bluetooth_last_seen_ms - source_time_ms - cloud_clock_offset_ms
            if cloud_clock_valid else None
        )
        if (0 <= source_to_jetson_ms <= 60000 and
                cloud_clock_valid and 0 <= jetson_to_cloud_ms <= 60000 and
                0 <= elapsed_ms <= 60000):
            latency_ms = round(elapsed_ms, 2)
            latency_quality = "synced"
            latency_reason = None
            clock_unsynced = False
        else:
            latency_quality = "invalid_time"
            latency_reason = (
                "awaiting_cloud_clock" if not cloud_clock_valid
                else "cloud_clock_skew_or_upload_delay"
                if 0 <= source_to_jetson_ms <= 60000
                else "edge_clock_mapping_invalid"
            )
    else:
        source_to_jetson_ms = None
        jetson_to_cloud_ms = None

    record = {
        "sequence": state.bluetooth_sequence,
        "received_at_ms": state.bluetooth_last_seen_ms,
        "source_time_ms": source_time_ms,
        "source_tick_ms": source_tick_ms,
        # Frame identity is valid even when the clock mapping is unavailable.
        "source_tick_us": source_tick_us,
        "sender_sequence": sender_sequence,
        "sync_id": sync_id,
        "sync_rtt_ms": sync_rtt_ms if mapped else None,
        "clock_offset_ms": clock_offset_ms if mapped else None,
        "cloud_clock_offset_ms": cloud_clock_offset_ms if mapped else None,
        "cloud_clock_rtt_ms": cloud_clock_rtt_ms if mapped else None,
        "cloud_clock_age_ms": cloud_clock_age_ms if mapped else None,
        "udp_received_at_ms": udp_received_at_ms if mapped else None,
        "source_to_jetson_ms": (
            round(source_to_jetson_ms, 2)
            if mapped and 0 <= source_to_jetson_ms <= 60000 else None
        ),
        "jetson_to_cloud_ms": round(jetson_to_cloud_ms, 2) if latency_ms is not None else None,
        "latency_ms": latency_ms,
        "latency_quality": latency_quality,
        "latency_reason": latency_reason,
        "clock_unsynced": clock_unsynced,
        "source": source,
        "direction": "RX",
        "text": text,
        "hex": hex_text,
        "byte_count": len(encoded) if timing_removed else int(payload.get("byte_count", len(encoded))),
        "rssi": rssi,
        "parsed": parsed,
        "test": is_synthetic,
        "abnormal": bool(abnormal_reason),
        "abnormal_reason": abnormal_reason,
        "abnormal_duplicate": False,
    }
    if abnormal_reason:
        fingerprint = ((source, sender_sequence, source_tick_us)
                       if sender_sequence is not None and source_tick_us is not None
                       else (source, hex_text or text.strip().lower()))
        if fingerprint in state.bluetooth_abnormal_fingerprints:
            record["abnormal_duplicate"] = True
        else:
            if len(state.bluetooth_abnormal_fingerprint_order) >= 512:
                oldest = state.bluetooth_abnormal_fingerprint_order.popleft()
                state.bluetooth_abnormal_fingerprints.discard(oldest)
            state.bluetooth_abnormal_fingerprint_order.append(fingerprint)
            state.bluetooth_abnormal_fingerprints.add(fingerprint)
            state.bluetooth_abnormal_count += 1
            state.bluetooth_latest_abnormal = record
            state.bluetooth_abnormal_history.appendleft(record)
    else:
        state.bluetooth_latest = record
        state.bluetooth_history.appendleft(record)
    state.bluetooth_traffic_history.appendleft(record)
    return record


@app.post("/api/vehicles/{vehicle_id}/bluetooth/timing")
async def register_bluetooth_send_time(vehicle_id: str, request: Request):
    raise HTTPException(status_code=410, detail="Bluetooth timing bypass has been retired")


@app.post("/api/vehicles/{vehicle_id}/bluetooth")
async def ingest_bluetooth(vehicle_id: str, request: Request):
    if not token_matches(bearer_token(request.headers), INGEST_TOKEN):
        raise HTTPException(status_code=401, detail="invalid ingest token")
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="invalid JSON payload")
    state = registry.get(vehicle_id)
    record = record_bluetooth_packet(state, payload)
    return {"accepted": True, "vehicle_id": state.vehicle_id, "bluetooth": record}


@app.post("/api/vehicles/{vehicle_id}/bluetooth/test")
async def test_bluetooth(vehicle_id: str, abnormal: bool = False):
    state = registry.get(vehicle_id)
    temperature = round(random.uniform(18.0, 36.0), 1)
    humidity = random.randint(35, 85)
    battery = random.randint(45, 100)
    rssi = random.randint(-88, -38)
    text = (
        "TYPE=ABNORMAL;CODE=0xE1;TEMP={:.1f};SEQ={}".format(
            temperature, state.bluetooth_sequence + 1
        )
        if abnormal
        else "TEMP={:.1f};HUM={};BAT={};SEQ={}".format(
            temperature, humidity, battery, state.bluetooth_sequence + 1
        )
    )
    record = record_bluetooth_packet(
        state,
        {
            "text": text,
            "source_time_ms": now_ms() - random.randint(8, 80),
            "source": "云端随机测试",
            "rssi": rssi,
            "parsed": {
                "temperature_c": temperature,
                "humidity_percent": humidity,
                "battery_percent": battery,
                "status": "abnormal" if abnormal else "normal",
            },
            "test": True,
        },
        is_test=True,
    )
    return {"accepted": True, "vehicle_id": state.vehicle_id, "bluetooth": record}


@app.post("/api/vehicles/{vehicle_id}/bluetooth/control")
async def queue_bluetooth_control(vehicle_id: str, request: Request):
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="invalid JSON payload")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="control payload must be an object")
    command = str(payload.get("command", "")).strip().lower()
    if command not in {"on", "off", "message"}:
        raise HTTPException(status_code=400, detail="command must be on, off or message")
    message_text = None
    if command == "message":
        message_text = payload.get("text")
        if not isinstance(message_text, str) or not message_text or any(
                character in "\r\n\x00" for character in message_text) or len(message_text.encode("utf-8")) > MAX_MESSAGE_BYTES:
            raise HTTPException(status_code=400, detail="message must be 1-64 UTF-8 bytes on one line")
    state = registry.get(vehicle_id)
    state.expire_bluetooth_control()
    if command == "message" and state.bluetooth_control_mode != "hardware":
        raise HTTPException(status_code=409, detail="downlink messages require hardware control mode")
    if (state.bluetooth_control_mode == "local_sender" and
            (not state.bluetooth_control_last_seen_ms or
             now_ms() - state.bluetooth_control_last_seen_ms >=
             BLUETOOTH_CONTROL_OFFLINE_AFTER_SECONDS * 1000)):
        raise HTTPException(status_code=503, detail="笔记本发送程序未连接")
    if state.bluetooth_control_pending:
        previous = state.bluetooth_control_pending
        if command == "message" or previous["command"] == "message":
            raise HTTPException(status_code=409, detail="another bluetooth command is pending")
        state.bluetooth_control_last_ack = {
            "id": previous["id"], "command": previous["command"],
            "status": "superseded", "message": "已被新命令替代",
            "acknowledged_at_ms": now_ms(),
        }
    state.bluetooth_control_sequence += 1
    created_at_ms = now_ms()
    state.bluetooth_control_pending = {
        "id": state.bluetooth_control_sequence,
        "command": command,
        "nonce": secrets.token_hex(8).upper(),
        "created_at_ms": created_at_ms,
        "expires_at_ms": created_at_ms + int(BLUETOOTH_CONTROL_EXPIRY_SECONDS * 1000),
        "status": "queued",
    }
    if message_text is not None:
        state.bluetooth_control_pending["text"] = message_text
    return {"accepted": True, "vehicle_id": state.vehicle_id, "control": state.bluetooth_control_snapshot()}


@app.post("/api/vehicles/{vehicle_id}/bluetooth/local/status")
async def report_local_bluetooth_status(vehicle_id: str, request: Request):
    require_local_bluetooth_sender(request)
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="invalid JSON payload")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="status payload must be an object")
    session = str(payload.get("session", ""))
    desired = str(payload.get("state", "")).lower()
    try:
        revision = int(payload.get("revision"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="invalid revision")
    if not re.fullmatch(r"[0-9a-f]{32}", session) or desired not in {"on", "off"} or revision < 0:
        raise HTTPException(status_code=400, detail="invalid sender status")
    state = registry.get(vehicle_id)
    if state.bluetooth_control_mode != "local_sender":
        raise HTTPException(status_code=409, detail="local sender mode is disabled")
    seen = state.bluetooth_control_last_seen_ms
    if (state.bluetooth_local_session not in {None, session} and seen and
            now_ms() - seen < BLUETOOTH_CONTROL_OFFLINE_AFTER_SECONDS * 1000):
        raise HTTPException(status_code=409, detail="another local sender is active")
    if state.bluetooth_local_session != session:
        state.bluetooth_local_session = session
        state.bluetooth_local_revision = -1
    state.bluetooth_control_last_seen_ms = now_ms()
    state.bluetooth_local_ble_connected = payload.get("ble_connected") is True
    if revision > state.bluetooth_local_revision:
        state.bluetooth_local_revision = revision
        if payload.get("source") == "cmd":
            state.bluetooth_control_state = desired
            state.bluetooth_control_pending = None
            state.bluetooth_control_last_ack = {
                "id": None, "command": desired, "status": "applied",
                "message": "笔记本 CMD 已{}发送".format("打开" if desired == "on" else "关闭"),
                "source": "cmd", "acknowledged_at_ms": now_ms(),
            }
        elif not state.bluetooth_control_pending:
            state.bluetooth_control_state = desired
    return {"accepted": True, "control": state.bluetooth_control_snapshot()}


@app.get("/api/vehicles/{vehicle_id}/bluetooth/local/next")
async def next_local_bluetooth_control(vehicle_id: str, request: Request):
    require_local_bluetooth_sender(request)
    state = registry.get(vehicle_id)
    if (state.bluetooth_control_mode != "local_sender" or
            request.query_params.get("session") != state.bluetooth_local_session or
            not state.bluetooth_local_session):
        raise HTTPException(status_code=409, detail="local sender is not registered")
    state.bluetooth_control_last_seen_ms = now_ms()
    state.expire_bluetooth_control()
    return {"vehicle_id": state.vehicle_id, "command": state.bluetooth_control_pending}


@app.post("/api/vehicles/{vehicle_id}/bluetooth/local/ack")
async def acknowledge_local_bluetooth_control(vehicle_id: str, request: Request):
    require_local_bluetooth_sender(request)
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="invalid JSON payload")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="ack payload must be an object")
    state = registry.get(vehicle_id)
    if (state.bluetooth_control_mode != "local_sender" or
            payload.get("session") != state.bluetooth_local_session or
            not state.bluetooth_local_session):
        raise HTTPException(status_code=409, detail="local sender is not registered")
    state.expire_bluetooth_control()
    pending = state.bluetooth_control_pending
    try:
        command_id = int(payload.get("id"))
        revision = int(payload.get("revision"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="invalid command id or revision")
    if (not pending or command_id != pending["id"] or
            str(payload.get("nonce", "")).upper() != pending["nonce"] or
            str(payload.get("state", "")).lower() != pending["command"]):
        raise HTTPException(status_code=409, detail="command no longer matches")
    if revision < state.bluetooth_local_revision:
        raise HTTPException(status_code=409, detail="stale sender state")
    state.bluetooth_local_revision = revision
    state.bluetooth_control_last_seen_ms = now_ms()
    state.bluetooth_control_state = pending["command"]
    state.bluetooth_control_last_ack = {
        "id": command_id, "command": pending["command"], "status": "applied",
        "message": "笔记本发送进程已执行", "source": "local_sender",
        "acknowledged_at_ms": now_ms(),
    }
    state.bluetooth_control_pending = None
    return {"accepted": True, "control": state.bluetooth_control_snapshot()}


@app.get("/api/vehicles/{vehicle_id}/bluetooth/control/next")
async def next_bluetooth_control(vehicle_id: str, request: Request):
    if not token_matches(bearer_token(request.headers), INGEST_TOKEN):
        raise HTTPException(status_code=401, detail="invalid ingest token")
    state = registry.get(vehicle_id)
    if state.bluetooth_control_mode == "local_sender":
        return {"vehicle_id": state.vehicle_id, "server_time_ms": now_ms(), "command": None}
    state.bluetooth_control_last_seen_ms = now_ms()
    state.expire_bluetooth_control()
    return {"vehicle_id": state.vehicle_id, "server_time_ms": now_ms(), "command": state.bluetooth_control_pending}


@app.post("/api/vehicles/{vehicle_id}/bluetooth/control/ack")
async def acknowledge_bluetooth_control(vehicle_id: str, request: Request):
    if not token_matches(bearer_token(request.headers), INGEST_TOKEN):
        raise HTTPException(status_code=401, detail="invalid ingest token")
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="invalid JSON payload")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="ack payload must be an object")
    state = registry.get(vehicle_id)
    if state.bluetooth_control_mode == "local_sender":
        raise HTTPException(status_code=409, detail="蓝牙控制由本机发送程序处理")
    state.bluetooth_control_last_seen_ms = now_ms()
    state.expire_bluetooth_control()
    pending = state.bluetooth_control_pending
    try:
        command_id = int(payload.get("id"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="invalid command id")
    if not pending or command_id != pending.get("id"):
        raise HTTPException(status_code=409, detail="command is no longer pending")
    nonce = str(payload.get("nonce", "")).upper()
    if nonce != pending["nonce"]:
        raise HTTPException(status_code=409, detail="command nonce mismatch")
    status = str(payload.get("status", "error")).strip().lower()
    if status not in {"delivering", "applied", "error", "expired"}:
        raise HTTPException(status_code=400, detail="invalid control status")
    if status == "delivering":
        pending["status"] = "delivering"
        return {"accepted": True, "vehicle_id": state.vehicle_id,
                "control": state.bluetooth_control_snapshot()}
    raw_device_ack = str(payload.get("device_ack", ""))
    device_ack = None
    if raw_device_ack:
        try:
            device_ack = (parse_bluetooth_message_ack(raw_device_ack)
                          if pending["command"] == "message" else parse_bluetooth_device_ack(raw_device_ack))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="invalid device ACK: {}".format(exc))
        if (device_ack["id"] != command_id or device_ack["nonce"] != nonce
                or device_ack["status"] != status
                or (status == "applied" and device_ack["state"] != pending["command"])):
            raise HTTPException(status_code=409, detail="device ACK does not match pending command")
    if status == "applied" and device_ack is None:
        raise HTTPException(status_code=400, detail="applied requires device ACK")
    ack = {
        "id": command_id,
        "command": pending["command"],
        "status": status,
        "message": str(payload.get("message", ""))[:200],
        "device_ack": raw_device_ack or None,
        "device_ack_at_ms": payload.get("device_ack_at_ms") if device_ack else None,
        "acknowledged_at_ms": now_ms(),
    }
    state.bluetooth_control_last_ack = ack
    state.bluetooth_control_pending = None
    if status == "applied":
        if pending["command"] == "message":
            text = pending["text"]
            encoded = text.encode("utf-8")
            state.bluetooth_traffic_history.appendleft({
                "sequence": "TX-{}".format(command_id),
                "received_at_ms": ack["acknowledged_at_ms"],
                "source": "云端→笔记本", "direction": "TX", "text": text,
                "hex": " ".join("{:02x}".format(value) for value in encoded),
                "byte_count": len(encoded), "command_id": command_id,
            })
        else:
            state.bluetooth_control_state = pending["command"]
    return {"accepted": True, "vehicle_id": state.vehicle_id, "control": state.bluetooth_control_snapshot()}


def record_wifi_packet(state, payload, is_test=False):
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="wifi payload must be an object")

    text = payload.get("text", payload.get("data", ""))
    if isinstance(text, (dict, list)):
        parsed = text
        text = json.dumps(text, ensure_ascii=False, separators=(",", ":"))
    else:
        parsed = payload.get("parsed") if isinstance(payload.get("parsed"), dict) else None
        text = str(text)
    encoded = text.encode("utf-8")
    if len(encoded) > MAX_WIFI_TEXT_BYTES:
        raise HTTPException(status_code=413, detail="wifi payload is too large")

    hex_text = str(payload.get("hex", "")).strip().lower()
    if not hex_text:
        hex_text = " ".join("{:02x}".format(value) for value in encoded)
    hex_text = " ".join(hex_text.split())[: MAX_WIFI_TEXT_BYTES * 3]

    state.wifi_sequence += 1
    state.wifi_last_seen_ms = now_ms()
    charge = parse_charging_packet(text)
    ids_result = detect_wifi_intrusion(state, charge, state.wifi_last_seen_ms)
    sender_time_ms = payload.get("sender_time_ms")
    if sender_time_ms is None and charge is not None:
        sender_time_ms = charge.get("sender_time_ms")
    try:
        sender_time_ms = int(sender_time_ms) if sender_time_ms is not None else None
    except (TypeError, ValueError):
        sender_time_ms = None
    try:
        udp_received_at_ms = int(payload.get("udp_received_at_ms"))
    except (TypeError, ValueError):
        udp_received_at_ms = None
    rate_result = detect_wifi_rate(state, charge, udp_received_at_ms or state.wifi_last_seen_ms, state.wifi_last_seen_ms)
    if rate_result and ids_result["verdict"] != "anomaly":
        ids_result = rate_result
    sender_to_edge_latency_ms = (
        max(0, udp_received_at_ms - sender_time_ms)
        if sender_time_ms is not None and udp_received_at_ms is not None
        else None
    )
    edge_to_cloud_latency_ms = (
        max(0, state.wifi_last_seen_ms - udp_received_at_ms)
        if udp_received_at_ms is not None
        else None
    )
    record = {
        "sequence": state.wifi_sequence,
        "received_at_ms": state.wifi_last_seen_ms,
        "source_time_ms": payload.get("source_time_ms"),
        "udp_received_at_ms": udp_received_at_ms,
        "sender_time_ms": sender_time_ms,
        "sender_to_edge_latency_ms": sender_to_edge_latency_ms,
        "edge_to_cloud_latency_ms": edge_to_cloud_latency_ms,
        "e2e_latency_ms": max(0, state.wifi_last_seen_ms - sender_time_ms)
        if sender_time_ms is not None else None,
        "latency_estimated": sender_time_ms is not None,
        "latency_source": "computer_b_ts" if sender_time_ms is not None else "unavailable",
        "source": str(payload.get("source", "WIFI-UDP"))[:80],
        "text": text,
        "hex": hex_text,
        "byte_count": int(payload.get("byte_count", len(encoded))),
        "rssi": payload.get("rssi"),
        "parsed": parsed,
        "parsed_charge": charge,
        "ids_verdict": ids_result["verdict"],
        "ids_rule": ids_result["rule"],
        "ids_alert": ids_result["alert"],
        "test": bool(is_test or payload.get("test")),
    }
    state.wifi_latest = record
    state.wifi_history.appendleft(record)
    if charge is not None:
        state.wifi_charge_count += 1
        state.wifi_charge_history.appendleft(record)
    return record


@app.post("/api/vehicles/{vehicle_id}/wifi")
async def ingest_wifi(vehicle_id: str, request: Request):
    if not token_matches(bearer_token(request.headers), INGEST_TOKEN):
        raise HTTPException(status_code=401, detail="invalid ingest token")
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="invalid JSON payload")
    state = registry.get(vehicle_id)
    record = record_wifi_packet(state, payload)
    return {"accepted": True, "vehicle_id": state.vehicle_id, "wifi": record}


async def read_wifi_control_json(request):
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="invalid JSON payload")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="control payload must be an object")
    return payload


@app.post("/api/vehicles/{vehicle_id}/wifi/control")
async def queue_wifi_control(vehicle_id: str, request: Request):
    payload = await read_wifi_control_json(request)
    control = registry.get(vehicle_id).wifi_control
    try:
        result = control.queue(str(payload.get("command", "")).lower())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except ConnectionError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return {"accepted": True, "control": result}


@app.get("/api/vehicles/{vehicle_id}/wifi/control/next")
async def next_wifi_control(vehicle_id: str, request: Request):
    if not token_matches(bearer_token(request.headers), INGEST_TOKEN):
        raise HTTPException(status_code=401, detail="invalid ingest token")
    control = registry.get(vehicle_id).wifi_control
    return {"command": control.poll(), "server_time_ms": now_ms()}


@app.post("/api/vehicles/{vehicle_id}/wifi/control/ack")
async def acknowledge_wifi_control(vehicle_id: str, request: Request):
    if not token_matches(bearer_token(request.headers), INGEST_TOKEN):
        raise HTTPException(status_code=401, detail="invalid ingest token")
    payload = await read_wifi_control_json(request)
    try:
        result = registry.get(vehicle_id).wifi_control.acknowledge(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return {"accepted": True, "control": result}


@app.post("/api/vehicles/{vehicle_id}/wifi/test")
async def test_wifi(vehicle_id: str):
    state = registry.get(vehicle_id)
    rssi = random.randint(-86, -35)
    channel = random.choice([1, 6, 11])
    tx_kbps = random.randint(120, 2400)
    text = "SSID=VCL-TEST;RSSI={};CH={};TX={}Kbps;SEQ={}".format(
        rssi, channel, tx_kbps, state.wifi_sequence + 1
    )
    record = record_wifi_packet(
        state,
        {
            "text": text,
            "source": "云端随机测试",
            "rssi": rssi,
            "parsed": {
                "ssid": "VCL-TEST",
                "channel": channel,
                "tx_kbps": tx_kbps,
            },
            "test": True,
        },
        is_test=True,
    )
    return {"accepted": True, "vehicle_id": state.vehicle_id, "wifi": record}


@app.websocket("/ws/ingest-fmp4/{vehicle_id}")
async def ingest_fmp4(websocket: WebSocket, vehicle_id: str):
    """Receive already-compressed H.264/H.265 fragmented MP4 from a vehicle."""
    token = (
        websocket.headers.get("x-vehicle-token", "")
        or bearer_token(websocket.headers)
        or websocket.query_params.get("token", "")
    )
    if token != INGEST_TOKEN:
        await websocket.close(code=4401, reason="invalid ingest token")
        return

    try:
        camera_id = normalize_camera_id(websocket.query_params.get("camera_id", "camera-001"))
    except HTTPException:
        await websocket.close(code=4400, reason="invalid camera id")
        return
    state = registry.get_camera(vehicle_id, camera_id)
    await websocket.accept()
    previous = state.fmp4_ingest_websocket
    if previous is not None and previous.client_state == WebSocketState.CONNECTED:
        try:
            await previous.close(code=4001, reason="superseded by a newer fMP4 connection")
        except RuntimeError:
            pass
    try:
        await asyncio.wait_for(state.fmp4_ingest_lock.acquire(), timeout=8.0)
    except asyncio.TimeoutError:
        await websocket.close(code=4409, reason="previous fMP4 connection did not close")
        return

    state.fmp4_ingest_websocket = websocket
    state.fmp4_connected = True
    state.fmp4_init = None
    state.fmp4_fragments.clear()
    state.received_frames = 0
    state.cloud_dropped_frames = 0
    state.last_sequence = None
    state.metrics.update({
        "status": "online", "transport": "WebSocket / fMP4",
        "codec": "H.264/H.265", "stream_mode": "fmp4",
    })
    LOGGER.info("h264_vehicle_connected vehicle_id=%s", state.vehicle_id)
    try:
        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                break
            packet = message.get("bytes")
            text = message.get("text")
            if packet is not None:
                await handle_fmp4(state, packet)
            elif text is not None:
                handle_fmp4_telemetry(state, text)
    except WebSocketDisconnect:
        pass
    except Exception:
        LOGGER.exception("h264_ingest_failure vehicle_id=%s", state.vehicle_id)
    finally:
        if state.fmp4_ingest_websocket is websocket:
            state.fmp4_ingest_websocket = None
            state.fmp4_connected = False
            if not state.connected:
                state.metrics["status"] = "offline"
            async with state.fmp4_condition:
                state.fmp4_condition.notify_all()
            LOGGER.warning("h264_vehicle_disconnected vehicle_id=%s", state.vehicle_id)
        state.fmp4_ingest_lock.release()


async def handle_fmp4(state, packet):
    if len(packet) > MAX_FRAME_BYTES or len(packet) <= FMP4_HEADER_SIZE:
        state.invalid_frames += 1
        return
    try:
        metadata = unpack_fmp4(packet)
    except ValueError:
        state.invalid_frames += 1
        return
    if metadata["kind"] == FMP4_KIND_INIT:
        state.fmp4_init = bytes(packet)
        state.fmp4_fragments.clear()
        async with state.fmp4_condition:
            state.fmp4_condition.notify_all()
        return

    sequence = metadata["sequence"]
    frames_per_segment = max(1, int(round(
        float(state.metrics.get("encoded_fps") or 15)
        * float(state.metrics.get("segment_seconds") or 0.5)
    )))
    if state.last_sequence is not None:
        delta = (sequence - state.last_sequence) & 0xFFFFFFFF
        if 1 < delta < 0x80000000:
            state.cloud_dropped_frames += (delta - 1) * frames_per_segment
    state.last_sequence = sequence
    state.sequence = sequence
    state.fmp4_fragments.append((sequence, bytes(packet)))
    state.last_seen_monotonic = time.monotonic()
    state.last_seen_ms = now_ms()
    state.received_frames += frames_per_segment
    state.metrics.update({
        "status": "online", "sequence": sequence,
        "segment_bytes": len(metadata["payload"]),
        "frame_bytes": round(len(metadata["payload"]) / frames_per_segment),
        "ingest_latency_ms": max(0, state.last_seen_ms - metadata["created_at_ms"]),
        "transport": state.metrics.get("transport") or "WebSocket / fMP4",
    })
    async with state.fmp4_condition:
        state.fmp4_condition.notify_all()


def handle_fmp4_telemetry(state, text):
    try:
        payload = json.loads(text)
    except (TypeError, ValueError):
        state.invalid_frames += 1
        return
    if not isinstance(payload, dict) or payload.get("type") != "fmp4_telemetry":
        return
    session_id = payload.get("edge_session_id")
    session_started_at_ms = payload.get("edge_session_started_at_ms", 0)
    state.begin_navigation_session(session_id, session_started_at_ms)
    safe_keys = {
        "transport", "codec", "encoder", "pipeline", "width", "height", "encoded_fps", "fps",
        "bitrate_kbps", "upload_kbps", "sent_fragments", "segment_seconds",
        "queue_dropped_fragments", "queue_seconds", "source_status",
        "capture_reconnects", "agent_reconnects",
    }
    state.metrics.update({key: payload[key] for key in safe_keys if key in payload})
    dropped_fragments = int(state.metrics.get("queue_dropped_fragments") or 0)
    frames_per_segment = max(1, int(round(
        float(state.metrics.get("encoded_fps") or 15)
        * float(state.metrics.get("segment_seconds") or 0.5)
    )))
    state.metrics["queue_dropped_frames"] = dropped_fragments * frames_per_segment
    state.metrics["stream_mode"] = "fmp4"
    navigation = payload.get("navigation")
    if isinstance(navigation, dict):
        try:
            state.record_navigation(navigation, session_id, session_started_at_ms)
        except HTTPException:
            state.invalid_frames += 1
    state.history.append({
        "time_ms": now_ms(), "fps": state.metrics.get("fps", 0),
        "upload_kbps": state.metrics.get("upload_kbps", 0),
        "ingest_latency_ms": state.metrics.get("ingest_latency_ms", 0),
    })


@app.websocket("/ws/ingest/{vehicle_id}")
async def ingest(websocket: WebSocket, vehicle_id: str):
    # 部分公网隧道会占用或移除 Authorization，因此车端优先使用专用请求头。
    token = (
        websocket.headers.get("x-vehicle-token", "")
        or bearer_token(websocket.headers)
        or websocket.query_params.get("token", "")
    )
    if token != INGEST_TOKEN:
        await websocket.close(code=4401, reason="invalid ingest token")
        return

    state = registry.get(vehicle_id)
    await websocket.accept()
    previous = state.ingest_websocket
    if previous is not None and previous.client_state == WebSocketState.CONNECTED:
        LOGGER.warning("vehicle_connection_takeover vehicle_id=%s", state.vehicle_id)
        try:
            await previous.close(code=4001, reason="superseded by a newer vehicle connection")
        except RuntimeError:
            pass
    try:
        await asyncio.wait_for(state.ingest_lock.acquire(), timeout=8.0)
    except asyncio.TimeoutError:
        await websocket.close(code=4409, reason="previous vehicle connection did not close")
        return
    state.ingest_websocket = websocket
    try:
        # 新连接代表一个新的车端上传会话，清理上一会话的序号与丢帧统计。
        # 否则进程重启后的序号归零和旧累计值会让前端持续显示历史故障。
        state.last_sequence = None
        state.frame_buffer.clear()
        state.cloud_dropped_frames = 0
        state.invalid_frames = 0
        state.received_frames = 0
        state.frame_arrivals.clear()
        state.connected = True
        state.source_address = websocket.client.host if websocket.client else None
        LOGGER.info("vehicle_connected vehicle_id=%s source=%s", state.vehicle_id, state.source_address)
        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                break
            data = message.get("bytes")
            text = message.get("text")
            if data is not None:
                await handle_frame(state, data)
            elif text is not None:
                handle_telemetry(state, text)
    except WebSocketDisconnect:
        pass
    except Exception:
        LOGGER.exception("ingest_failure vehicle_id=%s", state.vehicle_id)
    finally:
        if state.ingest_websocket is websocket:
            state.ingest_websocket = None
            state.connected = False
            state.metrics["status"] = "offline"
            async with state.condition:
                state.condition.notify_all()
            LOGGER.warning("vehicle_disconnected vehicle_id=%s", state.vehicle_id)
        state.ingest_lock.release()


async def handle_frame(state, packet):
    if len(packet) > MAX_FRAME_BYTES or len(packet) <= HEADER_SIZE:
        state.invalid_frames += 1
        return
    try:
        metadata = unpack_frame(packet)
    except ValueError:
        state.invalid_frames += 1
        return

    sequence = metadata["sequence"]
    if state.last_sequence is not None:
        delta = (sequence - state.last_sequence) & 0xFFFFFFFF
        if 1 < delta < 0x80000000:
            state.cloud_dropped_frames += delta - 1
    state.last_sequence = sequence
    state.sequence = sequence
    state.frame = bytes(packet)
    state.frame_buffer.append((sequence, state.frame))
    state.received_frames += 1
    state.last_seen_monotonic = time.monotonic()
    state.frame_arrivals.append(state.last_seen_monotonic)
    while state.frame_arrivals and state.last_seen_monotonic - state.frame_arrivals[0] > 2.0:
        state.frame_arrivals.popleft()
    if len(state.frame_arrivals) >= 2:
        arrival_span = state.frame_arrivals[-1] - state.frame_arrivals[0]
        cloud_fps = (len(state.frame_arrivals) - 1) / max(0.001, arrival_span)
    else:
        cloud_fps = 0.0
    state.last_seen_ms = now_ms()
    state.metrics.update(
        {
            "status": "online",
            "sequence": sequence,
            "width": metadata["width"],
            "height": metadata["height"],
            "jpeg_quality": metadata["quality"],
            "frame_bytes": len(metadata["jpeg"]),
            "fps": round(cloud_fps, 1),
            "ingest_latency_ms": max(0, state.last_seen_ms - metadata["captured_at_ms"]),
        }
    )
    async with state.condition:
        state.condition.notify_all()


def handle_telemetry(state, text):
    try:
        payload = json.loads(text)
    except (TypeError, ValueError):
        state.invalid_frames += 1
        return
    if not isinstance(payload, dict) or payload.get("type") != "telemetry":
        return
    safe = {
        key: value
        for key, value in payload.items()
        if key not in {"domains", "navigation", "type", "fps"}
    }
    if "fps" in payload:
        safe["agent_fps"] = payload["fps"]
    state.metrics.update(safe)
    navigation = payload.get("navigation")
    if isinstance(navigation, dict):
        try:
            state.record_navigation(
                navigation,
                payload.get("edge_session_id"),
                payload.get("edge_session_started_at_ms", 0),
            )
        except HTTPException:
            state.invalid_frames += 1
    domains = payload.get("domains")
    if isinstance(domains, dict):
        for name, values in domains.items():
            if isinstance(values, dict):
                state.domains[str(name)[:32]] = values
    sample = {
        "time_ms": now_ms(),
        "fps": state.metrics.get("fps", 0),
        "upload_kbps": state.metrics.get("upload_kbps", 0),
        "ingest_latency_ms": state.metrics.get("ingest_latency_ms", 0),
    }
    state.history.append(sample)


async def wait_for_viewer_disconnect(websocket: WebSocket):
    """Consume the ASGI disconnect event for send-only viewer sockets."""
    try:
        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                return
    except (WebSocketDisconnect, RuntimeError):
        return


async def stop_disconnect_watcher(task):
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    except Exception:
        pass


async def relay_fmp4(websocket: WebSocket, vehicle_id: str):
    """Relay compressed fMP4 without decoding or re-encoding it in the cloud."""
    try:
        camera_id = normalize_camera_id(websocket.query_params.get("camera_id", "camera-001"))
    except HTTPException:
        await websocket.close(code=4400, reason="invalid camera id")
        return
    state = registry.get_camera(vehicle_id, camera_id)
    await websocket.accept()
    state.viewer_count += 1
    disconnect_task = asyncio.create_task(wait_for_viewer_disconnect(websocket))
    last_init = None
    last_sequence = None
    try:
        while True:
            if disconnect_task.done():
                break
            init_packet = state.fmp4_init
            fragments = list(state.fmp4_fragments)
            if init_packet is None or not fragments:
                async with state.fmp4_condition:
                    try:
                        await asyncio.wait_for(state.fmp4_condition.wait(), timeout=1.0)
                    except asyncio.TimeoutError:
                        pass
                continue
            if init_packet is not last_init:
                await asyncio.wait_for(websocket.send_bytes(init_packet), timeout=5.0)
                last_init = init_packet
                last_sequence = None
            if last_sequence is None:
                # A passthrough fragment isn't guaranteed to begin with an IDR
                # unless the camera GOP exactly matches the mux fragment size.
                # Replay only the short cloud window so MSE sees the preceding
                # keyframe; the browser then seeks near the buffered live edge.
                sequence, packet = fragments[0]
            else:
                cursor = next((index for index, item in enumerate(fragments) if item[0] == last_sequence), None)
                if cursor is None:
                    # The viewer fell farther behind than the bounded cloud FIFO.
                    # Restart from the short window's oldest fragment so the
                    # decoder receives a keyframe before seeking to the live edge.
                    sequence, packet = fragments[0]
                elif cursor + 1 < len(fragments):
                    sequence, packet = fragments[cursor + 1]
                else:
                    async with state.fmp4_condition:
                        try:
                            await asyncio.wait_for(state.fmp4_condition.wait(), timeout=1.0)
                        except asyncio.TimeoutError:
                            pass
                    continue
            if disconnect_task.done():
                break
            await asyncio.wait_for(websocket.send_bytes(packet), timeout=5.0)
            last_sequence = sequence
    except Exception:
        pass
    finally:
        await stop_disconnect_watcher(disconnect_task)
        state.viewer_count = max(0, state.viewer_count - 1)


@app.websocket("/ws/live-fmp4/{vehicle_id}")
async def live_fmp4(websocket: WebSocket, vehicle_id: str):
    camera_id = websocket.query_params.get("camera_id", "camera-001")
    if DASHBOARD_ACCESS_TOKEN and not (
        token_matches(websocket.cookies.get("vcl_access", ""), DASHBOARD_ACCESS_TOKEN)
        or valid_video_ticket(websocket.query_params.get("ticket", ""), vehicle_id, camera_id)
    ):
        await websocket.close(code=4401, reason="video ticket required")
        return
    await relay_fmp4(websocket, vehicle_id)


@app.websocket("/ws/public/live-fmp4/VHC-001")
async def public_vhc001_fmp4(websocket: WebSocket):
    """Unauthenticated video-only relay; does not expose metrics or controls."""
    await relay_fmp4(websocket, "VHC-001")


@app.websocket("/ws/live/{vehicle_id}")
async def live(websocket: WebSocket, vehicle_id: str):
    camera_id = websocket.query_params.get("camera_id", "camera-001")
    if DASHBOARD_ACCESS_TOKEN and not (
        token_matches(websocket.cookies.get("vcl_access", ""), DASHBOARD_ACCESS_TOKEN)
        or valid_video_ticket(websocket.query_params.get("ticket", ""), vehicle_id, camera_id)
    ):
        await websocket.close(code=4401, reason="video ticket required")
        return
    state = registry.get(vehicle_id)
    await websocket.accept()
    state.viewer_count += 1
    disconnect_task = asyncio.create_task(wait_for_viewer_disconnect(websocket))
    last_sequence = None
    playback_started = False
    next_send_at = asyncio.get_event_loop().time()
    try:
        while True:
            if disconnect_task.done():
                break
            frames = list(state.frame_buffer)
            if not frames:
                await asyncio.sleep(0.03)
                continue
            encoded_fps = float(state.metrics.get("encoded_fps") or state.metrics.get("agent_fps") or 15)
            playback_fps = max(10.0, min(20.0, encoded_fps))
            prebuffer_frames = max(5, int(round(playback_fps)))
            if not playback_started:
                if len(frames) < prebuffer_frames and state.connected:
                    await asyncio.sleep(0.03)
                    continue
                sequence, frame = frames[max(0, len(frames) - prebuffer_frames)]
                playback_started = True
            else:
                cursor = next(
                    (index for index, (sequence, _) in enumerate(frames) if sequence == last_sequence),
                    None,
                )
                if cursor is None:
                    sequence, frame = frames[max(0, len(frames) - prebuffer_frames)]
                elif cursor + 1 >= len(frames):
                    await asyncio.sleep(0.01)
                    continue
                else:
                    sequence, frame = frames[cursor + 1]
                    latest_age = unpack_frame(frames[-1][1])["captured_at_ms"] - unpack_frame(frame)["captured_at_ms"]
                    if latest_age > 18000:
                        sequence, frame = frames[max(0, len(frames) - prebuffer_frames)]
            await asyncio.wait_for(websocket.send_bytes(frame), timeout=5.0)
            last_sequence = sequence
            next_send_at = max(next_send_at + 1.0 / playback_fps, asyncio.get_event_loop().time())
            await asyncio.sleep(max(0.0, next_send_at - asyncio.get_event_loop().time()))
    except Exception:
        pass
    finally:
        await stop_disconnect_watcher(disconnect_task)
        state.viewer_count = max(0, state.viewer_count - 1)


@app.websocket("/ws/metrics/{vehicle_id}")
async def metrics_socket(websocket: WebSocket, vehicle_id: str):
    if DASHBOARD_ACCESS_TOKEN and not token_matches(
        websocket.cookies.get("vcl_access", ""), DASHBOARD_ACCESS_TOKEN
    ):
        await websocket.close(code=4401, reason="dashboard authentication required")
        return
    try:
        camera_id = normalize_camera_id(websocket.query_params.get("camera_id", "camera-001"))
    except HTTPException:
        await websocket.close(code=4400, reason="invalid camera id")
        return
    state = registry.get(vehicle_id)
    await websocket.accept()
    disconnect_task = asyncio.create_task(wait_for_viewer_disconnect(websocket))
    include_navigation_history = True
    sent_navigation_session_id = None
    try:
        while not disconnect_task.done():
            if state.navigation_session_id != sent_navigation_session_id:
                include_navigation_history = True
            await asyncio.wait_for(
                websocket.send_json(camera_metrics_snapshot(
                    vehicle_id, camera_id, include_navigation_history
                )),
                timeout=5.0,
            )
            sent_navigation_session_id = state.navigation_session_id
            include_navigation_history = False
            await asyncio.sleep(1)
    except Exception:
        pass
    finally:
        await stop_disconnect_watcher(disconnect_task)


def main():
    parser = argparse.ArgumentParser(description="Vehicle video and data cloud relay")
    parser.add_argument("--host", default=os.getenv("CLOUD_HOST", "0.0.0.0"))
    args = parser.parse_args()
    if DATA_LOCAL_PORT == VIDEO_LOCAL_PORT:
        parser.error("data and video ports must differ")
    if INGEST_TOKEN == "change-me-in-production":
        LOGGER.warning("using_default_ingest_token set VEHICLE_INGEST_TOKEN before deployment")
    import uvicorn

    with ExitStack() as listeners:
        sockets = [
            listeners.enter_context(socket.create_server((args.host, port), backlog=2048))
            for port in (DATA_LOCAL_PORT, VIDEO_LOCAL_PORT)
        ]
        config = uvicorn.Config(app, host=args.host, port=DATA_LOCAL_PORT)
        uvicorn.Server(config).run(sockets=sockets)

if __name__ == "__main__":
    main()
