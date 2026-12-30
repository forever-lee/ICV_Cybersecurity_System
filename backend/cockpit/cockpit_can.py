"""Per-vehicle Vector history and validation, separate from the body bus."""
import asyncio
import math
import os
import re
import secrets
from collections import deque
from itertools import islice

from fastapi import HTTPException
from backend.video.video_stream_protocol import now_ms

CAN_OFFLINE_AFTER_SECONDS = float(os.getenv("CAN_OFFLINE_AFTER_SECONDS", "3"))
MAX_CAN_PAYLOAD_BYTES = int(os.getenv("MAX_CAN_PAYLOAD_BYTES", str(256 * 1024)))
MAX_CAN_BATCH_FRAMES = 100
MAX_CAN_DATA_BYTES = 64
MAX_CAN_SIGNALS = 128


class CockpitCanState:
    def __init__(self):
        self.cockpit_can_sequence = 0
        self.cockpit_can_last_seen_ms = 0
        self.cockpit_can_latest = None
        self.cockpit_can_history = deque(maxlen=4096)
        self.cockpit_can_stream_id = secrets.token_hex(8)
        self.cockpit_can_condition = asyncio.Condition()

    def cockpit_can_snapshot(self, history_limit=120):
        online = bool(
            self.cockpit_can_last_seen_ms
            and now_ms() - self.cockpit_can_last_seen_ms < CAN_OFFLINE_AFTER_SECONDS * 1000
        )
        limit = 120 if history_limit is None else max(0, int(history_limit))
        history = list(islice(self.cockpit_can_history, limit))
        return {
            "status": "online" if online else "offline",
            "last_seen_ms": self.cockpit_can_last_seen_ms,
            "frame_count": self.cockpit_can_sequence,
            "latest": self.cockpit_can_latest,
            "history": history,
        }

    def cockpit_can_delta(self, after):
        """Deliver every available sequence in ascending order, bounded per send."""
        snapshot = self.cockpit_can_snapshot(history_limit=0)
        head = self.cockpit_can_sequence
        oldest = head - len(self.cockpit_can_history) + 1
        first = max(after + 1, oldest)
        end = min(head, first + 255)
        # The ring is newest-first. Copy only this client's unsent interval.
        frames = list(islice(self.cockpit_can_history, head - end, head - first + 1))
        frames.reverse()
        snapshot.update(stream_id=self.cockpit_can_stream_id, frames=frames,
                        frame_count=end, latest=frames[-1] if frames else snapshot["latest"],
                        missed=max(0, first - after - 1), backlog=head - end)
        return snapshot


def normalize_can_id(value):
    if isinstance(value, bool):
        raise HTTPException(status_code=400, detail="CAN id must be an integer or hexadecimal string")
    if isinstance(value, int):
        numeric_id = value
    elif isinstance(value, str):
        text = value.strip()
        if text.lower().startswith("0x"):
            text = text[2:]
        if not text or not re.fullmatch(r"[0-9a-fA-F]{1,8}", text):
            raise HTTPException(status_code=400, detail="invalid CAN id")
        numeric_id = int(text, 16)
    else:
        raise HTTPException(status_code=400, detail="CAN id must be an integer or hexadecimal string")
    if not 0 <= numeric_id <= 0x1FFFFFFF:
        raise HTTPException(status_code=400, detail="CAN id is outside the 29-bit range")
    return "0x{:X}".format(numeric_id)


def normalize_can_bytes(value, field_name="data"):
    if isinstance(value, (bytes, bytearray)):
        values = list(value)
    elif isinstance(value, list):
        values = []
        for item in value:
            if isinstance(item, bool) or not isinstance(item, int) or not 0 <= item <= 255:
                raise HTTPException(status_code=400, detail="{} contains an invalid byte".format(field_name))
            values.append(item)
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            values = []
        else:
            separated = bool(re.search(r"[\s,;:\-]", text))
            if separated:
                tokens = [token for token in re.split(r"[\s,;:\-]+", text) if token]
                values = []
                for token in tokens:
                    if token.lower().startswith("0x"):
                        token = token[2:]
                    if not re.fullmatch(r"[0-9a-fA-F]{1,2}", token):
                        raise HTTPException(status_code=400, detail="{} is not valid hexadecimal data".format(field_name))
                    values.append(int(token, 16))
            else:
                if text.lower().startswith("0x"):
                    text = text[2:]
                if not text or not re.fullmatch(r"[0-9a-fA-F]+", text):
                    raise HTTPException(status_code=400, detail="{} is not valid hexadecimal data".format(field_name))
                if len(text) <= 2:
                    text = text.zfill(2)
                elif len(text) % 2:
                    raise HTTPException(status_code=400, detail="{} must contain complete bytes".format(field_name))
                values = [int(text[index:index + 2], 16) for index in range(0, len(text), 2)]
    else:
        raise HTTPException(status_code=400, detail="{} must be a byte array or hexadecimal string".format(field_name))
    if len(values) > MAX_CAN_DATA_BYTES:
        raise HTTPException(status_code=400, detail="CAN data exceeds {} bytes".format(MAX_CAN_DATA_BYTES))
    return values


def normalize_can_text(value, field_name, default="", maximum=128, allow_empty=True):
    if value is None:
        value = default
    if not isinstance(value, str):
        raise HTTPException(status_code=400, detail="{} must be a string".format(field_name))
    text = value.strip()
    if not allow_empty and not text:
        raise HTTPException(status_code=400, detail="{} must not be empty".format(field_name))
    if len(text) > maximum or any(ord(character) < 32 for character in text):
        raise HTTPException(status_code=400, detail="{} is invalid or too long".format(field_name))
    return text


def normalize_can_scalar(value, field_name):
    if isinstance(value, float) and not math.isfinite(value):
        raise HTTPException(status_code=400, detail="{} must be finite".format(field_name))
    if value is not None and not isinstance(value, (str, int, float, bool)):
        raise HTTPException(status_code=400, detail="{} must be a scalar value".format(field_name))
    if isinstance(value, str) and len(value) > 256:
        raise HTTPException(status_code=400, detail="{} is too long".format(field_name))
    return value


def normalize_can_signal(signal_name, value):
    name = normalize_can_text(signal_name, "signal name", maximum=128, allow_empty=False)
    if isinstance(value, dict):
        allowed = {
            "raw_value", "physical_value", "value", "text", "enum_text", "unit", "quality",
        }
        unknown = set(value) - allowed
        if unknown:
            raise HTTPException(
                status_code=400,
                detail="unsupported signal fields: {}".format(", ".join(sorted(map(str, unknown)))),
            )
        has_raw = "raw_value" in value
        has_physical = "physical_value" in value or "value" in value
        raw_value = normalize_can_scalar(value.get("raw_value"), "raw_value") if has_raw else None
        physical_value = (
            normalize_can_scalar(value.get("physical_value", value.get("value")), "physical_value")
            if has_physical else raw_value
        )
        text = value.get("text", value.get("enum_text"))
        if text is not None:
            text = normalize_can_text(text, "signal text", maximum=128)
        unit = normalize_can_text(value.get("unit"), "signal unit", maximum=32)
        quality = normalize_can_text(
            value.get("quality", "valid"), "signal quality", maximum=32, allow_empty=False,
        ).lower().replace("-", "_").replace(" ", "_")
    else:
        raw_value = normalize_can_scalar(value, "raw_value")
        physical_value = raw_value
        text = None
        unit = ""
        quality = "valid"

    if quality == "good":
        quality = "valid"
    allowed_qualities = {"valid", "invalid", "stale", "not_available", "timeout", "error", "unknown"}
    if quality not in allowed_qualities:
        raise HTTPException(status_code=400, detail="unsupported signal quality")
    if quality == "valid" and raw_value is None and physical_value is None:
        raise HTTPException(status_code=400, detail="a valid signal must contain a value")
    return name, {
        "raw_value": raw_value,
        "physical_value": physical_value,
        "value": physical_value if physical_value is not None else raw_value,
        "text": text,
        "unit": unit,
        "quality": quality,
    }


def normalize_cockpit_can_frame(payload, received_at_ms=None):
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="CAN frame must be an object")
    allowed_fields = {
        "can_id", "message_id", "data", "data_hex", "dlc", "channel", "source",
        "captured_at_ms", "message_name", "cycle_ms", "signals", "signal_name",
        "raw_value", "physical_value", "value", "text", "enum_text", "unit", "quality",
        "sequence", "test", "test_sequence", "capture_id", "captured_at_us",
        "is_rx", "is_fd", "is_extended_id",
    }
    unknown_fields = set(payload) - allowed_fields
    if unknown_fields:
        raise HTTPException(
            status_code=400,
            detail="unsupported CAN frame fields: {}".format(", ".join(sorted(map(str, unknown_fields)))),
        )

    has_can_id = "can_id" in payload
    has_message_id = "message_id" in payload
    if not has_can_id and not has_message_id:
        raise HTTPException(status_code=400, detail="CAN frame requires can_id or message_id")
    can_id = normalize_can_id(payload.get("can_id") if has_can_id else payload.get("message_id"))
    if has_can_id and has_message_id and normalize_can_id(payload.get("message_id")) != can_id:
        raise HTTPException(status_code=400, detail="can_id and message_id do not match")

    has_data = "data" in payload
    has_data_hex = "data_hex" in payload
    has_raw_data = has_data or has_data_hex
    if has_raw_data:
        data = normalize_can_bytes(payload.get("data") if has_data else payload.get("data_hex"), "data")
        if has_data and has_data_hex:
            alternate_data = normalize_can_bytes(payload.get("data_hex"), "data_hex")
            if alternate_data != data:
                raise HTTPException(status_code=400, detail="data and data_hex do not match")
    else:
        data = []

    dlc = payload.get("dlc", len(data))
    if isinstance(dlc, bool) or not isinstance(dlc, int) or not 0 <= dlc <= MAX_CAN_DATA_BYTES:
        raise HTTPException(status_code=400, detail="dlc must be an integer between 0 and 64")
    if has_raw_data and dlc != len(data):
        raise HTTPException(status_code=400, detail="dlc does not match CAN data length")

    received_at_ms = int(received_at_ms if received_at_ms is not None else now_ms())
    captured_at_ms = payload.get("captured_at_ms", received_at_ms)
    if (
        isinstance(captured_at_ms, bool)
        or not isinstance(captured_at_ms, (int, float))
        or not math.isfinite(captured_at_ms)
        or captured_at_ms <= 0
    ):
        raise HTTPException(status_code=400, detail="captured_at_ms must be a positive timestamp")
    captured_at_ms = int(captured_at_ms)

    cycle_ms = payload.get("cycle_ms")
    if cycle_ms is not None:
        if (
            isinstance(cycle_ms, bool)
            or not isinstance(cycle_ms, (int, float))
            or not math.isfinite(cycle_ms)
            or not 0 <= cycle_ms <= 3600000
        ):
            raise HTTPException(status_code=400, detail="cycle_ms must be between 0 and 3600000")
        cycle_ms = int(cycle_ms) if float(cycle_ms).is_integer() else float(cycle_ms)

    signals_payload = payload.get("signals", {})
    shorthand_fields = {"raw_value", "physical_value", "value", "text", "enum_text", "unit", "quality"}
    has_shorthand = "signal_name" in payload
    if has_shorthand and "signals" in payload:
        raise HTTPException(status_code=400, detail="use signals or signal_name shorthand, not both")
    if not has_shorthand and any(field in payload for field in shorthand_fields):
        raise HTTPException(status_code=400, detail="signal_name is required for shorthand signal fields")
    if has_shorthand:
        signal_payload = {field: payload[field] for field in shorthand_fields if field in payload}
        signals_payload = {payload.get("signal_name"): signal_payload}
    if not isinstance(signals_payload, dict):
        raise HTTPException(status_code=400, detail="signals must be an object")
    if len(signals_payload) > MAX_CAN_SIGNALS:
        raise HTTPException(status_code=400, detail="CAN frame contains too many signals")
    if not has_raw_data and not signals_payload:
        raise HTTPException(status_code=400, detail="CAN frame requires raw data or at least one decoded signal")
    signals = {}
    for signal_name, signal_value in signals_payload.items():
        normalized_name, normalized_value = normalize_can_signal(signal_name, signal_value)
        if normalized_name in signals:
            raise HTTPException(status_code=400, detail="duplicate signal name")
        signals[normalized_name] = normalized_value

    # The supplied matrix does not name these three settings, but the real-car
    # BLF/video correlation establishes them as three two-bit fields in 0x330
    # Data[2].  Decode them here as well as in the offline BLF replay service so
    # CANoe raw-frame uploads can be checked by the same generated test cases.
    if can_id == "0x330" and not payload.get("is_extended_id") and len(data) > 2:
        custom_fields = (
            ("UnlockActiveVentilation", 0x03, 0),
            ("UnlockWindowVentilation", 0x0C, 2),
            ("ACSelfDrying", 0x30, 4),
        )
        for signal_name, mask, shift in custom_fields:
            if signal_name in signals:
                continue
            raw_value = (data[2] & mask) >> shift
            signals[signal_name] = {
                "raw_value": raw_value,
                "physical_value": raw_value,
                "value": raw_value,
                "text": {1: "关闭", 2: "开启"}.get(raw_value),
                "unit": "",
                "quality": "valid",
            }

    source_sequence = payload.get("sequence")
    if source_sequence is not None and (
        isinstance(source_sequence, bool) or not isinstance(source_sequence, int) or source_sequence < 0
    ):
        raise HTTPException(status_code=400, detail="sequence must be a non-negative integer")

    test = payload.get("test", False)
    if not isinstance(test, bool):
        raise HTTPException(status_code=400, detail="test must be a boolean")
    test_sequence = payload.get("test_sequence")
    if test_sequence is not None and (
        isinstance(test_sequence, bool) or not isinstance(test_sequence, int) or test_sequence < 0
    ):
        raise HTTPException(status_code=400, detail="test_sequence must be a non-negative integer")

    frame = {
        "can_id": can_id,
        "message_id": can_id,
        "message_name": normalize_can_text(payload.get("message_name"), "message_name", maximum=128),
        "channel": normalize_can_text(payload.get("channel"), "channel", default="CAN1", maximum=32, allow_empty=False),
        "source": normalize_can_text(payload.get("source"), "source", default="CANoe", maximum=64, allow_empty=False),
        "is_extended_id": int(can_id[2:], 16) > 0x7FF,
        "dlc": dlc,
        "data_hex": " ".join("{:02X}".format(byte) for byte in data),
        "captured_at_ms": captured_at_ms,
        "received_at_ms": received_at_ms,
        "cycle_ms": cycle_ms,
        "signals": signals,
        "test": test,
    }
    if source_sequence is not None:
        frame["source_sequence"] = source_sequence
    for flag in ("is_rx", "is_fd", "is_extended_id"):
        if flag in payload:
            if type(payload[flag]) is not bool:
                raise HTTPException(status_code=400, detail=f"{flag} must be a boolean")
            frame[flag] = payload[flag]
    if not frame["is_extended_id"] and int(can_id, 16) > 0x7FF:
        raise HTTPException(status_code=400, detail="standard ID exceeds 0x7FF")
    if "capture_id" in payload:
        if source_sequence is None:
            raise HTTPException(status_code=400, detail="capture_id requires a source sequence")
        frame["capture_id"] = normalize_can_text(payload["capture_id"], "capture_id", maximum=64, allow_empty=False)
    if "captured_at_us" in payload:
        us = payload["captured_at_us"]
        if type(us) is not int or us // 1000 != captured_at_ms or us > 9007199254740991:
            raise HTTPException(status_code=400, detail="captured_at_us must match captured_at_ms")
        frame["captured_at_us"] = us
    if test_sequence is not None:
        frame["test_sequence"] = test_sequence
    return frame


def record_cockpit_can_frame(state, frame):
    state.cockpit_can_sequence += 1
    record = dict(frame)
    record["sequence"] = state.cockpit_can_sequence
    state.cockpit_can_last_seen_ms = int(record["received_at_ms"])
    state.cockpit_can_latest = record
    state.cockpit_can_history.appendleft(record)
    return record
