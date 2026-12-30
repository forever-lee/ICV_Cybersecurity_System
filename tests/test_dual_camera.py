import pytest

pytest.importorskip("cv2")
pytest.importorskip("numpy")
pytest.importorskip("fastapi")

import server


def test_camera_streams_are_independent_with_one_vehicle(monkeypatch):
    monkeypatch.setattr(server, "registry", server.Registry())
    cameras = [server.registry.get_camera("VHC-001", f"camera-{index:03d}") for index in range(1, 5)]
    assert len({id(camera) for camera in cameras}) == 4
    first = server.registry.get_camera("VHC-001", "camera-001")
    second = server.registry.get_camera("VHC-001", "camera-002")
    assert first is server.registry.get("VHC-001")
    assert second is not first
    first.fmp4_init = b"first"
    second.fmp4_init = b"second"
    assert first.fmp4_init == b"first"
    assert second.fmp4_init == b"second"
    assert len(server.registry.vehicles) == 1
    assert server.camera_metrics_snapshot("VHC-001", "camera-002")["camera_id"] == "camera-002"


def test_unknown_camera_is_rejected():
    with pytest.raises(server.HTTPException):
        server.normalize_camera_id("camera-005")
