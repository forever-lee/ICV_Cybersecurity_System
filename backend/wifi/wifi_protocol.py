"""Backend WiFi command wire format."""

import re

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
