"""Route public video and non-video traffic by the actual local listener port."""

import os

DATA_LOCAL_PORT = int(os.getenv("DATA_LOCAL_PORT", "8001"))
VIDEO_LOCAL_PORT = int(os.getenv("VIDEO_LOCAL_PORT", "8002"))
VIDEO_WS_PREFIXES = (
    "/ws/ingest-fmp4/", "/ws/live-fmp4/", "/ws/public/live-fmp4/",
    "/ws/ingest/", "/ws/live/",
)


def tunnel_route_allowed(local_port, path):
    """The two public listeners expose disjoint route sets."""
    video_path = path.startswith(VIDEO_WS_PREFIXES)
    if local_port == VIDEO_LOCAL_PORT:
        return video_path
    if local_port == DATA_LOCAL_PORT:
        return not video_path
    return False  # Unknown listeners fail closed.
