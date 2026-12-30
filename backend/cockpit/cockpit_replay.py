"""Independent action review for a pair of EV460 recordings without a common clock."""

import hashlib
import json
from pathlib import Path


PROFILE = Path(__file__).parent / "cockpit_results" / "ev460-replay.json"


def _matches(path, marker):
    if not path.is_file() or path.stat().st_size != marker["size"]:
        return False
    return hashlib.sha256(path.read_bytes()).hexdigest() == marker["sha256"]


def change_time(frames, ordinal):
    """Count changes of the three switch fields, never search for a passing value."""
    previous = None
    channel = None
    count = 0
    for frame in frames:
        if frame["can_id"] != "0x330":
            continue
        if channel is None:
            channel = frame["channel"]
        if frame["channel"] != channel:
            return None
        current = int(frame["data_hex"].split()[2], 16) & 0x3F
        if previous is not None and current != previous:
            count += 1
            if count == ordinal:
                return frame["offset_ms"]
        previous = current
    return None


def action_window(replay, feature_id, video_dir, log_dir):
    """Offer a separate, non-synchronized review only for the annotated files."""
    if replay.get("sampled") or not replay.get("frames"):
        return None
    try:
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        log = profile["log"]
        if feature_id not in profile["order"] or replay["source_file"]["name"] != log["name"]:
            return None
        if not _matches(log_dir / log["name"], log):
            return None
        videos = [name for name, marker in profile["videos"].items()
                  if _matches(video_dir / name, marker)]
        ordinal = profile["order"].index(feature_id) + 1
        time_ms = change_time(replay["frames"], ordinal)
        if not videos or time_ms is None:
            return None
        end_ms = time_ms + profile["after_change_ms"]
        if end_ms > replay["frames"][-1]["offset_ms"]:
            return None
        return {"videos": videos, "ordinal": ordinal, "change_ms": time_ms, "end_ms": end_ms}
    except (OSError, KeyError, ValueError, IndexError, TypeError):
        # An unavailable review must not prevent ordinary synchronized playback.
        return None
