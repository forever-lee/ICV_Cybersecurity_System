"""Authenticated client used only by the ICV backend, never by browsers."""
import hashlib
import http.client
import json
import os
import re
import secrets
import ssl
import tempfile
import time
from pathlib import Path
from urllib.parse import urlencode, urlsplit

if __package__:
    from .cockpit_baselines import PREFIX, valid_image_key
else:
    from cockpit_baselines import PREFIX, valid_image_key


class RemoteError(Exception):
    def __init__(self, message, status=503):
        self.status = status
        super().__init__(message)


class Offline(RemoteError):
    pass


class ApprovalNeeded(RemoteError):
    def __init__(self, code):
        self.code = code
        super().__init__("请在数据库电脑上确认这台服务器的连接码，然后重新生成用例。")


def device_token(project):
    """Persist a per-installation credential outside the Git tree's tracked files."""
    path = project / ".env.baseline-device"
    if not path.is_file():
        try:
            with open(path, "x", encoding="ascii", opener=lambda p, flags: os.open(p, flags, 0o600)) as output:
                output.write(secrets.token_urlsafe(32))
        except FileExistsError:
            pass
    token = path.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise RemoteError("服务器的本机连接凭据无效，请检查 .env.baseline-device")
    return token


def device_code(token):
    return "ICV-" + hashlib.sha256(token.encode("ascii")).hexdigest()


def _save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temp_name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as temp:
            temp.write(data)
        os.replace(temp_name, path)
    finally:
        Path(temp_name).unlink(missing_ok=True)


def validated_origin(url):
    try:
        parts = urlsplit(url.strip().rstrip("/"))
        local = parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost", "::1")
        if ((parts.scheme == "https" or local) and parts.hostname and not parts.username
                and not parts.password and "@" not in parts.netloc and not parts.path
                and not parts.query and not parts.fragment and (parts.port is None or parts.port > 0)):
            return parts
    except ValueError:
        pass
    raise RemoteError("请配置有效的 cpolar HTTPS 地址，仅填写域名和协议")


class RemoteBaselines:
    def __init__(self, origin, key, cache_dir, library_id=None):
        self.origin = validated_origin(origin)
        if not key or not key.isascii() or not 32 <= len(key) <= 128 or not key.isprintable():
            raise RemoteError("请在服务器配置只读基线 API 密钥")
        self._key = key
        self.library_id = library_id
        self.approval_code = None
        if library_id is not None and not re.fullmatch(r"[0-9a-f]{64}", library_id):
            raise RemoteError("只读基线库标识无效，请核对部署文件")
        scope = hashlib.sha256((self.origin.geturl() + "|" + key + (library_id or "")).encode()).hexdigest()[:24]
        self.cache = Path(cache_dir) / scope

    @classmethod
    def configured(cls, project, db_path=None):
        url = os.getenv("COCKPIT_BASELINE_URL", "").strip()
        location = project / ".env.baseline-url"
        cache = os.getenv("COCKPIT_BASELINE_CACHE") or project / ".baseline-cache"
        try:
            if not url and location.is_file():
                url = location.read_text(encoding="utf-8-sig").strip()
                if not url:
                    raise RemoteError("服务器的基线地址文件为空")
            if not url:
                # Existing local installations and explicit database paths keep their original behaviour.
                if os.getenv("COCKPIT_BASELINE_DB") or (db_path is not None and db_path.is_file()):
                    return None
                endpoint = project / "backend" / "cockpit" / "cockpit_gateway.json"
                if not endpoint.is_file():
                    return None
                try:
                    profile = json.loads(endpoint.read_text(encoding="utf-8-sig"))
                    url, library_id = profile["origin"], profile["library_id"]
                    if not isinstance(url, str) or not url.startswith("https://") or not isinstance(library_id, str):
                        raise ValueError
                except (ValueError, TypeError, KeyError) as exc:
                    raise RemoteError("请检查工程中的 cockpit_gateway.json") from exc
                token = device_token(project)
                client = cls(url, token, cache, library_id)
                client.approval_code = device_code(token)
                return client
            key_path = Path(os.getenv("COCKPIT_BASELINE_TOKEN_FILE") or project / ".env.baseline-token")
            key = os.getenv("COCKPIT_BASELINE_TOKEN") or key_path.read_text(encoding="utf-8-sig")
            id_path = project / ".env.baseline-id"
            library_id = id_path.read_text(encoding="ascii").strip() if id_path.is_file() else None
        except (OSError, UnicodeError) as exc:
            raise RemoteError("请检查服务器的基线地址和密钥文件") from exc
        return cls(url, key.strip(), cache, library_id)

    def _get(self, suffix, max_size):
        # No user-supplied upstream address and no redirects carrying the server credential.
        transport = http.client.HTTPSConnection if self.origin.scheme == "https" else http.client.HTTPConnection
        conn = transport(self.origin.hostname, self.origin.port, timeout=12)
        try:
            if self.library_id:
                conn.request("GET", PREFIX)
                probe = conn.getresponse()
                if probe.status in (502, 503, 504):
                    raise Offline("基线网关离线，请检查电脑和 cpolar 隧道")
                if (probe.status != 401 or probe.getheader("X-ICV-Library") != self.library_id
                        or probe.getheader("WWW-Authenticate") != "Bearer"):
                    raise RemoteError("未识别到指定的基线库，已停止发送密钥。请确认 cpolar 地址是否变化")
                if len(probe.read(4097)) > 4096:
                    raise RemoteError("远程基线网关响应异常")
            conn.request("GET", PREFIX + suffix, headers={"Authorization": "Bearer " + self._key})
            res = conn.getresponse()
            if res.status in (401, 403):
                if self.approval_code:
                    raise ApprovalNeeded(self.approval_code)
                raise RemoteError("基线 API 拒绝访问，请核对本机与服务器的密钥")
            if res.status == 404 and suffix.startswith("/"):
                raise RemoteError("图片不存在或已经更新，请重新生成用例", 404)
            if res.status in (502, 503, 504):
                raise Offline("基线服务离线，请检查电脑上的 8766 服务和 cpolar 隧道")
            if res.status != 200:
                raise RemoteError(f"远程基线接口返回 HTTP {res.status}，请检查 cpolar 地址")
            data = res.read(max_size + 1)
            if len(data) > max_size:
                raise RemoteError("远程基线响应超出大小限制")
            return res.getheader("Content-Type", "").split(";")[0].lower(), data
        except ssl.SSLError as exc:
            raise RemoteError("基线服务 HTTPS 连接校验失败，请检查域名和证书") from exc
        except (OSError, http.client.HTTPException) as exc:
            raise Offline("无法连接基线 API，请检查本机服务和 cpolar 隧道") from exc
        finally:
            conn.close()

    def catalog(self, query):
        name = hashlib.sha256(query.encode()).hexdigest()
        path = self.cache / "catalog" / (name + ".json")
        cached_at = None
        try:
            content_type, data = self._get("?" + urlencode({"query": query}), 4 * 1024 * 1024)
            if content_type != "application/json":
                raise RemoteError("远程服务没有返回基线数据，请检查隧道是否指向 8766")
        except Offline as exc:
            # A denied request or a changed origin must never fall back to earlier data.
            try:
                cached_at = path.stat().st_mtime
                if time.time() - cached_at > 86400:
                    raise exc
                data = path.read_bytes()
            except OSError:
                raise exc
        try:
            result = json.loads(data)
            if not isinstance(result, dict) or not all(isinstance(result.get(k), list) for k in ("features", "actions")):
                raise ValueError
        except (ValueError, UnicodeError) as exc:
            raise RemoteError("基线数据格式不正确，请检查 8766 接口版本") from exc
        if not cached_at and (not query.strip() or result["actions"]):
            try:
                _save(path, data)
            except OSError as exc:
                raise RemoteError("服务器基线缓存目录不可写，请检查 COCKPIT_BASELINE_CACHE") from exc
        result["origin"] = "cache" if cached_at else "remote"
        result["cached_at"] = cached_at
        return result

    def image(self, kind, item_id, digest, *, refresh=False):
        if not valid_image_key(kind, item_id, digest):
            raise RemoteError("无效的基线图片编号", 404)
        folder = self.cache / kind
        extensions = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/bmp": ".bmp"}
        stem = f"{item_id}-{digest}"
        try:
            for ext in (() if refresh else extensions.values()):
                candidate = folder / (stem + ext)
                if candidate.is_file() and hashlib.sha256(candidate.read_bytes()).hexdigest() == digest:
                    return candidate
            content_type, data = self._get(f"/{kind}/{item_id}/{digest}", 16 * 1024 * 1024)
            if content_type not in extensions or hashlib.sha256(data).hexdigest() != digest:
                raise RemoteError("基线图片与登记摘要不符，请核对源文件")
            path = folder / (stem + extensions[content_type])
            _save(path, data)
            return path
        except OSError as exc:
            raise RemoteError("无法读写服务器基线图片缓存") from exc
