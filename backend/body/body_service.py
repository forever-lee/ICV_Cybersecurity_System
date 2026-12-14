"""Body-domain normalization, CAN frame validation, and alert rules."""

from fastapi import HTTPException

from .body_constants import BODY_SIGNAL_GROUPS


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
