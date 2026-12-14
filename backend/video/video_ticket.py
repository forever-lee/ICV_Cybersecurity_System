"""Short-lived credentials for cross-domain browser video playback."""

import hashlib
import hmac
import time


def issue_video_ticket(secret, vehicle_id, camera_id, now=None):
    now = int(time.time() if now is None else now)
    payload = "{}|{}|{}".format(vehicle_id, camera_id, now + 60)
    signature = hmac.new(secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return "{}|{}".format(payload, signature)


def verify_video_ticket(secret, ticket, vehicle_id, camera_id, now=None):
    try:
        issued_vehicle, issued_camera, expires_text, signature = ticket.split("|")
        expires = int(expires_text)
    except (AttributeError, ValueError):
        return False
    now = int(time.time() if now is None else now)
    if issued_vehicle != vehicle_id or issued_camera != camera_id or not now <= expires <= now + 60:
        return False
    payload = "{}|{}|{}".format(issued_vehicle, issued_camera, expires)
    expected = hmac.new(secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature, expected)
