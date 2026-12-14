"""WiFi telemetry and control API routes."""

import json
from fastapi import APIRouter, HTTPException, Request

router = APIRouter()
CORE = None

@router.post("/api/vehicles/{vehicle_id}/wifi")
async def ingest_wifi(vehicle_id: str, request: Request):
    if not CORE.token_matches(CORE.bearer_token(request.headers), CORE.INGEST_TOKEN):
        raise HTTPException(status_code=401, detail="invalid ingest token")
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="invalid JSON payload")
    state = CORE.registry.get(vehicle_id)
    record = CORE.record_wifi_packet(state, payload)
    return {"accepted": True, "vehicle_id": state.vehicle_id, "wifi": record}


async def read_wifi_control_json(request):
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="invalid JSON payload")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="control payload must be an object")
    return payload


@router.post("/api/vehicles/{vehicle_id}/wifi/control")
async def queue_wifi_control(vehicle_id: str, request: Request):
    payload = await read_wifi_control_json(request)
    control = CORE.registry.get(vehicle_id).wifi_control
    try:
        result = control.queue(str(payload.get("command", "")).lower())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except ConnectionError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return {"accepted": True, "control": result}


@router.get("/api/vehicles/{vehicle_id}/wifi/control/next")
async def next_wifi_control(vehicle_id: str, request: Request):
    if not CORE.token_matches(CORE.bearer_token(request.headers), CORE.INGEST_TOKEN):
        raise HTTPException(status_code=401, detail="invalid ingest token")
    control = CORE.registry.get(vehicle_id).wifi_control
    return {"command": control.poll(), "server_time_ms": CORE.now_ms()}


@router.post("/api/vehicles/{vehicle_id}/wifi/control/ack")
async def acknowledge_wifi_control(vehicle_id: str, request: Request):
    if not CORE.token_matches(CORE.bearer_token(request.headers), CORE.INGEST_TOKEN):
        raise HTTPException(status_code=401, detail="invalid ingest token")
    payload = await read_wifi_control_json(request)
    try:
        result = CORE.registry.get(vehicle_id).wifi_control.acknowledge(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return {"accepted": True, "control": result}


@router.post("/api/vehicles/{vehicle_id}/wifi/test")
async def test_wifi(vehicle_id: str):
    state = CORE.registry.get(vehicle_id)
    rssi = CORE.random.randint(-86, -35)
    channel = CORE.random.choice([1, 6, 11])
    tx_kbps = CORE.random.randint(120, 2400)
    text = "SSID=VCL-TEST;RSSI={};CH={};TX={}Kbps;SEQ={}".format(
        rssi, channel, tx_kbps, state.wifi_sequence + 1
    )
    record = CORE.record_wifi_packet(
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
