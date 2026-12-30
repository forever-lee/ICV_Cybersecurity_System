import json
import unittest
from unittest import mock

import server
from backend.cockpit import cockpit_can


class FakeRequest:
    def __init__(self, payload, token=None, body=None, content_length=None):
        self._body = body if body is not None else json.dumps(payload).encode("utf-8")
        self.headers = {
            "authorization": "Bearer {}".format(token or server.INGEST_TOKEN),
            "content-length": str(len(self._body) if content_length is None else content_length),
        }

    async def body(self):
        return self._body


class CockpitCanApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        server.registry.vehicles.clear()

    async def test_accepts_and_normalizes_a_decoded_can_frame(self):
        response = await server.cockpit.ingest_cockpit_can(
            "vhc-001",
            FakeRequest({
                "can_id": "2f9",
                "message_name": "HU_TMS_Command",
                "channel": "CAN1",
                "source": "CANoe",
                "captured_at_ms": 1780000000123,
                "cycle_ms": 100,
                "data": [2, 0, 0, 0, 0, 0, 0, 0],
                "signals": {
                    "HU_ACDEFAdjustReq": {
                        "raw_value": 2,
                        "physical_value": 1,
                        "enum_text": "开启",
                        "quality": "good",
                    },
                },
            }),
        )

        self.assertTrue(response["accepted"])
        self.assertEqual(response["accepted_count"], 1)
        frame = response["latest"]
        self.assertEqual(frame["can_id"], "0x2F9")
        self.assertEqual(frame["message_id"], "0x2F9")
        self.assertEqual(frame["data_hex"], "02 00 00 00 00 00 00 00")
        self.assertEqual(frame["dlc"], 8)
        self.assertFalse(frame["is_extended_id"])
        signal = frame["signals"]["HU_ACDEFAdjustReq"]
        self.assertEqual(signal["raw_value"], 2)
        self.assertEqual(signal["physical_value"], 1)
        self.assertEqual(signal["value"], 1)
        self.assertEqual(signal["text"], "开启")
        self.assertEqual(signal["quality"], "valid")
        self.assertEqual(response["cockpit_can"]["status"], "online")
        get_response = await server.cockpit.cockpit_can_snapshot("VHC-001")
        self.assertEqual(get_response["vehicle_id"], "VHC-001")
        self.assertEqual(get_response["cockpit_can"]["latest"]["can_id"], "0x2F9")

    async def test_decodes_real_car_0x330_data_byte_two_fields(self):
        response = await server.cockpit.ingest_cockpit_can(
            "VHC-001",
            FakeRequest({
                "can_id": "0x330",
                "data_hex": "00 20 2A 00 02 3E 40 71",
                "message_name": "AC_Settings_Status",
            }),
        )

        frame = response["latest"]
        self.assertEqual(frame["data_hex"], "00 20 2A 00 02 3E 40 71")
        self.assertEqual(frame["signals"]["UnlockActiveVentilation"]["raw_value"], 2)
        self.assertEqual(frame["signals"]["UnlockWindowVentilation"]["raw_value"], 2)
        self.assertEqual(frame["signals"]["ACSelfDrying"]["raw_value"], 2)
        self.assertEqual(frame["signals"]["ACSelfDrying"]["text"], "开启")

    async def test_accepts_signal_name_shorthand(self):
        response = await server.cockpit.ingest_cockpit_can(
            "VHC-001",
            FakeRequest({
                "message_id": 0x330,
                "message_name": "TMS_Status",
                "data_hex": "01 00",
                "signal_name": "AC_FrontDefrosterSwitch",
                "raw_value": 1,
                "physical_value": 1,
                "text": "开启",
            }),
        )

        frame = response["latest"]
        self.assertEqual(frame["can_id"], "0x330")
        self.assertEqual(frame["channel"], "CAN1")
        self.assertEqual(frame["source"], "CANoe")
        self.assertEqual(
            frame["signals"]["AC_FrontDefrosterSwitch"]["physical_value"], 1,
        )

    async def test_accepts_decoded_only_bridge_test_frames(self):
        response = await server.cockpit.ingest_cockpit_can(
            "VHC-001",
            FakeRequest({
                "can_id": "0x2F9",
                "message_name": "HU_TMS_Command",
                "channel": "CAN1",
                "source": "CANoe-UDP",
                "dlc": 8,
                "signals": {
                    "HU_ACDEFAdjustReq": {
                        "raw_value": 2,
                        "physical_value": 1,
                        "text": "开启",
                        "quality": "valid",
                    },
                },
                "test": True,
                "test_sequence": 0,
            }),
        )

        frame = response["latest"]
        self.assertEqual(frame["data_hex"], "")
        self.assertEqual(frame["dlc"], 8)
        self.assertTrue(frame["test"])
        self.assertEqual(frame["test_sequence"], 0)
        self.assertEqual(frame["signals"]["HU_ACDEFAdjustReq"]["raw_value"], 2)

        shorthand = await server.cockpit.ingest_cockpit_can(
            "VHC-001",
            FakeRequest({
                "can_id": "0x330",
                "signal_name": "AC_FrontDefrosterSwitch",
                "raw_value": 1,
            }),
        )
        self.assertEqual(shorthand["latest"]["data_hex"], "")
        self.assertEqual(shorthand["latest"]["dlc"], 0)
        self.assertFalse(shorthand["latest"]["test"])

        invalid_payloads = [
            {"can_id": "0x330"},
            {"can_id": "0x330", "signals": {}},
            {"can_id": "0x330", "signals": {"Switch": 1}, "test": 1},
            {"can_id": "0x330", "signals": {"Switch": 1}, "test_sequence": -1},
        ]
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(server.HTTPException) as context:
                    await server.cockpit.ingest_cockpit_can("VHC-001", FakeRequest(payload))
                self.assertEqual(context.exception.status_code, 400)

    async def test_batch_is_atomic_and_retains_more_than_sixty_history_frames(self):
        frames = [
            {
                "can_id": "0x330",
                "data": [index],
                "signals": {"AC_FrontDefrosterSwitch": index % 2},
            }
            for index in range(65)
        ]
        response = await server.cockpit.ingest_cockpit_can(
            "VHC-001", FakeRequest({"frames": frames}),
        )

        snapshot = response["cockpit_can"]
        self.assertEqual(response["accepted_count"], 65)
        self.assertEqual(snapshot["frame_count"], 65)
        self.assertEqual(len(snapshot["history"]), 65)
        self.assertGreaterEqual(server.registry.get("VHC-001").cockpit_can_history.maxlen, 60)
        self.assertEqual(snapshot["history"][0]["sequence"], 65)
        self.assertEqual(snapshot["history"][-1]["sequence"], 1)
        compact_snapshot = server.registry.get("VHC-001").cockpit_can_snapshot(history_limit=24)
        self.assertEqual(len(compact_snapshot["history"]), 24)
        self.assertEqual(compact_snapshot["history"][0]["sequence"], 65)

    async def test_rejects_invalid_ids_and_bytes_without_partial_batch_writes(self):
        invalid_frames = [
            {"can_id": "XYZ", "data": [0]},
            {"can_id": "0x20000000", "data": [0]},
            {"can_id": "0x330", "data": [256]},
            {"can_id": "0x330", "data_hex": "001"},
        ]
        for frame in invalid_frames:
            with self.subTest(frame=frame):
                with self.assertRaises(server.HTTPException) as context:
                    await server.cockpit.ingest_cockpit_can("VHC-001", FakeRequest(frame))
                self.assertEqual(context.exception.status_code, 400)

        batch = {
            "frames": [
                {"can_id": "0x330", "data": [1]},
                {"can_id": "invalid", "data": [1]},
            ],
        }
        with self.assertRaises(server.HTTPException):
            await server.cockpit.ingest_cockpit_can("VHC-001", FakeRequest(batch))
        self.assertEqual(server.registry.get("VHC-001").cockpit_can_sequence, 0)

    async def test_rejects_oversized_batches_payloads_and_bad_tokens(self):
        frame = {"can_id": "0x330", "data": [0]}
        with self.assertRaises(server.HTTPException) as batch_error:
            await server.cockpit.ingest_cockpit_can(
                "VHC-001", FakeRequest({"frames": [frame] * 101}),
            )
        self.assertEqual(batch_error.exception.status_code, 413)

        oversized_body = b"{" + b" " * cockpit_can.MAX_CAN_PAYLOAD_BYTES + b"}"
        with self.assertRaises(server.HTTPException) as payload_error:
            await server.cockpit.ingest_cockpit_can(
                "VHC-001", FakeRequest({}, body=oversized_body),
            )
        self.assertEqual(payload_error.exception.status_code, 413)

        with self.assertRaises(server.HTTPException) as auth_error:
            await server.cockpit.ingest_cockpit_can(
                "VHC-001", FakeRequest(frame, token="wrong-token"),
            )
        self.assertEqual(auth_error.exception.status_code, 401)

    def test_snapshot_transitions_from_online_to_expired(self):
        state = server.VehicleState("VHC-001")
        frame = cockpit_can.normalize_cockpit_can_frame(
            {"can_id": "0x330", "data": [1]}, received_at_ms=10000,
        )
        cockpit_can.record_cockpit_can_frame(state, frame)

        with mock.patch.object(cockpit_can, "now_ms", return_value=10000):
            self.assertEqual(state.cockpit_can_snapshot()["status"], "online")
        expired_at = 10000 + int(cockpit_can.CAN_OFFLINE_AFTER_SECONDS * 1000) + 1
        with mock.patch.object(cockpit_can, "now_ms", return_value=expired_at):
            snapshot = state.cockpit_can_snapshot()
        self.assertEqual(snapshot["status"], "offline")
        self.assertEqual(snapshot["latest"]["can_id"], "0x330")
        self.assertEqual(snapshot["frame_count"], 1)


if __name__ == "__main__":
    unittest.main()
