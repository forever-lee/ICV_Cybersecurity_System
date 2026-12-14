from backend.common.common_tunnel_ports import tunnel_route_allowed


def test_video_port_only_exposes_video_websockets():
    assert tunnel_route_allowed(8002, "/ws/ingest-fmp4/VHC-001")
    assert tunnel_route_allowed(8002, "/ws/live-fmp4/VHC-001")
    assert tunnel_route_allowed(8002, "/ws/public/live-fmp4/VHC-001")
    assert not tunnel_route_allowed(8002, "/")
    assert not tunnel_route_allowed(8002, "/api/vehicles/VHC-001/wifi")
    assert not tunnel_route_allowed(8002, "/api/video-ticket")


def test_data_port_rejects_video_websockets():
    assert tunnel_route_allowed(8001, "/")
    assert tunnel_route_allowed(8001, "/api/video-ticket")
    assert tunnel_route_allowed(8001, "/api/vehicles/VHC-001/bluetooth")
    assert not tunnel_route_allowed(8001, "/ws/ingest-fmp4/VHC-001")
    assert not tunnel_route_allowed(8001, "/ws/live-fmp4/VHC-001")


def test_unknown_port_is_closed():
    assert not tunnel_route_allowed(8000, "/")
    assert not tunnel_route_allowed(None, "/ws/live-fmp4/VHC-001")
