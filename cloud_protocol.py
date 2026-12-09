"""Backend-side decoding and encoding of the vehicle control wire formats.

Keep this module independent of Jetson runtime files so the cloud backend can
be deployed without the edge-agent directory.
"""

import binascii
import re


MAX_BLUETOOTH_FRAME_BYTES = 256
MAX_MESSAGE_BYTES = 64
_NONCE_PATTERN = re.compile(r"[0-9A-F]{16}")


def _bluetooth_fields(frame, kind, count):
    if isinstance(frame, bytes):
        frame = frame.decode("ascii")
    if not isinstance(frame, str) or not frame.endswith("#"):
        raise ValueError("incomplete control frame")
    if len(frame.encode("ascii")) > MAX_BLUETOOTH_FRAME_BYTES:
        raise ValueError("control frame too large")
    fields = frame[:-1].split("|")
    if len(fields) != count or fields[0] != kind or fields[1] != "1":
        raise ValueError("unsupported control frame")
    if not re.fullmatch(r"[0-9A-F]{4}", fields[-1]):
        raise ValueError("invalid CRC field")
    body = "|".join(fields[:-1]).encode("ascii")
    if binascii.crc_hqx(body, 0xFFFF) != int(fields[-1], 16):
        raise ValueError("control CRC mismatch")
    return fields


def parse_bluetooth_ack(frame):
    fields = _bluetooth_fields(frame, "BTACK", 7)
    if not fields[2].isdigit() or int(fields[2]) < 1:
        raise ValueError("invalid ACK id")
    if fields[3] not in {"APPLIED", "ERROR"} or fields[4] not in {"ON", "OFF"}:
        raise ValueError("invalid ACK status")
    if not _NONCE_PATTERN.fullmatch(fields[5]):
        raise ValueError("invalid ACK nonce")
    return {"id": int(fields[2]), "status": fields[3].lower(),
            "state": fields[4].lower(), "nonce": fields[5]}


def parse_bluetooth_message_ack(frame):
    fields = _bluetooth_fields(frame, "BTMSGACK", 6)
    if not fields[2].isdigit() or int(fields[2]) < 1 or fields[3] != "RECEIVED":
        raise ValueError("invalid message ACK")
    if not _NONCE_PATTERN.fullmatch(fields[4]):
        raise ValueError("invalid message ACK nonce")
    return {"id": int(fields[2]), "status": "applied",
            "state": "message", "nonce": fields[4]}


_WIFI_ACTIONS = {"PAUSE", "RESUME", "STATUS", "SOC", "FLOOD", "STOP"}
_WIFI_ID = r"[A-Za-z0-9_-]{1,40}"
_WIFI_COMMAND = re.compile(
    r"CTRL,ID=(" + _WIFI_ID + r"),ACTION=([A-Z]+),SEQ=(\d{1,16}),EXP=(\d{1,16})"
)
_WIFI_ACK = re.compile(
    r"ACK,ID=(" + _WIFI_ID +
    r"),ACTION=([A-Z]+),STATUS=(OK|STALE|EXPIRED),STATE=(RUNNING|PAUSED),MODE=(NONE|SOC|FLOOD),LAST=(\d{1,16})"
)


def _parse_wifi_command(text):
    match = _WIFI_COMMAND.fullmatch(str(text).strip())
    if not match or match[2] not in _WIFI_ACTIONS:
        return None
    return {"id": match[1], "command": match[2].lower(),
            "order": int(match[3]), "expires_at_ms": int(match[4])}


def parse_wifi_ack(text):
    match = _WIFI_ACK.fullmatch(str(text).strip())
    if not match or match[2] not in _WIFI_ACTIONS:
        return None
    return {"id": match[1], "command": match[2].lower(),
            "status": match[3].lower(), "state": match[4].lower(),
            "mode": match[5].lower(), "last_order": int(match[6])}


def encode_wifi_command(command):
    text = "CTRL,ID={},ACTION={},SEQ={},EXP={}".format(
        command["id"], command["command"].upper(), command["order"],
        command["expires_at_ms"]
    )
    if not _parse_wifi_command(text) or len(text) + 1 >= 128:
        raise ValueError("invalid/oversized B command")
    return (text + "\n").encode("ascii")
