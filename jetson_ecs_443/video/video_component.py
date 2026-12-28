"""build video components for the Jetson supervisor."""

import os
import sys


def build_video_components(Component, enabled, common_cloud_environment, edge_vehicle_id, NAVIGATION_FILE, configured_cameras, reachable_camera_indexes):
    components = []
    common_vehicle_environment = dict(common_cloud_environment)
    common_vehicle_environment.update({
        "VIDEO_MODE": os.getenv("VIDEO_MODE", "copy"),
        "RTSP_CODEC": os.getenv("RTSP_CODEC", "h265"),
        "VEHICLE_NAVIGATION_FILE": str(NAVIGATION_FILE),
    })
    for name in (
        "VIDEO_BUFFER_SECONDS",
        "VIDEO_SEND_TIMEOUT",
        "VIDEO_WS_OPEN_TIMEOUT_SECONDS",
        "VIDEO_WS_PING_INTERVAL_SECONDS",
        "VIDEO_WS_PING_TIMEOUT_SECONDS",
        "VIDEO_FRAGMENT_STALL_TIMEOUT_SECONDS",
        "VIDEO_FRAGMENT_STARTUP_TIMEOUT_SECONDS",
    ):
        if os.getenv(name):
            common_vehicle_environment[name] = os.environ[name]

    cameras = configured_cameras()
    for index, (name, camera_id, rtsp_url) in enumerate(cameras, start=1):
        if not enabled("CAMERA_{}_ENABLED".format(index)):
            continue
        if (
            reachable_camera_indexes is not None
            and index not in reachable_camera_indexes
        ):
            print(
                "[CAMERA SKIP] {} RTSP endpoint is unreachable: {}".format(
                    camera_id, rtsp_url
                )
            )
            continue
        print("[CAMERA SELECT] {} -> {}".format(camera_id, rtsp_url))
        environment = dict(common_vehicle_environment)
        environment.update({"VEHICLE_ID": edge_vehicle_id, "CAMERA_ID": camera_id, "RTSP_URL": rtsp_url})
        components.append(Component(
            name=name,
            command=[sys.executable, "-u", "-m", "video.run_vehicle_jetson"],
            environment=environment,
        ))
    return components
