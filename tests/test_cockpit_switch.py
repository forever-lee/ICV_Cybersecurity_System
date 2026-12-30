import base64
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import cv2
import numpy as np

from backend.cockpit import cockpit_hmi_comparison as hmi_comparison
import server
from backend.cockpit.cockpit_switch import inspect_switch, tracking_geometry


class CockpitWorkerExitTests(unittest.TestCase):
    def test_photo_comparison_worker_exits_cleanly(self):
        # The OpenCL cleanup failure appears after Python has returned the score.
        # Run in a fresh process so previous tests cannot initialize OpenCV first.
        program = """
import asyncio
import cv2
import numpy as np
from pathlib import Path
from backend.cockpit.cockpit_hmi_comparison import compare_frames

def photo(name):
    data = np.fromfile(Path('static/reference-library/climate') / name, dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)

def compare():
    result = compare_frames(photo('step-01-system-ready.jpg'),
                            photo('step-02-open-climate.jpg'), switch_photo=True)
    return result.similarity

print(asyncio.run(asyncio.to_thread(compare)), flush=True)
"""
        result = subprocess.run(
            [sys.executable, "-B", "-c", program], cwd=Path(__file__).resolve().parents[1],
            capture_output=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
        self.assertTrue(np.isfinite(float(result.stdout.strip().splitlines()[-1])))


class CockpitSwitchTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.action = {
            "feature_code": "unlock_active_ventilation", "feature_name": "解锁主动换气",
            "state": "ON", "expected": "/api/cockpit/baselines/expected/19/" + "a" * 64,
            "switch_region": [180, 45, 220, 65], "width": 320, "height": 140,
        }
        self.reference = np.full((140, 320, 3), 45, dtype=np.uint8)
        self.reference[47:63:2, 65:133] = 220
        self.reference[45:65, 180:200] = (5, 115, 249)
        self.reference[45:65, 200:220] = 235

    def check(self, image):
        alignment = hmi_comparison.align_frames(self.reference, image, auto_align=False)
        return inspect_switch(self.reference, alignment, self.action)["status"]

    def test_other_switch_changes_do_not_override_the_target(self):
        image = self.reference.copy()
        image[75:95, 180:220] = 250
        self.assertEqual(self.check(image), "PASS")
        image[45:65, 180:200] = 235
        image[45:65, 200:220] = 45
        self.assertEqual(self.check(image), "FAIL")
        self.action["state"] = "OFF"
        self.assertEqual(self.check(image), "INVALID")  # Wrong Expected revision.

    def test_live_geometry_is_in_camera_coordinates_and_within_frame(self):
        transform = np.array([[2., 0., 10.], [0., 2., 5.], [0., 0., 1.]])
        alignment = SimpleNamespace(transform=transform)
        geometry = tracking_geometry(alignment, self.action["switch_region"], (70, 160))
        self.assertEqual(geometry["switch"], [85., 20., 20., 10.])
        self.assertEqual(geometry["label"], [25., 20., 40., 10.])
        self.assertIsNone(tracking_geometry(alignment, self.action["switch_region"], (70, 90)))
        alignment.transform = np.zeros((3, 3))
        self.assertIsNone(tracking_geometry(alignment, self.action["switch_region"], (70, 160)))

    def test_wrong_color_missing_control_and_unrecognized_page(self):
        image = self.reference.copy()
        image[45:65, 180:200] = (255, 50, 20)
        self.assertEqual(self.check(image), "FAIL")
        image[45:65, 180:220] = 45
        self.assertEqual(self.check(image), "FAIL")
        image[:] = 45
        self.assertEqual(self.check(image), "INVALID")

    async def test_switch_mode_keeps_full_frame_diagnostics_and_checks_revision(self):
        image = self.reference.copy()
        image[75:] = 220
        ok, png = cv2.imencode(".png", image)
        self.assertTrue(ok)
        payload = {"expected_image": self.action["expected"],
                   "actual_image": "data:image/png;base64," + base64.b64encode(png).decode()}
        request = SimpleNamespace(headers={}, json=AsyncMock(return_value=payload))
        with patch.object(server, "resolve_reference_image", return_value=(None, self.reference)), \
                patch.object(server, "_HMI_COMPARE_FUNCTION", hmi_comparison.compare_frames), \
                patch.object(server.cockpit, "_read_cockpit_catalog", return_value={"actions": [self.action]}):
            full = await server.cockpit.compare_cockpit_images("VHC-001", request)
            self.assertEqual(full["status"], "FAIL")
            self.assertTrue(full["full_frame_reasons"])
            payload["switch_query"] = "实车空调设置开启"
            switch = await server.cockpit.compare_cockpit_images("VHC-001", request)
            self.assertEqual(switch["status"], "PASS")
            self.assertEqual(switch["switch_check"]["actual"], "ON")
            self.assertEqual(switch["full_frame_status"], "FAIL")
            payload["locate_switch"] = True
            with patch.object(server, "_HMI_COMPARE_FUNCTION", side_effect=AssertionError):
                located = await server.cockpit.compare_cockpit_images("VHC-001", request)
            self.assertNotIn("status", located)
            self.assertEqual(located["switch_check"]["tracking"]["switch"], [180, 45, 40, 20])
            payload["expected_image"] = self.action["expected"][:-1] + "b"
            with self.assertRaises(server.HTTPException) as exc:
                await server.cockpit.compare_cockpit_images("VHC-001", request)
            self.assertEqual(exc.exception.status_code, 409)
