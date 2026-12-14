"""Cloud package protocol compatibility with the existing Jetson wire format."""

import pytest

from backend.bluetooth.bluetooth_protocol import parse_bluetooth_ack, parse_bluetooth_message_ack
from backend.wifi.wifi_protocol import encode_wifi_command, parse_wifi_ack
from jetson_edge.bluetooth.bluetooth_control_protocol import make_ack, make_message_ack
from jetson_edge.wifi.wifi_control_protocol import encode_command, parse_ack


def test_cloud_parses_jetson_bluetooth_acks():
    nonce = "0123456789ABCDEF"
    assert parse_bluetooth_ack(make_ack(7, "APPLIED", "ON", nonce)) == {
        "id": 7, "status": "applied", "state": "on", "nonce": nonce,
    }
    assert parse_bluetooth_message_ack(make_message_ack(8, nonce)) == {
        "id": 8, "status": "applied", "state": "message", "nonce": nonce,
    }


def test_cloud_rejects_bluetooth_ack_with_bad_crc():
    frame = make_ack(7, "APPLIED", "ON", "0123456789ABCDEF")
    with pytest.raises(ValueError, match="CRC"):
        parse_bluetooth_ack(frame[:-5] + "0000#")


def test_cloud_wifi_control_matches_jetson_wire_format():
    command = {"id": "cloud-1", "command": "pause", "order": 123, "expires_at_ms": 456}
    assert encode_wifi_command(command) == encode_command(command)
    ack = "ACK,ID=cloud-1,ACTION=PAUSE,STATUS=OK,STATE=PAUSED,MODE=NONE,LAST=123"
    assert parse_wifi_ack(ack) == parse_ack(ack)
