"""Cockpit ingest and Vector collector tests. No driver or physical CAN bus required."""
import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import server
from backend.cockpit import cockpit_can
from backend.cockpit.vector.canoe_can_bridge import FrameUploader
from backend.cockpit.vector.cockpit_vector_monitor import LiveUpload, monitor, vector_frame


def message(can_id=0x330, **kwargs):
    params = dict(timestamp=1780000000.123456, arbitration_id=can_id,
                  data=b"\x00\x20\x2a\x00\x02\x3e\x40\x71", is_rx=True,
                  is_error_frame=False, is_remote_frame=False,
                  is_extended_id=can_id > 0x7ff, is_fd=False)
    return SimpleNamespace(**dict(params, **kwargs))


class VectorTests(unittest.TestCase):
    def test_monitor_receives_all_data_ids_in_order_and_never_sends(self):
        bus = Mock()
        bus.recv.side_effect = [message(0x1D1), message(is_remote_frame=True),
                                message(0x228), message(is_error_frame=True),
                                message(0x330), message(0x18FF10AB), KeyboardInterrupt()]
        backend = Mock()
        upload = LiveUpload(backend)
        with self.assertRaises(KeyboardInterrupt):
            monitor(bus, upload, 2)
        frames = [f for call in backend.post.call_args_list for f in call.args[0]]
        self.assertEqual([f["can_id"] for f in frames], ["0x1D1", "0x228", "0x330", "0x18FF10AB"])
        self.assertEqual([f["sequence"] for f in frames], [1, 2, 3, 4])
        self.assertEqual(len({f["capture_id"] for f in frames}), 1)
        self.assertEqual(frames[0]["channel"], "2")
        self.assertEqual(upload.sent, 4)
        self.assertFalse(upload.thread.is_alive())
        bus.send.assert_not_called()
        backend.close.assert_called_once()

    def test_decode_and_reject_invalid_metadata(self):
        raw = vector_frame(message(), "a", 4, 0)
        decoded = cockpit_can.normalize_cockpit_can_frame(raw)
        self.assertEqual(decoded["captured_at_us"], 1780000000123456)
        self.assertEqual(decoded["source_sequence"], 4)
        self.assertEqual(decoded["signals"]["ACSelfDrying"]["raw_value"], 2)
        ext = cockpit_can.normalize_cockpit_can_frame(dict(raw, is_extended_id=True))
        self.assertFalse(ext["signals"])
        for change in (dict(is_rx=1), dict(is_fd="false"), dict(captured_at_us=1),
                       dict(can_id="0xABC"), dict(sequence=None)):
            with self.subTest(change=change), self.assertRaises(server.HTTPException):
                cockpit_can.normalize_cockpit_can_frame(dict(raw, **change))

    def test_queue_bounds_and_batch_size(self):
        upload = LiveUpload(Mock(), capacity=101)
        for n in range(110):
            upload.submit(n)
        upload.stopping.set()
        self.assertEqual(upload.batch(), list(range(9, 109)))
        self.assertEqual(upload.batch(), [109])
        self.assertEqual(upload.dropped, 9)
        with patch("backend.cockpit.vector.cockpit_vector_monitor.time.monotonic", return_value=100):
            upload.submit(111)
        with patch("backend.cockpit.vector.cockpit_vector_monitor.time.monotonic", return_value=102):
            self.assertFalse(upload.batch())
        self.assertEqual(upload.dropped, 10)

    def test_upload_uses_authenticated_compact_ack(self):
        uploader = FrameUploader("https://example.invalid/base", "VHC-001", "fixture")
        uploader.connection = Mock()
        reply = uploader.connection.getresponse.return_value
        reply.status = 200
        reply.read.return_value = b'{"accepted":true,"accepted_count":1}'
        frames = [vector_frame(message(), "a", 1, 0)]
        uploader.post(frames)
        method, path, data, headers = uploader.connection.request.call_args.args
        self.assertEqual((method, path), ("POST", "/base/api/vehicles/VHC-001/cockpit/can"))
        self.assertEqual(json.loads(data), frames[0])
        self.assertEqual(headers["Prefer"], "return=minimal")
        self.assertEqual(headers["Authorization"], "Bearer fixture")
        with self.assertRaises(RuntimeError):
            uploader.post(frames * 2)
        reply.status = 401
        with self.assertRaisesRegex(RuntimeError, "401"):
            uploader.post(frames)
        self.assertEqual(uploader.connection.close.call_count, 2)


class CockpitStreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_compact_ack_delta_and_legacy_history(self):
        state = server.VehicleState("TEST")
        frames = [vector_frame(message(), "a", n, 0) for n in range(1, 101)]
        async def body():
            return json.dumps({"frames": frames}).encode()
        request = SimpleNamespace(headers={"authorization": "Bearer fixture",
                                           "prefer": "return=minimal"}, body=body)
        with patch.object(server, "INGEST_TOKEN", "fixture"), patch.object(server.registry, "get", return_value=state):
            result = await server.cockpit.ingest_cockpit_can("TEST", request)
        self.assertEqual(result, {"accepted": True, "accepted_count": 100, "last_sequence": 100})
        self.assertEqual([f["sequence"] for f in state.cockpit_can_delta(0)["frames"]], list(range(1, 101)))
        self.assertEqual(len(state.cockpit_can_snapshot(24)["history"]), 24)
        self.assertEqual(state.cockpit_can_delta(100)["frames"], [])

    async def test_resume_overflow_in_order_and_idle_disconnect(self):
        state = server.VehicleState("TEST")
        for n in range(4300):
            cockpit_can.record_cockpit_can_frame(state, {"received_at_ms": server.now_ms()})
        self.assertEqual(len(state.cockpit_can_snapshot()["history"]), 120)
        packets = []
        done = asyncio.Event()
        async def receive():
            await done.wait()
            return {"type": "websocket.disconnect"}
        async def send(packet):
            packets.append(packet)
            if not packet["backlog"]:
                done.set()
        sock = SimpleNamespace(query_params={"stream": "1", "after": "0", "stream_id": state.cockpit_can_stream_id},
                               receive=receive, send_json=send, accept=AsyncMock(),
                               client_state=server.WebSocketState.CONNECTED)
        with patch.object(server, "DASHBOARD_ACCESS_TOKEN", ""), patch.object(server.registry, "get", return_value=state):
            await asyncio.wait_for(server.cockpit.cockpit_can_socket(sock, "TEST"), timeout=2)
        self.assertEqual(packets[0]["missed"], 204)
        self.assertTrue(all(len(p["frames"]) <= 256 for p in packets))
        self.assertEqual([f["sequence"] for p in packets for f in p["frames"]], list(range(205, 4301)))


if __name__ == "__main__":
    unittest.main()
