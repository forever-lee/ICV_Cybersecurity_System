from backend.video.video_ticket import issue_video_ticket, verify_video_ticket


def test_ticket_is_bound_to_vehicle_camera_and_expiration():
    secret = b"one-process-test-secret"
    ticket = issue_video_ticket(secret, "VHC-001", "camera-002", now=1000)
    assert verify_video_ticket(secret, ticket, "VHC-001", "camera-002", now=1000)
    assert not verify_video_ticket(secret, ticket, "VHC-001", "camera-001", now=1000)
    assert not verify_video_ticket(secret, ticket, "VHC-002", "camera-002", now=1000)
    assert not verify_video_ticket(secret, ticket, "VHC-001", "camera-002", now=1061)
    assert not verify_video_ticket(b"other-secret", ticket, "VHC-001", "camera-002", now=1000)


def test_tampered_ticket_is_rejected():
    secret = b"one-process-test-secret"
    ticket = issue_video_ticket(secret, "VHC-001", "camera-001", now=1000)
    assert not verify_video_ticket(secret, ticket + "0", "VHC-001", "camera-001", now=1000)
    assert not verify_video_ticket(secret, "garbage", "VHC-001", "camera-001", now=1000)
