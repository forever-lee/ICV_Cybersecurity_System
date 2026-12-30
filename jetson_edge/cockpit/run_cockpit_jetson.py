"""EV460 cockpit launcher. Stamp each remuxed video frame on the Jetson.

Uses the existing RTSP / WebSocket settings and preserves the video bitstream.
Time is the Jetson's receipt of a complete FFmpeg fragment, not exposure time.
"""
import struct
import time


def child(data, tag):
    """Locate one ordinary FFmpeg box, without scanning compressed video."""
    while len(data) >= 8:
        size, kind = struct.unpack_from(">I4s", data)
        if size < 8 or size > len(data):
            break
        if kind == tag:
            return data[8:size]
        data = data[size:]
    raise ValueError("Missing or invalid MP4 box %r" % tag)


def frame_pts_us(fragment):
    """Presentation timestamp for a single 90 kHz video sample, in microseconds."""
    traf = child(child(memoryview(fragment), b"moof"), b"traf")
    tfdt = child(traf, b"tfdt")
    ticks = struct.unpack_from(">Q" if tfdt[0] == 1 else ">I", tfdt, 4)[0]
    run = child(traf, b"trun")
    flags, count = struct.unpack_from(">II", run)
    if count != 1:
        raise ValueError("Cockpit timing needs one sample per fragment")
    if flags & 0x800:
        pos = 8 + 4 * sum(bool(flags & flag) for flag in (1, 4, 0x100, 0x200, 0x400))
        ticks += struct.unpack_from(">i" if run[0] == 1 else ">I", run, pos)[0]
    return round(ticks * 1000000 / 90000)


def timed_payload(rows, fragments):
    # Standard ignorable free box. Each pair is (media PTS us, Unix time ms).
    header = struct.pack(">I4s4s", 12 + 16 * len(rows), b"free", b"ICV1")
    return b"".join([header] + [struct.pack(">QQ", *row) for row in rows] + fragments)


class FrameBatch:
    def __init__(self, emit, segment_ms):
        self.emit = emit
        self.limit_us = segment_ms * 1000
        self.rows = []
        self.fragments = []

    def feed(self, fragment):
        at_ms = time.time_ns() // 1000000
        pts = frame_pts_us(fragment)
        # Batch for the original uplink cadence AFTER recording individual times.
        if self.rows and (pts - self.rows[0][0] >= self.limit_us or len(self.rows) >= 200):
            self.emit(timed_payload(self.rows, self.fragments))
            self.rows.clear()
            self.fragments.clear()
        self.rows.append((pts, at_ms))
        self.fragments.append(fragment)


def frame_command(command):
    args = list(command)
    if args[args.index("-video_track_timescale") + 1] != "90000":
        raise ValueError("Unexpected FFmpeg video time base")
    # One microsecond forces a separate moof/mdat for each camera frame.
    args[args.index("-frag_duration") + 1] = "1"
    args[-3:-3] = ["-flush_packets", "1"]
    return args


def main():
    from video import run_vehicle_jetson as board
    if board.VIDEO_MODE != "copy":
        raise SystemExit("座舱逐帧计时需要 VIDEO_MODE=copy")
    from video import h264_vehicle_agent as agent
    original_command = agent.build_command
    original_parser = agent.Mp4BoxParser

    def parser(on_init, on_fragment):
        batch = FrameBatch(on_fragment, board.H264_SEGMENT_MS)
        return original_parser(on_init, batch.feed)

    # Scope both hooks to this entry point. Other launchers remain unchanged.
    try:
        agent.build_command = lambda *a, **kw: frame_command(original_command(*a, **kw))
        agent.Mp4BoxParser = parser
        return board.main()
    finally:
        agent.build_command = original_command
        agent.Mp4BoxParser = original_parser


if __name__ == "__main__":
    raise SystemExit(main())
