import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from backend.cockpit import baseline_remote as remote
from backend.cockpit import manage_baseline_access as access
from backend.cockpit import run_baseline_api as gateway
import server


class RemoteBaselineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.key = "test-key-" * 5
        self.client = remote.RemoteBaselines("https://test.invalid/", self.key, self.root)
        self.catalog = json.dumps({"features": [{"name": "亮度"}], "actions": [{"id": 7}]}).encode()

    def test_remote_config_is_optional_and_never_uses_http_outside_loopback(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(remote.RemoteBaselines.configured(self.root))
            (self.root / ".env.baseline-url").write_text("https://test.invalid")
            with self.assertRaises(remote.RemoteError):
                remote.RemoteBaselines.configured(self.root)
            (self.root / ".env.baseline-token").write_text(self.key)
            self.assertEqual(remote.RemoteBaselines.configured(self.root).origin.hostname, "test.invalid")
        for bad in ("http://test.invalid", "https://not-a-host/abc", "https://a:b@test.invalid", "https://test.invalid?x=1"):
            with self.assertRaises(remote.RemoteError):
                remote.validated_origin(bad)

    def test_only_same_query_may_use_recent_cache_during_disconnect(self):
        with patch.object(self.client, "_get", return_value=("application/json", self.catalog)):
            self.assertEqual(self.client.catalog("亮度")["origin"], "remote")
        with patch.object(self.client, "_get", side_effect=remote.Offline("offline")):
            self.assertEqual(self.client.catalog("亮度")["origin"], "cache")
            with self.assertRaises(remote.Offline):
                self.client.catalog("电话音量")
            for file in self.root.rglob("*.json"):
                os.utime(file, (1, 1))
            with self.assertRaises(remote.Offline):
                self.client.catalog("亮度")

    def test_auth_rejection_never_reuses_catalog_or_follows_redirects(self):
        with patch.object(self.client, "_get", return_value=("application/json", self.catalog)):
            self.client.catalog("亮度")
        for code in (401, 403, 302):
            with patch.object(remote.http.client, "HTTPSConnection") as connection:
                request = connection.return_value
                request.getresponse.return_value.status = code
                with self.assertRaises(remote.RemoteError):
                    self.client.catalog("亮度")
                request.request.assert_called_once()
                self.assertNotIn(self.key, request.request.call_args.args[1])

    def test_fetched_image_is_verified_cached_and_usable_for_comparison(self):
        ok, data = server.cv2.imencode(".png", server.np.zeros((12, 24, 3), dtype=server.np.uint8))
        self.assertTrue(ok)
        encoded = data.tobytes()
        digest = hashlib.sha256(encoded).hexdigest()
        ref = f"/api/cockpit/baselines/expected/5/{digest}"
        with patch.object(remote.RemoteBaselines, "configured", return_value=self.client), \
                patch.object(self.client, "_get", return_value=("image/png", encoded)) as fetch:
            path = server.cockpit.cockpit_baseline_image("expected", 5, digest).path
            decoded_path, decoded = server.resolve_reference_image(ref)
            self.assertEqual(Path(path), decoded_path)
            self.assertEqual(decoded.shape, (12, 24, 3))
            fetch.assert_called_once()
            with self.assertRaises(server.HTTPException):
                server.resolve_reference_image(ref.replace("expected", "fault"))
            with self.assertRaises(server.HTTPException):
                server.cockpit.cockpit_baseline_image("fault", 9, "a" * 64)

    def test_bad_routes_do_not_reach_upstream(self):
        with patch.object(self.client, "_get") as fetch:
            for kind, index, sha in [("other", 1, "a" * 64), ("expected", 0, "a" * 64), ("fault", 1, "abc")]:
                with self.assertRaises(remote.RemoteError):
                    self.client.image(kind, index, sha)
            fetch.assert_not_called()

    def test_packaged_client_checks_library_before_sending_credentials(self):
        (self.root / ".env.baseline-url").write_text("https://test.invalid")
        (self.root / ".env.baseline-token").write_text(self.key)
        (self.root / ".env.baseline-id").write_text("a" * 64)
        with patch.dict(os.environ, {}, clear=True):
            client = remote.RemoteBaselines.configured(self.root)
        for library_id in (None, "b" * 64, "a" * 64):
            with patch.object(remote.http.client, "HTTPSConnection") as connection:
                request = connection.return_value
                first = Mock(status=401)
                first.getheader.side_effect = {"WWW-Authenticate": "Bearer", "X-ICV-Library": library_id}.get
                first.read.return_value = b""
                second = Mock(status=200)
                second.getheader.return_value = "application/json"
                second.read.return_value = self.catalog
                request.getresponse.side_effect = [first, second]
                if library_id == "a" * 64:
                    self.assertEqual(client.catalog("test")["origin"], "remote")
                    self.assertIn("Authorization", request.request.call_args.kwargs["headers"])
                else:
                    with self.assertRaises(remote.RemoteError):
                        client.catalog("test")
                    request.request.assert_called_once()
                self.assertNotIn("headers", request.request.call_args_list[0].kwargs)

    def test_git_checkout_persists_device_identity_and_prefers_existing_database(self):
        profile = {"origin": "https://test.invalid", "library_id": "a" * 64}
        (self.root / "backend/cockpit").mkdir(parents=True, exist_ok=True)
        (self.root / "backend/cockpit/cockpit_gateway.json").write_text(json.dumps(profile))
        db = self.root / "local.db"
        token = self.root / ".env.baseline-device"
        with patch.dict(os.environ, {}, clear=True):
            db.touch()
            self.assertIsNone(remote.RemoteBaselines.configured(self.root, db))
            self.assertFalse(token.exists())
            db.unlink()
            first = remote.RemoteBaselines.configured(self.root, db)
            second = remote.RemoteBaselines.configured(self.root, db)
            self.assertRegex(first.approval_code, r"^ICV-[0-9a-f]{64}$")
            self.assertEqual(first.approval_code, second.approval_code)
            self.assertNotIn(token.read_text(), first.approval_code)
            self.assertNotIn(token.read_text(), json.dumps(profile))
            with patch.object(remote.http.client, "HTTPSConnection") as connection:
                response = connection.return_value.getresponse.return_value
                response.status = 401
                response.getheader.side_effect = {"WWW-Authenticate": "Bearer", "X-ICV-Library": "a"*64}.get
                response.read.return_value = b""
                with self.assertRaises(remote.ApprovalNeeded) as context:
                    first.catalog("")
                self.assertEqual(context.exception.code, second.approval_code)
            profile["origin"] = "http://test.invalid"
            (self.root / "backend/cockpit/cockpit_gateway.json").write_text(json.dumps(profile))
            with self.assertRaises(remote.RemoteError):
                remote.RemoteBaselines.configured(self.root, db)

    def test_pc_approves_exactly_one_installation_and_revokes_without_restart(self):
        approval = self.root / "approved.sha256"
        client = remote.device_token(self.root)
        other = self.root / "another-checkout"
        other.mkdir()
        second = remote.device_token(other)
        app = gateway.create_app(self.root / "test.db", self.key, approval)
        check = app.router.dependencies[0].dependency

        def request(token):
            return gateway.Request({"type": "http", "headers": [
                (b"authorization", ("Bearer " + token).encode("ascii"))
            ]})

        def denied(token):
            with self.assertRaises(gateway.HTTPException) as failure:
                check(request(token))
            self.assertEqual(failure.exception.status_code, 401)

        denied(client)
        with self.assertRaises(remote.RemoteError):
            access.approve("ICV-wrong", approval)
        self.assertFalse(approval.exists())
        code = remote.device_code(client)
        access.approve(code, approval)
        self.assertNotIn(client, approval.read_text())
        check(request(client))
        denied(code)
        denied(code[4:])
        denied(second)
        access.approve(remote.device_code(second), approval)
        denied(client)
        check(request(second))
        approval.unlink()
        denied(second)
        check(request(self.key))

    def test_refresh_uses_only_the_current_8766_https_tunnel(self):
        log = self.root / "cpolar_service.log.20261222"
        entries = [
            ("cockpit-readonly", "localhost:8766", "https://current.cpolar.cn"),
            ("website", "localhost:8001", "https://site.cpolar.cn"),
            ("cockpit-readonly", "localhost:8766", "http://current.cpolar.cn"),
            ("cockpit-readonly", "localhost:8765", "https://admin.cpolar.cn"),
        ]
        log.write_text("\n".join(json.dumps({
            "Type": "NewTunnel", "TunnelName": name, "LocalAddr": "http://" + address, "Url": url
        }, separators=(",", ":")) for name, address, url in entries))
        self.assertEqual(access.tunnel_url(self.root), "https://current.cpolar.cn")
