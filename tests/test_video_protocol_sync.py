"""Both independently deployed video endpoints must speak the same wire format."""

from pathlib import Path


def test_video_stream_protocol_copies_match():
    root = Path(__file__).resolve().parents[1]
    cloud = root / "backend" / "video" / "video_stream_protocol.py"
    edge = root / "jetson_edge" / "video" / "video_stream_protocol.py"
    assert cloud.read_bytes() == edge.read_bytes()
