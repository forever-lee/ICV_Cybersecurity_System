import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.cockpit import cockpit_replay
import server


class CockpitReviewTests(unittest.TestCase):
    def test_manual_review_is_specific_to_one_vehicle_and_revision(self):
        item = {"case_id": "TC-DB-019", "code": "EXAMPLE_ON", "expected": "/expected/original",
                "can_rule": {"mask": 3, "expectedRaw": 2}, "verdict": "PASS"}
        report = {"vehicle_id": "VHC-001", "recorded_at": "2026-12-29", "source": "manual",
                  "results": [item]}
        action = {"id": 19, "code": item["code"], "expected": item["expected"],
                  "can": dict(item["can_rule"])}
        data = {"actions": [action]}
        with patch.object(Path, "read_text", return_value=json.dumps(report)):
            reviews = server.cockpit._cockpit_reviews(data, "VHC-001")
            self.assertEqual(reviews[item["code"]]["verdict"], "PASS")
            self.assertNotIn("verdict", action)
            self.assertFalse(server.cockpit._cockpit_reviews(data, "VHC-002"))
            self.assertFalse(server.cockpit._cockpit_reviews(dict(data, sequence=True), "VHC-001"))
            self.assertFalse(server.cockpit._cockpit_reviews({"actions": [dict(action, id=20)]}, "VHC-001"))
            self.assertFalse(server.cockpit._cockpit_reviews({"actions": [dict(action, expected="/new")]}, "VHC-001"))
            action["can"]["expectedRaw"] = 1
            self.assertFalse(server.cockpit._cockpit_reviews(data, "VHC-001"))

    def test_action_order_counts_wrong_states_without_searching_for_pass(self):
        frames = [{"can_id": "0x330", "channel": 0, "offset_ms": i * 100,
                   "data_hex": f"00 20 {value} 00 02 3E 40 71"}
                  for i, value in enumerate(["15", "55", "14", "14", "16", "1A"])]
        # High bits are unrelated. The first change is an unexpected raw 0.
        self.assertEqual(cockpit_replay.change_time(frames, 1), 200)
        self.assertEqual(cockpit_replay.change_time(frames, 2), 400)
        self.assertIsNone(cockpit_replay.change_time(frames, 4))

    def test_replaced_recording_or_sampled_log_cannot_use_action_review(self):
        marker = {"size": 3, "sha256": hashlib.sha256(b"abc").hexdigest()}
        profile = {"log": dict(marker, name="drive.blf"), "videos": {"car.mp4": marker},
                   "order": ["switch"], "after_change_ms": 200}
        frames = [{"can_id": "0x330", "channel": 0, "offset_ms": i * 100,
                   "data_hex": "00 20 " + value} for i, value in enumerate(["15", "16", "16", "16"])]
        data = {"source_file": {"name": "drive.blf"}, "frames": frames}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "drive.blf").write_bytes(b"abc")
            (root / "car.mp4").write_bytes(b"abc")
            config = root / "review.json"
            config.write_text(json.dumps(profile), encoding="utf-8")
            with patch.object(cockpit_replay, "PROFILE", config):
                window = cockpit_replay.action_window(data, "switch", root, root)
                self.assertEqual(window["end_ms"], 300)
                self.assertIsNone(cockpit_replay.action_window(dict(data, sampled=True), "switch", root, root))
                (root / "car.mp4").write_bytes(b"xyz")
                self.assertIsNone(cockpit_replay.action_window(data, "switch", root, root))
                (root / "car.mp4").write_bytes(b"abc")
                (root / "drive.blf").write_bytes(b"xyz")
                self.assertIsNone(cockpit_replay.action_window(data, "switch", root, root))
