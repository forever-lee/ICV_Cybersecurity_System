"""build bluetooth components for the Jetson supervisor."""

import os
import sys


def build_bluetooth_components(Component, enabled, common_cloud_environment, edge_vehicle_id, interface_for_address, BLUETOOTH_AGENT_PATH):
    components = []
    if enabled("BLUETOOTH_ENABLED"):
        if not BLUETOOTH_AGENT_PATH.is_file():
            raise SystemExit("缺少蓝牙域程序：{}".format(BLUETOOTH_AGENT_PATH))
        bluetooth_environment = dict(common_cloud_environment)
        bluetooth_environment.update({
            "VEHICLE_ID": os.getenv(
                "BLUETOOTH_VEHICLE_ID", edge_vehicle_id
            ),
            "BLUETOOTH_UDP_HOST": os.getenv("BLUETOOTH_UDP_HOST", "0.0.0.0"),
            "BLUETOOTH_UDP_PORT": os.getenv("BLUETOOTH_UDP_PORT", "5000"),
            "BLUETOOTH_DEVICE_HOST": os.getenv("BLUETOOTH_DEVICE_HOST", "192.168.4.20"),
            "BLUETOOTH_NETWORK_INTERFACE": interface_for_address(
                os.getenv("BLUETOOTH_JETSON_ADDRESS", "192.168.4.100"),
                os.getenv("BLUETOOTH_NETWORK_INTERFACE", ""),
            ),
            "BLUETOOTH_JETSON_ADDRESS": os.getenv("BLUETOOTH_JETSON_ADDRESS", "192.168.4.100"),
            "BLUETOOTH_DIAGNOSTIC_INTERVAL_SECONDS": os.getenv(
                "BLUETOOTH_DIAGNOSTIC_INTERVAL_SECONDS", "5"
            ),
            "BLUETOOTH_CONTROL_PORT": os.getenv("BLUETOOTH_CONTROL_PORT", "5001"),
            "BLUETOOTH_CONTROL_POLL_SECONDS": os.getenv("BLUETOOTH_CONTROL_POLL_SECONDS", "0.5"),
            "BLUETOOTH_CONTROL_TIMEOUT_SECONDS": os.getenv("BLUETOOTH_CONTROL_TIMEOUT_SECONDS", "10"),
            "BLUETOOTH_TIME_SYNC_INTERVAL_SECONDS": os.getenv("BLUETOOTH_TIME_SYNC_INTERVAL_SECONDS", "5"),
            "BLUETOOTH_TIME_SYNC_MAX_AGE_SECONDS": os.getenv("BLUETOOTH_TIME_SYNC_MAX_AGE_SECONDS", "30"),
            "BLUETOOTH_TIME_SYNC_MAX_RTT_MS": os.getenv("BLUETOOTH_TIME_SYNC_MAX_RTT_MS", "500"),
            "BLUETOOTH_TIME_SYNC_REQUEST_TIMEOUT_SECONDS": os.getenv("BLUETOOTH_TIME_SYNC_REQUEST_TIMEOUT_SECONDS", "2"),
            "BLUETOOTH_TIME_SYNC_MAX_OFFSET_JUMP_MS": os.getenv("BLUETOOTH_TIME_SYNC_MAX_OFFSET_JUMP_MS", "100"),
        })
        for name in (
            "BLUETOOTH_QUEUE_SIZE",
            "BLUETOOTH_HTTP_TIMEOUT_SECONDS",
            "BLUETOOTH_SOURCE_PREFIX",
        ):
            if os.getenv(name):
                bluetooth_environment[name] = os.environ[name]
        components.append(Component(
            name="bluetooth",
            command=[sys.executable, "-u", "-m", "bluetooth.bluetooth_edge_agent"],
            environment=bluetooth_environment,
        ))

    return components
