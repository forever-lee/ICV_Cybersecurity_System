import json
import os
import sys
import unittest


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from backend.cockpit.vector import canoe_can_bridge as bridge


class FakeResponse:
    def __init__(self, status=202):
        self.status = status

    def getcode(self):
        return self.status

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False


class UdpPayloadParsingTests(unittest.TestCase):
    def test_parses_single_frame_and_adds_defaults(self):
        frames = bridge.prepare_udp_frames(
            b'{"can_id":"0x2F9","signals":{"HU_ACDEFAdjustReq":2}}',
            captured_at_ms=1781100000123,
        )

        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0]["can_id"], "0x2F9")
        self.assertEqual(frames[0]["captured_at_ms"], 1781100000123)
        self.assertEqual(frames[0]["source"], "CANoe-UDP")

    def test_parses_batch_and_preserves_supplied_metadata(self):
        payload = {
            "frames": [
                {"can_id": "0x2F9", "captured_at_ms": 100, "source": "CAPL"},
                {"can_id": "0x330"},
            ]
        }

        frames = bridge.prepare_udp_frames(json.dumps(payload), captured_at_ms=200)

        self.assertEqual(frames[0]["captured_at_ms"], 100)
        self.assertEqual(frames[0]["source"], "CAPL")
        self.assertEqual(frames[1]["captured_at_ms"], 200)
        self.assertEqual(frames[1]["source"], "CANoe-UDP")

    def test_parses_json_lines(self):
        frames = bridge.prepare_udp_frames(
            '{"can_id":"0x2F9"}\n\n{"can_id":"0x330"}\n',
            captured_at_ms=300,
        )

        self.assertEqual([frame["can_id"] for frame in frames], ["0x2F9", "0x330"])
        self.assertEqual([frame["captured_at_ms"] for frame in frames], [300, 300])


class CloudForwardingTests(unittest.TestCase):
    def test_posts_to_vehicle_cockpit_can_with_bearer_auth(self):
        calls = []

        def fake_open(http_request, timeout):
            calls.append((http_request, timeout))
            return FakeResponse()

        frame = {"can_id": "0x330", "captured_at_ms": 123, "source": "CANoe-UDP"}
        status = bridge.post_frames(
            [frame],
            cloud_http_url="http://127.0.0.1:8001/",
            vehicle_id="VHC 001",
            ingest_token="test-token",
            timeout=2.5,
            opener=fake_open,
        )

        self.assertEqual(status, 202)
        self.assertEqual(len(calls), 1)
        http_request, timeout = calls[0]
        self.assertEqual(
            http_request.full_url,
            "http://127.0.0.1:8001/api/vehicles/VHC%20001/cockpit/can",
        )
        self.assertEqual(http_request.get_header("Authorization"), "Bearer test-token")
        self.assertEqual(http_request.get_header("Content-type"), "application/json; charset=utf-8")
        self.assertEqual(json.loads(http_request.data.decode("utf-8")), frame)
        self.assertEqual(timeout, 2.5)

    def test_posts_multiple_frames_as_batch(self):
        bodies = []

        def fake_open(http_request, timeout):
            bodies.append(json.loads(http_request.data.decode("utf-8")))
            return FakeResponse(200)

        frames = [{"can_id": "0x2F9"}, {"can_id": "0x330"}]
        bridge.post_frames(frames, ingest_token="token", opener=fake_open)

        self.assertEqual(bodies, [{"frames": frames}])


class FrontDefrostTestSequenceTests(unittest.TestCase):
    def test_sequence_cycles_real_tms_front_defrost_mapping(self):
        frames = bridge.make_test_frames(10, start_ms=1000)

        observed = []
        for frame in frames:
            signal_name, signal = next(iter(frame["signals"].items()))
            observed.append((frame["can_id"], signal_name, signal["raw_value"], signal["text"]))

        self.assertEqual(
            observed,
            [
                ("0x32C", "TMSOperMod", 1, "Standby"),
                ("0x330", "AC_SystemFailureFlag", 0, "Not Failure"),
                ("0x2F9", "HU_ACDEFAdjustReq", 2, "On"),
                ("0x330", "AC_FrontDefrosterSwitch", 1, "Active"),
                ("0x330", "AC_FrontDefrosterSwitch", 1, "Active"),
                ("0x2F9", "HU_ACDEFAdjustReq", 1, "Off"),
                ("0x330", "AC_FrontDefrosterSwitch", 0, "Inactive"),
                ("0x330", "AC_FrontDefrosterSwitch", 0, "Inactive"),
                ("0x32C", "TMSOperMod", 1, "Standby"),
                ("0x330", "AC_SystemFailureFlag", 0, "Not Failure"),
            ],
        )
        self.assertEqual(
            [frame["captured_at_ms"] for frame in frames],
            [1000, 1100, 1200, 1300, 1400, 1500, 1600, 1700, 1800, 1900],
        )
        self.assertTrue(all(frame["source"] == "CANoe-UDP" for frame in frames))
        self.assertTrue(all(frame["test"] for frame in frames))


if __name__ == "__main__":
    unittest.main()
