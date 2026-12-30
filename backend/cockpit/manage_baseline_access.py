"""Run only on the PC that holds the SQLite library. No server shell is required."""
import argparse
import hashlib
import http.client
import json
import re
import secrets
import sys
from pathlib import Path

if __package__:
    from .baseline_remote import ApprovalNeeded, RemoteBaselines, RemoteError, _save, device_code
else:
    from baseline_remote import ApprovalNeeded, RemoteBaselines, RemoteError, _save, device_code
if __package__:
    from .run_baseline_api import APPROVED_SERVER, SECRET_PATH, check_local
else:
    from run_baseline_api import APPROVED_SERVER, SECRET_PATH, check_local

ENDPOINT = Path(__file__).resolve().with_name("cockpit_gateway.json")


def tunnel_url(log_dir):
    logs = sorted(log_dir.glob("cpolar_service.log.20*"), reverse=True)[:3]
    for path in [log_dir / "cpolar_service.log", *logs]:
        if not path.is_file():
            continue
        with path.open("rb") as log:
            log.seek(max(0, path.stat().st_size - 4 * 1024 * 1024))
            lines = log.read().decode("utf-8", errors="replace").splitlines()
        for line in reversed(lines):
            if "NewTunnel" not in line or "cockpit-readonly" not in line:
                continue
            line = line.replace('\\"', '"')
            if ('"TunnelName":"cockpit-readonly"' not in line
                    or not re.search(r'"LocalAddr":"http://(?:localhost|127\.0\.0\.1):8766"', line)):
                continue
            found = re.search(r'"Url":"(https://[A-Za-z0-9.-]+\.cpolar\.[A-Za-z]+)"', line)
            if found:
                return found.group(1)
    raise RemoteError("没有找到 8766 隧道。确认已启动，或使用 --refresh --url 指定自己的 HTTPS 隧道地址。")


def refresh(url):
    check_local()
    origin = (url or tunnel_url(Path.home() / ".cpolar/logs")).strip().rstrip("/")
    if not origin.startswith("https://"):
        raise RemoteError("仅接受 HTTPS 隧道地址")
    library_id = hashlib.sha256(SECRET_PATH.read_bytes().strip()).hexdigest()
    # Verify the tunnel using a disposable, unauthorized token. The owner's key stays on the PC.
    key = secrets.token_urlsafe(32)
    probe = RemoteBaselines(origin, key, ENDPOINT.parent / ".baseline-cache", library_id)
    probe.approval_code = device_code(key)
    try:
        probe._get("", 4096)
    except ApprovalNeeded:
        data = {"origin": origin, "library_id": library_id}
        _save(ENDPOINT, (json.dumps(data, indent=2) + "\n").encode("ascii"))
        print("隧道验证通过。请让服务器随 Git 拉取更新后的 cockpit_gateway.json。")
        return
    raise RemoteError("远端未拒绝未授权请求，停止更新。")


def approve(code, path):
    if not re.fullmatch(r"ICV-[0-9a-f]{64}", code):
        raise RemoteError("请从 ICV 智能座舱域复制完整的 ICV- 连接码。")
    _save(path, code[4:].encode("ascii"))


def main():
    parser = argparse.ArgumentParser(description="管理 ICV 服务器读取权限")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--refresh", action="store_true", help="验证并更新 Git 中的 HTTPS 地址")
    action.add_argument("--revoke", action="store_true", help="撤销服务器后续在线读取权限")
    parser.add_argument("--url", help="更新地址时可选，自己的 8766 隧道 HTTPS 地址")
    args = parser.parse_args()
    if args.refresh:
        return refresh(args.url)
    if args.revoke:
        APPROVED_SERVER.unlink(missing_ok=True)
        print("已撤销服务器后续在线读取权限。既有缓存仍保留在服务器上。")
        return
    check_local()
    print("只接受从你信任的 ICV 服务器网页复制的连接码。请勿填写密码或 API 密钥。")
    code = input("粘贴 ICV- 开头的连接码并按回车 > ").strip()
    if APPROVED_SERVER.exists() and code[4:] != APPROVED_SERVER.read_text(encoding="ascii").strip():
        if input("已授权另一台服务器。输入 YES 替换原授权，其他输入取消 > ").strip() != "YES":
            sys.exit("已取消，原授权保持不变。")
    approve(code, APPROVED_SERVER)
    print("已授权该服务器只读访问。回到智能座舱域，点击“生成用例”即可。")


if __name__ == "__main__":
    try:
        main()
    except RemoteError as exc:
        sys.exit(str(exc))
    except (OSError, ValueError, EOFError, http.client.HTTPException):
        sys.exit("请检查本机 8766 接口、隧道和私有目录权限。")
