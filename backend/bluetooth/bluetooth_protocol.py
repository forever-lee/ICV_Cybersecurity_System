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
