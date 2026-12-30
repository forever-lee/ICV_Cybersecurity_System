import struct
import unittest
from unittest.mock import patch

from jetson_edge.cockpit.run_cockpit_jetson import FrameBatch, frame_command, frame_pts_us


def box(kind, payload):
    return struct.pack(">I4s", 8 + len(payload), kind) + payload


def sample(ticks, offset=None, count=1):
    tfdt = box(b"tfdt", struct.pack(">IQ", 1 << 24, ticks))
    if offset is None:
        trun = struct.pack(">II", 0, count)
    else:
        trun = struct.pack(">II", 0x01000F05, count) + bytes(20) + struct.pack(">i", offset)
    traf = box(b"traf", tfdt + box(b"trun", trun))
    return box(b"moof", traf) + box(b"mdat", b"unchanged video bytes")


class JetsonTimeTests(unittest.TestCase):
    def test_pts_includes_signed_composition_time(self):
        self.assertEqual(frame_pts_us(sample(90000, -9000)), 900000)
        self.assertEqual(frame_pts_us(sample(3000)), 33333)
        with self.assertRaises(ValueError):
            frame_pts_us(sample(123, count=2))
        with self.assertRaises(ValueError):
            frame_pts_us(b"invalid MP4")

    def test_batch_preserves_distinct_timestamps_and_encoded_payload(self):
        sent = []
        batch = FrameBatch(sent.append, 100)
        a, b, c = sample(0), sample(4500), sample(9000)
        now = 1726000000000
        with patch("jetson_edge.cockpit.run_cockpit_jetson.time.time_ns", side_effect=[
            (now + ms) * 1000000 for ms in (0, 57, 115)
        ]):
            for fragment in (a, b, c):
                batch.feed(fragment)
        self.assertEqual(len(sent), 1)
        self.assertEqual(struct.unpack_from(">I4s4sQQQQ", sent[0]),
                         (44, b"free", b"ICV1", 0, now, 50000, now + 57))
        self.assertEqual(sent[0][44:], a + b)
        self.assertEqual(batch.rows, [(100000, now + 115)])

    def test_command_keeps_codec_and_clones_arguments(self):
        original = ["ffmpeg", "-c:v", "copy", "-frag_duration", "1000000",
                    "-video_track_timescale", "90000", "-f", "mp4", "pipe:1"]
        command = frame_command(original)
        self.assertEqual(command[1:5], ["-c:v", "copy", "-frag_duration", "1"])
        self.assertEqual(command[-5:], ["-flush_packets", "1", "-f", "mp4", "pipe:1"])
        self.assertEqual(original[4], "1000000")
