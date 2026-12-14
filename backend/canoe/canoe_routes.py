"""CANoe attack command and readback API routes."""

from fastapi import APIRouter, HTTPException, Request

router = APIRouter()
CORE = None

@router.post("/api/vehicles/{vehicle_id}/body/canoe-attack")
async def trigger_body_canoe_attack(vehicle_id: str, request: Request):
    if not CORE.CANOE_ENABLED:
        raise HTTPException(status_code=503, detail="CANoe功能未启用")
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    attack_type = str(payload.get("attack", "door_fl_tamper")).strip().lower()
    if attack_type != "door_fl_tamper":
        raise HTTPException(status_code=400, detail="only door_fl_tamper is supported")
    attack_label = str(
        payload.get("attack_type") or CORE.BODY_CANOE_DEFAULT_ATTACK_TYPE
    ).strip()
    if attack_label not in CORE.BODY_CANOE_ATTACK_TYPES:
        raise HTTPException(status_code=400, detail="unsupported CAN attack type")
    state = CORE.registry.get(vehicle_id)
    current_body = state.body_snapshot()
    current = state.body_canoe_attack_command
    if current and current.get("active"):
        raise HTTPException(status_code=409, detail="a CANoe attack command is already active")
    event_command = state.body_event_command
    if event_command and event_command.get("status") in {"pending", "executing"}:
        raise HTTPException(status_code=409, detail="a body event command is already active")
    agent_launch = {
        "enabled": CORE.CANOE_AGENT_AUTOSTART_ON_ATTACK,
        "started": False,
        "already_running": bool(current_body.get("canoe_agent_online")),
    }
    if CORE.CANOE_AGENT_AUTOSTART_ON_ATTACK and not current_body.get("canoe_agent_online"):
        try:
            agent_launch.update(CORE.ensure_canoe_agent_started())
        except Exception as exc:
            CORE.LOGGER.exception("canoe_agent_autostart_failure")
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
        "requested_at_ms": CORE.now_ms(),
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


@router.post("/api/vehicles/{vehicle_id}/body/canoe-attack/frame")
async def ingest_body_canoe_attack_frame(vehicle_id: str, request: Request):
    if not CORE.CANOE_ENABLED:
        raise HTTPException(status_code=503, detail="CANoe功能未启用")
    """Compare two CAN1 readbacks from one isolated CANoe 0x211 request."""
    if CORE.bearer_token(request.headers) != CORE.INGEST_TOKEN:
        raise HTTPException(status_code=401, detail="invalid ingest token")
    payload = await request.json()
    frames = payload.get("frames") if isinstance(payload, dict) else None
    if not isinstance(frames, list) or len(frames) > 128:
        raise HTTPException(status_code=400, detail="invalid 0x211 frame batch")
    state = CORE.registry.get(vehicle_id)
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
        command["detected_at_ms"] = CORE.now_ms()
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


@router.post("/api/vehicles/{vehicle_id}/body/canoe-attack/next")
async def next_body_canoe_attack(vehicle_id: str, request: Request):
    if not CORE.CANOE_ENABLED:
        raise HTTPException(status_code=503, detail="CANoe功能未启用")
    if CORE.bearer_token(request.headers) != CORE.INGEST_TOKEN:
        raise HTTPException(status_code=401, detail="invalid ingest token")
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    try:
        last_sequence = max(0, int(payload.get("last_sequence", 0)))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="last_sequence must be an integer")
    state = CORE.registry.get(vehicle_id)
    state.body_canoe_agent_last_seen_ms = CORE.now_ms()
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


@router.post("/api/vehicles/{vehicle_id}/body/canoe-attack/ack")
async def acknowledge_body_canoe_attack(vehicle_id: str, request: Request):
    if not CORE.CANOE_ENABLED:
        raise HTTPException(status_code=503, detail="CANoe功能未启用")
    if CORE.bearer_token(request.headers) != CORE.INGEST_TOKEN:
        raise HTTPException(status_code=401, detail="invalid ingest token")
    try:
        payload = await request.json()
        sequence = int(payload.get("sequence", 0))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="sequence must be an integer")
    agent_status = str(payload.get("status", "")).strip().lower()
    if agent_status not in {"injecting", "failed"}:
        raise HTTPException(status_code=400, detail="status must be injecting or failed")
    state = CORE.registry.get(vehicle_id)
    state.body_canoe_agent_last_seen_ms = CORE.now_ms()
    command = state.body_canoe_attack_command
    if not command or sequence != int(command.get("sequence") or 0):
        raise HTTPException(status_code=409, detail="attack sequence does not match")
    if command.get("status") == "detected":
        return {"accepted": True, "command": dict(command)}
    if agent_status == "injecting":
        command["status"] = "injecting"
        command["acknowledged_at_ms"] = CORE.now_ms()
        command["restore_due_at_ms"] = command["acknowledged_at_ms"] + 5000
        command["active"] = True
        command["error"] = ""
    else:
        command["status"] = "timeout"
        command["completed_at_ms"] = CORE.now_ms()
        command["error"] = str(payload.get("error") or "CANoe代理启动注入失败")[:240]
    return {"accepted": True, "command": dict(command)}
