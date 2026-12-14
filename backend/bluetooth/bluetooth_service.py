"""Bluetooth telemetry text validation and anomaly classification."""

import math
import re

S32_COMPACT_TIME_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-_"
S32_COMPACT_TIME_PATTERN = re.compile(r"^(S32K344_HELLO_\d{2})([0-9A-Za-z_-]{3})$")
S32_SOURCE_TIME_PATTERN = re.compile(r"(?:^|;)TS=(\d{13})(?=;|$)")
S32_SHORT_ABNORMAL_PATTERN = re.compile(r"^S32K344_ABNORMAL_(\d{2})$")
S32_NORMAL_PATTERN = re.compile(r"^S32K344_HELLO_\d{2,4}$")
S32_ABNORMAL_PATTERN = re.compile(
    r"^S32K344_ABNORMAL_\d{4};TYPE=BLE_ATTACK;LEVEL=HIGH$"
)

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
