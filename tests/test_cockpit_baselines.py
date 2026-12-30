import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.cockpit import cockpit_baselines as library
import server


class CockpitBaselinesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.db = self.root / "catalog.db"
        self.img = self.root / "images" / "test.png"
        self.img.parent.mkdir()
        ok, encoded = server.cv2.imencode(".png", server.np.zeros((8, 16, 3), dtype=server.np.uint8))
        self.assertTrue(ok)
        self.img.write_bytes(encoded.tobytes())
        self.sha = hashlib.sha256(encoded.tobytes()).hexdigest()
        with sqlite3.connect(self.db) as con:
            con.executescript("""
                CREATE TABLE visual_feature (id INTEGER, code TEXT, name TEXT, category TEXT, display_order INTEGER);
                CREATE TABLE visual_expected_state (
                    id INTEGER PRIMARY KEY, feature_id INTEGER, state TEXT, state_order INTEGER, semantic_value TEXT,
                    image_uri TEXT, image_source TEXT, image_file_name TEXT, sha256 TEXT, approval_status TEXT,
                    width INTEGER, height INTEGER, notes TEXT, can_status TEXT, can_id_hex TEXT, message_name TEXT,
                    signal_name TEXT, byte_index INTEGER, bit_range TEXT, can_mask INTEGER, shift_bits INTEGER,
                    expected_raw INTEGER, expected_masked INTEGER, stable_frames INTEGER, timeout_ms INTEGER, frame_data_hex TEXT
                );
                INSERT INTO visual_feature VALUES (1,'unlock_window_ventilation','解锁降窗通风','空调设置',1),
                    (2,'display_brightness','屏幕亮度','显示设置',2), (3,'treble','高音','音效设置',3);
                INSERT INTO visual_expected_state (id,feature_id,state,state_order,semantic_value,can_status) VALUES
                    (1,1,'ON',1,'开启','CONFIGURED'),(2,1,'OFF',2,'关闭','CONFIGURED'),
                    (3,2,'LEVEL_01',1,'1','PENDING'),(4,2,'LEVEL_10',2,'10','PENDING'),(5,3,'M03',1,'-3','PENDING');
                UPDATE visual_expected_state SET can_id_hex='0x330',signal_name='UnlockWindowVentilation',
                    byte_index=2,bit_range='3:2',can_mask=12,shift_bits=2,expected_raw=3-id,expected_masked=4*(3-id),
                    stable_frames=2,timeout_ms=2000 WHERE feature_id=1;
            """)
            con.execute("UPDATE visual_expected_state SET image_uri='images/test.png',sha256=?", (self.sha,))
        con.close()
        patcher = patch.object(server.cockpit, "baseline_db", self.db)
        patcher.start()
        self.addCleanup(patcher.stop)

    def query(self, text):
        return library.catalog(self.db, text)

    def test_feature_category_and_exact_target(self):
        before = self.db.read_bytes()
        self.assertEqual(len(self.query("解锁降窗通风")["actions"]), 2)
        on, = self.query("实车空调设置开启")["actions"]
        self.assertEqual(on["can"]["encoding"], "Data[2] & 0x0C = 0x08")
        off, = self.query("关闭解锁降窗通风")["actions"]
        self.assertEqual(off["can"]["expectedRaw"], 1)
        self.assertEqual(off["can"]["expectedMasked"], 4)
        self.assertEqual(off["can"]["timeoutMs"], 2000)
        self.assertEqual(off["can"]["stableFrames"], 2)
        self.assertEqual(self.query(off["code"])["actions"], [off])
        self.assertEqual(before, self.db.read_bytes())

    def test_ordered_steps_never_inherit_unrelated_can(self):
        payload = self.query("高音-3 → 亮度设置为10 → 解锁降窗通风关闭 → 亮度1")
        self.assertTrue(payload["sequence"])
        self.assertEqual([a["id"] for a in payload["actions"]], [5, 4, 2, 3])
        self.assertIsNone(payload["actions"][1]["can"])
        self.assertFalse(self.query("亮度11")["actions"])
        self.assertTrue(self.query("亮度 → 关闭解锁降窗通风")["error"])
        self.assertFalse(self.query("近光灯控制")["actions"])

    def test_registered_image_matches_comparison_and_refresh_rejects_stale_url(self):
        target = self.query("亮度1")["actions"][0]
        url = target["expected"]
        self.assertEqual(Path(server.cockpit.cockpit_baseline_image("expected", 3, self.sha).path), self.img)
        path, decoded = server.resolve_reference_image(url)
        self.assertEqual(path, self.img)
        self.assertEqual(decoded.shape, (8, 16, 3))
        with sqlite3.connect(self.db) as con:
            con.execute("UPDATE visual_expected_state SET sha256=?, semantic_value='8' WHERE id=3", ("d" * 64,))
        con.close()
        self.assertNotEqual(self.query("亮度8")["actions"][0]["expected"], url)
        with self.assertRaises(server.HTTPException) as ctx:
            server.resolve_reference_image(url)
        self.assertEqual(ctx.exception.status_code, 404)

    def test_fault_preview_separate_and_disabled_samples_excluded(self):
        folder = self.root / "fault-images"
        folder.mkdir()
        (folder / "fault.png").write_bytes(self.img.read_bytes())
        with sqlite3.connect(self.db) as con:
            con.execute("""CREATE TABLE visual_fault_sample
                (id INTEGER, state_id INTEGER, kind TEXT, description TEXT, review TEXT,
                 notes TEXT, image_uri TEXT, source_sha256 TEXT, sha256 TEXT)""")
            con.executemany("""INSERT INTO visual_fault_sample VALUES
                (?, 2, 'F01', '开关错误', ?, '', 'fault-images/fault.png', ?, ?)""", [
                (4, "待复核", self.sha, self.sha), (5, "已停用", self.sha, self.sha), (6, "待复核", "old", self.sha)
            ])
        con.close()
        fault, = self.query("解锁降窗通风关闭")["actions"][0]["faults"]
        self.assertEqual(Path(server.cockpit.cockpit_baseline_image("fault", 4, self.sha).path), folder / "fault.png")
        with self.assertRaises(server.HTTPException):
            server.resolve_reference_image(fault["url"])
        self.assertIsNone(library.image_file(self.db, "fault", 5, self.sha))

    def test_missing_image_or_invalid_can_keeps_action_without_fake_evidence(self):
        with sqlite3.connect(self.db) as con:
            con.execute("UPDATE visual_expected_state SET image_uri='images/removed.png', expected_masked=8 WHERE id=2")
        con.close()
        off, = self.query("解锁降窗通风关闭")["actions"]
        self.assertIsNone(off["expected"])
        self.assertIsNone(off["can"])

    def test_unavailable_database_is_never_created(self):
        path = self.root / "missing.db"
        with self.assertRaises(library.LibraryUnavailable):
            library.catalog(path)
        self.assertFalse(path.exists())
