"""build navigation components for the Jetson supervisor."""

import os
import sys


def build_navigation_components(Component, enabled, common_cloud_environment, edge_vehicle_id, NAVIGATION_FILE, NAVIGATION_UPLOADER_PATH):
    components = []
    gps_enabled = enabled("GPS_ENABLED")
    if gps_enabled:
        components.append(Component(
            name="gps",
            command=[
                sys.executable, "-u", "-m", "navigation.navigation_gps",
                "--mode", "serial",
                "--nmea-device", os.getenv("GPS_DEVICE", "/dev/ttyTHS1"),
                "--nmea-baud", os.getenv("GPS_BAUD", "38400"),
                "--output", str(NAVIGATION_FILE),
            ],
            environment=dict(common_cloud_environment),
        ))

    ip_navigation_fallback_enabled = enabled("NAVIGATION_IP_FALLBACK_ENABLED")
    navigation_uploader_default = (
        "1" if gps_enabled or ip_navigation_fallback_enabled else "0"
    )
    if enabled("NAVIGATION_UPLOADER_ENABLED", navigation_uploader_default):
        if not NAVIGATION_UPLOADER_PATH.is_file():
            raise SystemExit("缺少导航上传程序：{}".format(NAVIGATION_UPLOADER_PATH))
        navigation_environment = dict(common_cloud_environment)
        navigation_environment.update({
            "VEHICLE_ID": edge_vehicle_id,
            "VEHICLE_NAVIGATION_FILE": str(NAVIGATION_FILE),
            "NAVIGATION_UPLOAD_INTERVAL_SECONDS": os.getenv(
                "NAVIGATION_UPLOAD_INTERVAL_SECONDS", "1"
            ),
            "NAVIGATION_HTTP_TIMEOUT_SECONDS": os.getenv(
                "NAVIGATION_HTTP_TIMEOUT_SECONDS", "5"
            ),
        })
        for name in (
            "NAVIGATION_IP_FALLBACK_ENABLED",
            "NAVIGATION_IP_GEO_URL",
            "NAVIGATION_IP_FALLBACK_AFTER_SECONDS",
            "NAVIGATION_IP_GEO_REFRESH_SECONDS",
            "NAVIGATION_IP_FALLBACK_UPLOAD_SECONDS",
            "NAVIGATION_IP_GEO_ACCURACY_M",
            "IPINFO_TOKEN",
        ):
            if os.getenv(name):
                navigation_environment[name] = os.environ[name]
        components.append(Component(
            name="navigation_uploader",
            command=[sys.executable, "-u", "-m", "navigation.navigation_uploader"],
            environment=navigation_environment,
        ))

    return components
