"""Body-domain CAN signal and demo-event definitions."""

BODY_SIGNAL_GROUPS = {
    "door": {
        "fields": ("Door_FL", "Door_FR", "Door_RL", "Door_RR"),
        "can_id": "0x351", "frame_name": "BodyDoorStatus",
        "pdu_name": "BodyDoorStatusPdu", "cycle_ms": 100,
    },
    "lock": {
        "fields": ("CentralLockState",),
        "can_id": "0x352", "frame_name": "CentralLockStatus",
        "pdu_name": "CentralLockStatusPdu", "cycle_ms": 500,
    },
    "light": {
        "fields": ("LowBeam", "HighBeam", "TurnLeft", "TurnRight", "Hazard"),
        "can_id": "0x353", "frame_name": "BodyLightStatus",
        "pdu_name": "BodyLightStatusPdu", "cycle_ms": 50,
    },
}

BODY_TEST_ACTIONS = {
    "door_fl": ("Door_FL", "左前门"),
    "door_fr": ("Door_FR", "右前门"),
    "door_rl": ("Door_RL", "左后门"),
    "door_rr": ("Door_RR", "右后门"),
    "central_lock": ("CentralLockState", "中央门锁"),
    "low_beam": ("LowBeam", "近光灯"),
    "high_beam": ("HighBeam", "远光灯"),
    "turn_left": ("TurnLeft", "左转向灯"),
    "turn_right": ("TurnRight", "右转向灯"),
    "hazard": ("Hazard", "双闪"),
}

BODY_EVENT_CAN_IDS = {
    "door_fl": "0x351",
    "door_fr": "0x351",
    "door_rl": "0x351",
    "door_rr": "0x351",
    "central_lock": "0x352",
    "low_beam": "0x353",
    "high_beam": "0x353",
    "turn_left": "0x353",
    "turn_right": "0x353",
    "hazard": "0x353",
}

BODY_EVENT_GROUPS = {
    "door_fl": "door",
    "door_fr": "door",
    "door_rl": "door",
    "door_rr": "door",
    "central_lock": "lock",
    "low_beam": "light",
    "high_beam": "light",
    "turn_left": "light",
    "turn_right": "light",
    "hazard": "light",
}
