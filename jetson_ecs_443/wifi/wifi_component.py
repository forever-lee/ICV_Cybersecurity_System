"""build wifi components for the Jetson supervisor."""

import os
import sys


def build_wifi_components(Component, enabled, common_cloud_environment, edge_vehicle_id, interface_for_address):
    components = []
    if enabled("WIFI_ENABLED"):
        wifi_environment = dict(common_cloud_environment)
        wifi_environment.update({
            "WIFI_UDP_HOST": os.getenv(
                "WIFI_UDP_HOST", os.getenv("WIFI_JETSON_ADDRESS", "192.168.4.100")
            ),
            "WIFI_UDP_PORT": os.getenv("WIFI_UDP_PORT", "6001"),
            "WIFI_DEVICE_HOST": os.getenv("WIFI_DEVICE_HOST", "192.168.4.201"),
            "WIFI_NETWORK_INTERFACE": interface_for_address(
                os.getenv("WIFI_JETSON_ADDRESS", "192.168.4.100"),
                os.getenv("WIFI_NETWORK_INTERFACE", ""),
            ),
            "WIFI_JETSON_ADDRESS": os.getenv("WIFI_JETSON_ADDRESS", "192.168.4.100"),
            "WIFI_DIAGNOSTIC_INTERVAL_SECONDS": os.getenv(
                "WIFI_DIAGNOSTIC_INTERVAL_SECONDS", "5"
            ),
            "VEHICLE_ID": os.getenv(
                "WIFI_VEHICLE_ID", edge_vehicle_id
            ),
        })
        components.append(Component(
            name="wifi",
            command=[sys.executable, "-u", "-m", "wifi.WiFi_Module"],
            environment=wifi_environment,
        ))

    return components
