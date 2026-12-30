import subprocess

import pytest

from jetson_edge import start_edge


@pytest.fixture(autouse=True)
def configured_ecs_token(monkeypatch):
    monkeypatch.setenv("VEHICLE_INGEST_TOKEN", "test-deployment-secret")


class FakeConnection:
    def close(self):
        pass


def test_supervisor_uses_central_cloud_defaults(monkeypatch):
    monkeypatch.setattr(start_edge, "CLOUD_NETWORK_MODE", "public")
    monkeypatch.setattr(start_edge, "CLOUD_LAN_IP", "")
    monkeypatch.delenv("CLOUD_HTTP_URL", raising=False)
    monkeypatch.delenv("CLOUD_WS_URL", raising=False)
    monkeypatch.delenv("VEHICLE_INGEST_TOKEN", raising=False)
    components = start_edge.build_components()

    assert components
    for component in components:
        assert component.environment["CLOUD_HTTP_URL"] == start_edge.DEFAULT_CLOUD_HTTP_URL
        assert component.environment["CLOUD_WS_URL"] == start_edge.DEFAULT_CLOUD_WS_URL
        assert (
            component.environment["VEHICLE_INGEST_TOKEN"]
            == start_edge.DEFAULT_VEHICLE_INGEST_TOKEN
        )
        assert component.environment["EDGE_SESSION_ID"]
        assert int(component.environment["EDGE_SESSION_STARTED_AT_MS"]) > 0

    assert start_edge.DEFAULT_CLOUD_HTTP_URL == "https://icvseclxy.vip.cpolar.cn"
    assert start_edge.DEFAULT_CLOUD_WS_URL == "wss://icvsecvideo.vip.cpolar.cn"


def test_lan_mode_uses_laptop_ip_and_separate_ports(monkeypatch):
    monkeypatch.setattr(start_edge, "CLOUD_NETWORK_MODE", "lan")
    monkeypatch.setattr(start_edge, "CLOUD_LAN_IP", "192.168.2.136")
    monkeypatch.delenv("CLOUD_HTTP_URL", raising=False)
    monkeypatch.delenv("CLOUD_WS_URL", raising=False)

    http_url, ws_url, _token = start_edge.required_environment()
    assert http_url == "http://192.168.2.136:8001"
    assert ws_url == "ws://192.168.2.136:8002"
    components = start_edge.build_components()
    assert all(c.environment["CLOUD_HTTP_URL"] == http_url for c in components)
    assert all(c.environment["CLOUD_WS_URL"] == ws_url for c in components)


def test_ecs_mode_uses_instance_public_ip_on_443(monkeypatch):
    monkeypatch.setattr(start_edge, "CLOUD_NETWORK_MODE", "ecs")
    monkeypatch.setattr(start_edge, "CLOUD_ECS_PUBLIC_IP", "203.0.113.10")
    monkeypatch.setenv("VEHICLE_INGEST_TOKEN", "a-new-secret-token")
    http_url, ws_url, _token = start_edge.required_environment()
    assert http_url == "https://203.0.113.10"
    assert ws_url == "wss://203.0.113.10"


def test_ecs_mode_uses_committed_default_token_when_unset(monkeypatch):
    monkeypatch.setattr(start_edge, "CLOUD_NETWORK_MODE", "ecs")
    monkeypatch.setattr(start_edge, "CLOUD_ECS_PUBLIC_IP", "203.0.113.10")
    monkeypatch.delenv("VEHICLE_INGEST_TOKEN", raising=False)
    _http_url, _ws_url, token = start_edge.required_environment()
    assert token == start_edge.DEFAULT_VEHICLE_INGEST_TOKEN


def test_lan_mode_requires_explicit_laptop_ip(monkeypatch):
    monkeypatch.setattr(start_edge, "CLOUD_NETWORK_MODE", "lan")
    monkeypatch.setattr(start_edge, "CLOUD_LAN_IP", "")
    with pytest.raises(SystemExit, match="CLOUD_LAN_IP"):
        start_edge.required_environment()


def test_cloud_urls_use_code_variables_not_environment(monkeypatch):
    monkeypatch.setattr(start_edge, "CLOUD_NETWORK_MODE", "public")
    monkeypatch.setenv("CLOUD_HTTP_URL", "https://other-data.example")
    monkeypatch.setenv("CLOUD_WS_URL", "wss://other-video.example")
    http_url, ws_url, _token = start_edge.required_environment()
    assert http_url == start_edge.DEFAULT_CLOUD_HTTP_URL
    assert ws_url == start_edge.DEFAULT_CLOUD_WS_URL


def test_wifi_receiver_binds_only_its_network_address(monkeypatch):
    monkeypatch.setenv("WIFI_ENABLED", "1")
    monkeypatch.delenv("WIFI_UDP_HOST", raising=False)
    monkeypatch.setenv("WIFI_JETSON_ADDRESS", "192.168.4.100")

    wifi = next(c for c in start_edge.build_components() if c.name == "wifi")
    assert wifi.environment["WIFI_UDP_HOST"] == "192.168.4.100"
    assert wifi.environment["WIFI_UDP_PORT"] == "6001"

def test_supervisor_shares_explicit_edge_session_with_all_components(monkeypatch):
    components = start_edge.build_components("edge-session-test", 1234567890)

    assert components
    assert all(
        component.environment["EDGE_SESSION_ID"] == "edge-session-test"
        for component in components
    )
    assert all(
        component.environment["EDGE_SESSION_STARTED_AT_MS"] == "1234567890"
        for component in components
    )


def test_navigation_upload_is_independent_of_camera_components(monkeypatch):
    monkeypatch.setenv("EDGE_VEHICLE_ID", "VHC-001")
    monkeypatch.setenv("BODY_ENABLED", "0")
    monkeypatch.setenv("WIFI_ENABLED", "0")
    monkeypatch.setenv("BLUETOOTH_ENABLED", "0")
    monkeypatch.setenv("GPS_ENABLED", "1")
    monkeypatch.setenv("CAMERA_1_ENABLED", "0")
    monkeypatch.setenv("CAMERA_2_ENABLED", "0")

    components = start_edge.build_components(
        "edge-session-test",
        1234567890,
        reachable_camera_indexes=set(),
        edge_vehicle_id="VHC-001",
    )

    assert [component.name for component in components] == [
        "gps",
        "navigation_uploader",
    ]
    uploader = components[1]
    assert uploader.environment["VEHICLE_ID"] == "VHC-001"
    assert uploader.environment["VEHICLE_NAVIGATION_FILE"].endswith(
        "navigation_live.json"
    )
    assert uploader.environment["EDGE_SESSION_ID"] == "edge-session-test"
    assert uploader.environment["EDGE_SESSION_STARTED_AT_MS"] == "1234567890"


def test_ip_navigation_fallback_starts_without_gps_process(monkeypatch):
    for name in (
        "BODY_ENABLED",
        "WIFI_ENABLED",
        "BLUETOOTH_ENABLED",
        "GPS_ENABLED",
        "CAMERA_1_ENABLED",
        "CAMERA_2_ENABLED",
    ):
        monkeypatch.setenv(name, "0")
    monkeypatch.setenv("NAVIGATION_IP_FALLBACK_ENABLED", "1")

    components = start_edge.build_components(
        "edge-session-test",
        1234567890,
        reachable_camera_indexes=set(),
        edge_vehicle_id="VHC-001",
    )

    assert [component.name for component in components] == ["navigation_uploader"]
    assert components[0].environment["NAVIGATION_IP_FALLBACK_ENABLED"] == "1"


def test_supervisor_allows_ingest_token_override(monkeypatch):
    monkeypatch.setenv("CLOUD_HTTP_URL", "http://192.168.2.10:8001")
    monkeypatch.setenv("VEHICLE_INGEST_TOKEN", "override-secret")

    components = start_edge.build_components()

    assert components
    assert all(
        component.environment["VEHICLE_INGEST_TOKEN"] == "override-secret"
        for component in components
    )


def test_token_is_only_in_child_environment(monkeypatch):
    token = "test-secret-not-in-command"
    monkeypatch.setenv("CLOUD_HTTP_URL", "http://192.168.2.10:8001/")
    monkeypatch.setenv("VEHICLE_INGEST_TOKEN", token)
    component = start_edge.build_components()[0]
    assert component.name == "body"
    assert token not in component.command
    assert "--token" not in component.command
    assert component.environment["VEHICLE_INGEST_TOKEN"] == token
    assert component.command[2:] and component.command[2:4] == ["-m", "body.body_edge_agent"]


def test_body_address_check_auto_detects_eno1(monkeypatch, capsys):
    monkeypatch.setattr(start_edge.os, "name", "posix")
    monkeypatch.setenv("BODY_ENABLED", "1")
    monkeypatch.delenv("BODY_NETWORK_INTERFACE", raising=False)
    monkeypatch.setattr(start_edge.shutil, "which", lambda name: "/usr/sbin/ip")
    monkeypatch.setattr(
        start_edge.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args[0],
            0,
            stdout="2: eno1    inet 192.168.4.100/24 brd 192.168.4.255 scope global eno1\n",
            stderr="",
        ),
    )

    assert start_edge.check_expected_body_address() is True
    assert "eno1 地址正确：192.168.4.100/24" in capsys.readouterr().out


def test_rtsp_endpoint_reachable_uses_url_host_and_port(monkeypatch):
    calls = []

    def fake_create_connection(address, timeout):
        calls.append((address, timeout))
        return FakeConnection()

    monkeypatch.setattr(start_edge.socket, "create_connection", fake_create_connection)

    assert start_edge.rtsp_endpoint_reachable(
        "rtsp://192.168.4.86:8554/main", timeout=0.5
    ) is True
    assert calls == [(('192.168.4.86', 8554), 0.5)]


def test_camera_discovery_selects_only_reachable_camera(monkeypatch, capsys):
    monkeypatch.setenv("CAMERA_DISCOVERY_ATTEMPTS", "2")
    monkeypatch.setenv("CAMERA_DISCOVERY_INTERVAL_SECONDS", "0")
    monkeypatch.setenv("CAMERA_RTSP_PROBE_TIMEOUT_SECONDS", "0.25")
    calls = []

    def fake_probe(url, timeout):
        calls.append((url, timeout))
        return "192.168.4.86" in url

    monkeypatch.setattr(start_edge, "rtsp_endpoint_reachable", fake_probe)

    reachable = start_edge.discover_reachable_camera_indexes()

    assert reachable == {2}
    assert calls == [
        ("rtsp://192.168.4.{}:8554/main".format(host), 0.25)
        for host in (88, 86, 87, 89, 88, 87, 89)
    ]
    output = capsys.readouterr().out
    assert "[CAMERA PROBE FAIL]" in output
    assert "[CAMERA PROBE OK]" in output


def test_both_cameras_use_one_vehicle_id(monkeypatch):
    monkeypatch.delenv("EDGE_VEHICLE_ID", raising=False)
    assert start_edge.resolve_edge_vehicle_id({1}) == "VHC-001"
    assert start_edge.resolve_edge_vehicle_id({2}) == "VHC-001"
    assert start_edge.resolve_edge_vehicle_id({1, 2}) == "VHC-001"
    assert start_edge.resolve_edge_vehicle_id(set()) == "VHC-001"


def test_edge_vehicle_id_allows_explicit_fallback_without_camera(monkeypatch):
    monkeypatch.setenv("EDGE_VEHICLE_ID", "VHC-002")

    assert start_edge.resolve_edge_vehicle_id(set()) == "VHC-002"


def test_build_components_starts_only_reachable_camera(monkeypatch):
    for name in (
        "BODY_ENABLED",
        "GPS_ENABLED",
        "WIFI_ENABLED",
        "BLUETOOTH_ENABLED",
        "NAVIGATION_IP_FALLBACK_ENABLED",
    ):
        monkeypatch.setenv(name, "0")
    monkeypatch.setenv("CAMERA_1_ENABLED", "1")
    monkeypatch.setenv("CAMERA_2_ENABLED", "1")

    components = start_edge.build_components(
        "edge-session-test",
        1234567890,
        reachable_camera_indexes={2},
    )

    assert [component.name for component in components] == ["camera-002"]
    assert components[0].environment["VEHICLE_ID"] == "VHC-001"
    assert components[0].environment["CAMERA_ID"] == "camera-002"
    assert components[0].environment["RTSP_URL"] == "rtsp://192.168.4.86:8554/main"


def test_camera_identity_is_shared_by_body_wifi_and_bluetooth(monkeypatch):
    monkeypatch.delenv("BODY_VEHICLE_ID", raising=False)
    monkeypatch.delenv("WIFI_VEHICLE_ID", raising=False)
    monkeypatch.delenv("BLUETOOTH_VEHICLE_ID", raising=False)
    monkeypatch.setenv("GPS_ENABLED", "0")
    monkeypatch.setenv("NAVIGATION_IP_FALLBACK_ENABLED", "0")
    monkeypatch.setenv("CAMERA_1_ENABLED", "1")
    monkeypatch.setenv("CAMERA_2_ENABLED", "1")

    components = start_edge.build_components(
        "edge-session-test",
        1234567890,
        reachable_camera_indexes={2},
        edge_vehicle_id="VHC-001",
    )

    by_name = {component.name: component for component in components}
    assert set(by_name) == {"body", "wifi", "bluetooth", "camera-002"}
    assert {
        by_name[name].environment["VEHICLE_ID"]
        for name in by_name
    } == {"VHC-001"}


def test_device_connectivity_checks_camera_body_wifi_and_bluetooth(monkeypatch, capsys):
    for name in (
        "CAMERA_1_RTSP_URL",
        "CAMERA_2_RTSP_URL",
        "BODY_BOARD_HOST",
        "WIFI_DEVICE_HOST",
        "BLUETOOTH_DEVICE_HOST",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(start_edge.os, "name", "posix")
    monkeypatch.setattr(start_edge.shutil, "which", lambda name: "/usr/bin/ping")
    commands = []

    def fake_run(command, **_kwargs):
        commands.append(command)
        return subprocess.CompletedProcess(command, 0 if command[-1] != "192.168.4.20" else 1)

    monkeypatch.setattr(start_edge.subprocess, "run", fake_run)

    results = start_edge.check_device_connectivity()

    assert [command[-1] for command in commands] == [
        "192.168.4.88",
        "192.168.4.86",
        "192.168.4.87",
        "192.168.4.89",
        "192.168.4.31",
        "192.168.4.201",
        "192.168.4.20",
    ]
    assert results["192.168.4.31"] is True
    assert results["192.168.4.20"] is False
    output = capsys.readouterr().out
    assert "[PING OK]" in output
    assert "[PING FAIL]" in output
    assert "可达 6/7" in output


def test_four_cameras_start_for_one_vehicle(monkeypatch):
    for name in ("BODY_ENABLED", "GPS_ENABLED", "WIFI_ENABLED",
                 "BLUETOOTH_ENABLED", "NAVIGATION_IP_FALLBACK_ENABLED"):
        monkeypatch.setenv(name, "0")
    monkeypatch.setenv("CAMERA_1_ENABLED", "1")
    monkeypatch.setenv("CAMERA_2_ENABLED", "1")
    components = start_edge.build_components(reachable_camera_indexes={1, 2, 3, 4})
    assert [component.name for component in components] == ["camera-001", "camera-002", "camera-003", "camera-004"]
    assert {component.environment["VEHICLE_ID"] for component in components} == {"VHC-001"}
    assert [component.environment["CAMERA_ID"] for component in components] == ["camera-001", "camera-002", "camera-003", "camera-004"]
