"""build body components for the Jetson supervisor."""

import os
import sys


def build_body_components(Component, enabled, common_cloud_environment, edge_vehicle_id, interface_for_address, BODY_AGENT_PATH, cloud_http_url):
    components = []
    if enabled("BODY_ENABLED"):
        if not BODY_AGENT_PATH.is_file():
            raise SystemExit("缺少车身域程序：{}".format(BODY_AGENT_PATH))
        body_environment = dict(common_cloud_environment)
        body_environment["VEHICLE_ID"] = os.getenv(
            "BODY_VEHICLE_ID", edge_vehicle_id
        )
        components.append(Component(
            name="body",
            command=[
                sys.executable, "-u", "-m", "body.body_edge_agent",
                "--mode", os.getenv("BODY_INPUT_MODE", "udp"),
                "--host", os.getenv("BODY_UDP_HOST", "0.0.0.0"),
                "--port", os.getenv("BODY_UDP_PORT", "7100"),
                "--board-host", os.getenv("BODY_BOARD_HOST", "192.168.4.31"),
                "--control-port", os.getenv("BODY_CONTROL_PORT", "7101"),
                "--control-timeout", os.getenv("BODY_CONTROL_TIMEOUT", "10"),
                "--control-retry-interval", os.getenv("BODY_CONTROL_RETRY_INTERVAL", "2"),
                "--control-max-attempts", os.getenv("BODY_CONTROL_MAX_ATTEMPTS", "3"),
                "--network-interface", interface_for_address(
                    os.getenv("BODY_JETSON_ADDRESS", "192.168.4.100"),
                    os.getenv("BODY_NETWORK_INTERFACE", ""),
                ),
                "--jetson-address", os.getenv("BODY_JETSON_ADDRESS", "192.168.4.100"),
                "--diagnostic-interval", os.getenv("BODY_DIAGNOSTIC_INTERVAL_SECONDS", "5"),
                "--serial-port", os.getenv("BODY_SERIAL_PORT", "/dev/ttyUSB0"),
                "--baudrate", os.getenv("BODY_SERIAL_BAUDRATE", "115200"),
                "--cloud", cloud_http_url,
                "--vehicle-id", body_environment["VEHICLE_ID"],
            ],
            environment=body_environment,
        ))

    return components
