import asyncio

import httpx

import server


def post(path, **kwargs):
    async def send():
        transport = httpx.ASGITransport(app=server.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver:8001") as client:
            return await client.post(path, **kwargs)

    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(send())


def test_one_shot_211_compares_two_can1_readbacks_without_changing_inspector(monkeypatch):
    monkeypatch.setattr(server, "DASHBOARD_ACCESS_TOKEN", "")
    vehicle_id = "VHC-CANOE-211-TEST"
    state = server.registry.get(vehicle_id)
    state.body_canoe_agent_last_seen_ms = server.now_ms()
    before = state.body_snapshot()
    attack_url = "/api/vehicles/{}/body/canoe-attack".format(vehicle_id)
    response = post(attack_url, json={
        "attack": "door_fl_tamper", "attack_type": "CAN消息重放"})
    assert response.status_code == 200
    command = response.json()["command"]
    frame_url = attack_url + "/frame"
    frames = [
        {"can_id": 0x211, "data_hex": "2a3054618800016d",
         "received_at_ms": command["requested_at_ms"] + 1},
        {"can_id": 0x211, "data_hex": "2a3055618800016d",
         "received_at_ms": command["requested_at_ms"] + 21},
    ]
    assert post(frame_url, json={"frames": frames}).status_code == 401
    response = post(frame_url, json={"frames": frames}, headers={
        "Authorization": "Bearer {}".format(server.INGEST_TOKEN)})
    assert response.status_code == 200
    result = response.json()["command"]
    assert result["status"] == "detected"
    assert result["detected_frame"]["changed_bytes"] == [2]
    assert result["detected_frame"]["changed_functions"] == ["动力总成真实轮端扭矩"]
    assert result["detected_frame"]["baseline_hex"] == "2A 30 54 61 88 00 01 6D"
    assert server.registry.get(vehicle_id).body_sequence == 0
    assert before["frame_count"] == 0


def test_211_status_bit_reports_its_actual_function(monkeypatch):
    monkeypatch.setattr(server, "DASHBOARD_ACCESS_TOKEN", "")
    vehicle_id = "VHC-CANOE-211-STATUS"
    server.registry.get(vehicle_id).body_canoe_agent_last_seen_ms = server.now_ms()
    attack_url = "/api/vehicles/{}/body/canoe-attack".format(vehicle_id)
    command = post(attack_url, json={"attack_type": "CAN消息重放"}).json()["command"]
    frames = [
        {"can_id": 0x211, "data_hex": "2a3054618800016d",
         "received_at_ms": command["requested_at_ms"] + 1},
        {"can_id": 0x211, "data_hex": "2a3054618800016d",
         "received_at_ms": command["requested_at_ms"] + 11},
        {"can_id": 0x211, "data_hex": "2a3054608800016d",
         "received_at_ms": command["requested_at_ms"] + 21},
    ]
    # Byte 3 bit 0 is the ESP torque request active status.
    response = post(attack_url + "/frame", json={"frames": frames}, headers={
        "Authorization": "Bearer {}".format(server.INGEST_TOKEN)})
    assert response.json()["command"]["detected_frame"]["changed_functions"] == [
        "ESP扭矩请求激活"]
