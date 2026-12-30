"""Read-only cockpit gateway. Run this on the PC with the baseline files."""
import argparse
import hashlib
import http.client
import json
import os
import re
import secrets
import sys
from pathlib import Path

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse

if __package__:
    from . import cockpit_baselines as library
else:
    import cockpit_baselines as library

ADMIN = Path("E:/ChatGPT/ZL/cockpit-baseline-admin")
DB_PATH = Path(os.environ.get("COCKPIT_BASELINE_DB") or ADMIN / "data/cockpit_expected_can.db").resolve()
SECRET_PATH = Path(os.environ.get("COCKPIT_API_KEY_FILE") or ADMIN / ".secrets/baseline-api.token").resolve()
APPROVED_SERVER = SECRET_PATH.with_name("approved-icv.sha256")


def load_key(path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.exists():
        with open(path, "x", encoding="ascii", opener=lambda p, flags: os.open(p, flags, 0o600)) as output:
            output.write(secrets.token_urlsafe(32))
    key = path.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", key):
        raise RuntimeError("Invalid baseline API key file")
    return key


def create_app(db_path, key, approval_path=None):
    if not key or len(key) < 32:
        raise ValueError("A private API key is required")

    # Distinguish this library from other services assigned a temporary tunnel URL.
    library_id = hashlib.sha256(key.encode("ascii")).hexdigest()

    def require_key(request: Request):
        supplied = request.headers.get("authorization", "").encode("utf-8")
        if secrets.compare_digest(supplied, ("Bearer " + key).encode("ascii")):
            return
        if approval_path and re.fullmatch(rb"Bearer [A-Za-z0-9_-]{43}", supplied):
            # Store only the digest of the server's random token. Approval is local to this PC.
            try:
                approved = approval_path.read_bytes().strip()
            except OSError:
                approved = b""
            if secrets.compare_digest(hashlib.sha256(supplied[7:]).hexdigest().encode("ascii"), approved):
                return
        raise HTTPException(401, "Unauthorized", headers={
            "WWW-Authenticate": "Bearer", "X-ICV-Library": library_id,
        })

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, dependencies=[Depends(require_key)])
    app.router.redirect_slashes = False

    @app.middleware("http")
    async def private_response(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get(library.PREFIX)
    def catalog(query: str = ""):
        if len(query) > 512:
            raise HTTPException(400, "Query too long")
        try:
            return library.catalog(db_path, query)
        except library.LibraryUnavailable as error:
            raise HTTPException(503, "Baseline unavailable") from error

    @app.get(library.PREFIX + "/{kind}/{item_id}/{digest}")
    def image(kind: str, item_id: int, digest: str):
        if not library.valid_image_key(kind, item_id, digest):
            raise HTTPException(404, "Not found")
        try:
            path = library.image_file(db_path, kind, item_id, digest)
        except library.LibraryUnavailable as error:
            raise HTTPException(503, "Baseline unavailable") from error
        if not path:
            raise HTTPException(404, "Image not found or changed")
        return FileResponse(path)

    return app


def check_local():
    """Verify the running gateway before reusing it or opening a tunnel."""
    client = http.client.HTTPConnection("127.0.0.1", 8766, timeout=5)
    try:
        client.request("GET", library.PREFIX)
        response = client.getresponse()
        if (response.status != 401 or response.getheader("WWW-Authenticate") != "Bearer"
                or response.getheader("Cache-Control") != "private, no-store"
                or response.getheader("X-Content-Type-Options") != "nosniff"):
            raise ValueError("Unexpected access controls")
        response.read()
        key = SECRET_PATH.read_text(encoding="ascii").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", key):
            raise ValueError("Invalid API key")
        client.request("GET", library.PREFIX, headers={"Authorization": "Bearer " + key})
        response = client.getresponse()
        if response.status != 200:
            raise ValueError("Baseline unavailable")
        info = json.loads(response.read())
        if not isinstance(info, dict) or not info.get("count") or not info.get("features"):
            raise ValueError("Empty catalog")
        print(f"API ready on 127.0.0.1:8766 - {len(info['features'])} features / {info['count']} states")
    finally:
        client.close()


def main():
    parser = argparse.ArgumentParser(description="Local read-only baseline API")
    parser.add_argument("--check", action="store_true", help="Test the existing API without starting it")
    check_only = parser.parse_args().check
    try:
        check_local()
    except ConnectionRefusedError:
        if check_only:
            sys.exit("基线接口尚未启动，请运行 run_baseline_api.py。")
    except (OSError, ValueError, TypeError, http.client.HTTPException):
        sys.exit("无法验证 127.0.0.1:8766 上的基线接口，请检查端口占用、密钥和数据库。")
    else:
        if not check_only:
            print("基线接口已在运行，无需重复启动。当前命令退出，原服务继续运行。")
        return

    info = library.catalog(DB_PATH)
    if not info["count"]:
        raise RuntimeError("Empty baseline library")
    api = create_app(DB_PATH, load_key(SECRET_PATH), APPROVED_SERVER)
    print(f"Baseline API: {len(info['features'])} features / {info['count']} states", flush=True)
    print(f"Private key file: {SECRET_PATH}", flush=True)
    uvicorn.run(api, host="127.0.0.1", port=8766, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
