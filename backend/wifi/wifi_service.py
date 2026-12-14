"""WiFi telemetry normalization and intrusion records."""

import json
from fastapi import HTTPException
from .wifi_ids import detect_wifi_intrusion, parse_charging_packet, detect_wifi_rate

def record_wifi_packet(state, payload, clock, max_text_bytes, is_test=False):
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
    if len(encoded) > max_text_bytes:
        raise HTTPException(status_code=413, detail="wifi payload is too large")

    hex_text = str(payload.get("hex", "")).strip().lower()
    if not hex_text:
        hex_text = " ".join("{:02x}".format(value) for value in encoded)
    hex_text = " ".join(hex_text.split())[: max_text_bytes * 3]

    state.wifi_sequence += 1
    state.wifi_last_seen_ms = clock()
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
