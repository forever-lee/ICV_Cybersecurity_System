"""Forward CANoe UDP JSON frames to the cockpit CAN ingest endpoint.

The bridge deliberately depends only on the Python standard library.  CANoe
or CAPL can emit one JSON frame, a ``{"frames": [...]}`` batch, or JSON Lines
to the local UDP socket.  The bridge adds source metadata when it is absent
and forwards the normalized payload to the cloud service over authenticated
HTTP.
"""

import argparse
import copy
import http.client
import json
import os
import socket
import time
from urllib import error, parse, request


DEFAULT_UDP_HOST = os.getenv("CANOE_UDP_HOST", "127.0.0.1")
DEFAULT_UDP_PORT = int(os.getenv("CANOE_UDP_PORT", "7110"))
DEFAULT_CLOUD_HTTP_URL = os.getenv("CLOUD_HTTP_URL", "http://127.0.0.1:8001").rstrip("/")
DEFAULT_VEHICLE_ID = os.getenv("VEHICLE_ID", "VHC-001")
DEFAULT_INGEST_TOKEN = os.getenv("VEHICLE_INGEST_TOKEN", "")
DEFAULT_SOURCE = "CANoe-UDP"
MAX_UDP_DATAGRAM_BYTES = 65535


# The EV460 TMS communication matrix defines these signal values.  It does
# not define enough information to synthesize trustworthy full data bytes, so
# the test generator sends decoded signal values instead of invented payloads.
FRONT_DEFROST_TEST_SEQUENCE = (
    {
        "can_id": "0x32C",
        "message_name": "TMS_Status",
        "channel": "CAN1",
        "cycle_ms": 100,
        "signals": {
            "TMSOperMod": {
                "raw_value": 1,
                "physical_value": 1,
                "text": "Standby",
                "quality": "valid",
            }
        },
    },
    {
        "can_id": "0x330",
        "message_name": "TMS_Status",
        "channel": "CAN1",
        "cycle_ms": 100,
        "signals": {
            "AC_SystemFailureFlag": {
                "raw_value": 0,
                "physical_value": 0,
                "text": "Not Failure",
                "quality": "valid",
            }
        },
    },
    {
        "can_id": "0x2F9",
        "message_name": "HU_2F9",
        "channel": "CAN1",
        "cycle_ms": 100,
        "signals": {
            "HU_ACDEFAdjustReq": {
                "raw_value": 2,
                "physical_value": 2,
                "text": "On",
                "quality": "valid",
            }
        },
    },
    {
        "can_id": "0x330",
        "message_name": "TMS_Status",
        "channel": "CAN1",
        "cycle_ms": 100,
        "signals": {
            "AC_FrontDefrosterSwitch": {
                "raw_value": 1,
                "physical_value": 1,
                "text": "Active",
                "quality": "valid",
            }
        },
    },
    {
        "can_id": "0x330",
        "message_name": "TMS_Status",
        "channel": "CAN1",
        "cycle_ms": 100,
        "signals": {
            "AC_FrontDefrosterSwitch": {
                "raw_value": 1,
                "physical_value": 1,
                "text": "Active",
                "quality": "valid",
            }
        },
    },
    {
        "can_id": "0x2F9",
        "message_name": "HU_2F9",
        "channel": "CAN1",
        "cycle_ms": 100,
        "signals": {
            "HU_ACDEFAdjustReq": {
                "raw_value": 1,
                "physical_value": 1,
                "text": "Off",
                "quality": "valid",
            }
        },
    },
    {
        "can_id": "0x330",
        "message_name": "TMS_Status",
        "channel": "CAN1",
        "cycle_ms": 100,
        "signals": {
            "AC_FrontDefrosterSwitch": {
                "raw_value": 0,
                "physical_value": 0,
                "text": "Inactive",
                "quality": "valid",
            }
        },
    },
    {
        "can_id": "0x330",
        "message_name": "TMS_Status",
        "channel": "CAN1",
        "cycle_ms": 100,
        "signals": {
            "AC_FrontDefrosterSwitch": {
                "raw_value": 0,
                "physical_value": 0,
                "text": "Inactive",
                "quality": "valid",
            }
        },
    },
)


def now_ms():
    """Return Unix epoch time in milliseconds."""

    return int(time.time() * 1000)


def _expand_json_value(value):
    if not isinstance(value, dict):
        raise ValueError("CAN payload must be a JSON object")
    if "frames" not in value:
        return [value]

    frames = value["frames"]
    if not isinstance(frames, list) or not frames:
        raise ValueError("CAN batch 'frames' must be a non-empty array")
    if not all(isinstance(frame, dict) for frame in frames):
        raise ValueError("every CAN frame must be a JSON object")
    return frames


def parse_udp_json(data):
    """Parse one UDP datagram into a list of frame dictionaries.

    Accepted wire formats are a single JSON object, a batch object containing
    ``frames``, or one JSON object per non-empty line.
    """

    if isinstance(data, bytes):
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("CAN UDP payload must be UTF-8 JSON") from exc
    else:
        text = str(data)
    text = text.strip()
    if not text:
        raise ValueError("CAN UDP payload is empty")

    try:
        return _expand_json_value(json.loads(text))
    except json.JSONDecodeError:
        frames = []
        for line_number, line in enumerate(text.splitlines(), start=1):
            line = line.strip()
            if not line:
                continue
            try:
                frames.extend(_expand_json_value(json.loads(line)))
            except json.JSONDecodeError as exc:
                raise ValueError(
                    "invalid JSON on CAN UDP line {}: {}".format(line_number, exc.msg)
                ) from exc
        if not frames:
            raise ValueError("CAN UDP payload contains no frames")
        return frames


def add_frame_defaults(frame, captured_at_ms=None):
    """Copy a frame and add the bridge source and timestamp when absent."""

    if not isinstance(frame, dict):
        raise ValueError("CAN frame must be a JSON object")
    normalized = copy.deepcopy(frame)
    if normalized.get("captured_at_ms") is None:
        normalized["captured_at_ms"] = now_ms() if captured_at_ms is None else int(captured_at_ms)
    if not normalized.get("source"):
        normalized["source"] = DEFAULT_SOURCE
    return normalized


def prepare_udp_frames(data, captured_at_ms=None):
    """Parse and normalize all frames in a UDP datagram."""

    timestamp = now_ms() if captured_at_ms is None else int(captured_at_ms)
    return [add_frame_defaults(frame, timestamp) for frame in parse_udp_json(data)]


def cockpit_can_url(cloud_http_url, vehicle_id):
    vehicle = parse.quote(str(vehicle_id), safe="")
    return "{}/api/vehicles/{}/cockpit/can".format(cloud_http_url.rstrip("/"), vehicle)


def frame_request(frames, cloud_http_url, vehicle_id, ingest_token):
    if not frames:
        raise ValueError("at least one CAN frame is required")
    payload = frames[0] if len(frames) == 1 else {"frames": list(frames)}
    return request.Request(
        cockpit_can_url(cloud_http_url, vehicle_id),
        data=json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
        headers={"Authorization": "Bearer {}".format(ingest_token),
                 "Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )


class FrameUploader:
    """Keep the ingest connection open between batches. Never follow redirects."""

    def __init__(self, cloud_http_url, vehicle_id, token, timeout=3.0):
        url = parse.urlsplit(cloud_http_url)
        if (url.scheme not in ("http", "https") or not url.hostname or url.username is not None
                or url.query or url.fragment or not token.strip() or not vehicle_id.strip()):
            raise ValueError("请检查服务器地址、车辆编号及上传令牌")
        factory = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
        self.connection = factory(url.hostname, url.port, timeout=timeout)
        self.settings = (cloud_http_url, vehicle_id, token)

    def close(self):
        self.connection.close()

    def post(self, frames):
        req = frame_request(frames, *self.settings)
        req.add_header("Prefer", "return=minimal")
        try:
            self.connection.request("POST", req.selector, req.data, dict(req.header_items()))
            response = self.connection.getresponse()
            body = response.read()
            if response.status == 401:
                raise RuntimeError("HTTP 401，请核对服务器的车辆上传令牌")
            if response.status == 404:
                raise RuntimeError("HTTP 404，请核对 ICV 服务地址和座舱接口版本")
            if response.status != 200:
                raise RuntimeError("座舱上传接口 HTTP {}".format(response.status))
            ack = json.loads(body)
            if not isinstance(ack, dict) or not ack.get("accepted") or ack.get("accepted_count") != len(frames):
                raise RuntimeError("服务器未确认本批次，请检查地址和座舱服务版本")
        except Exception:
            self.close()
            raise


def post_frames(
    frames,
    cloud_http_url=DEFAULT_CLOUD_HTTP_URL,
    vehicle_id=DEFAULT_VEHICLE_ID,
    ingest_token=DEFAULT_INGEST_TOKEN,
    timeout=5.0,
    opener=request.urlopen,
):
    """POST one frame or a batch to the authenticated cockpit CAN endpoint."""

    http_request = frame_request(frames, cloud_http_url, vehicle_id, ingest_token)
    with opener(http_request, timeout=timeout) as response:
        status = getattr(response, "status", None)
        if status is None:
            status = response.getcode()
        status = int(status)
        if not 200 <= status < 300:
            raise RuntimeError("cloud rejected CAN frames with HTTP {}".format(status))
        return status


def make_test_frame(sequence_index, captured_at_ms=None):
    """Build one deterministic front-defrost test frame for a complete UI cycle."""

    template = FRONT_DEFROST_TEST_SEQUENCE[int(sequence_index) % len(FRONT_DEFROST_TEST_SEQUENCE)]
    frame = add_frame_defaults(template, captured_at_ms)
    frame["test"] = True
    frame["test_sequence"] = int(sequence_index) + 1
    return frame


def make_test_frames(count, start_ms=None):
    """Build ``count`` test frames with 100 ms source timestamps."""

    count = max(0, int(count))
    base_time = now_ms() if start_ms is None else int(start_ms)
    return [make_test_frame(index, base_time + index * 100) for index in range(count)]


def send_test_packets(host, port, count, interval):
    """Send the deterministic front-defrost sequence to a running bridge."""

    frames = make_test_frames(max(1, count))
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        for index, frame in enumerate(frames):
            packet = json.dumps(frame, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            sock.sendto(packet, (host, port))
            signal_name, signal = next(iter(frame["signals"].items()))
            print(
                "Test CAN UDP sent to {}:{}  {} {} raw={}".format(
                    host,
                    port,
                    frame["can_id"],
                    signal_name,
                    signal["raw_value"],
                )
            )
            if index + 1 < len(frames):
                time.sleep(max(0.0, interval))
    finally:
        sock.close()


def run_receiver(host, port, cloud_http_url, vehicle_id, ingest_token, http_timeout):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, port))
    print("CANoe UDP bridge listening on {}:{}".format(host, port))
    print("Forwarding to {} (vehicle {})".format(cockpit_can_url(cloud_http_url, vehicle_id), vehicle_id))
    print("Accepted formats: single JSON frame, {frames:[...]}, or JSON Lines")

    try:
        while True:
            data, address = sock.recvfrom(MAX_UDP_DATAGRAM_BYTES)
            try:
                frames = prepare_udp_frames(data)
                status = post_frames(
                    frames,
                    cloud_http_url=cloud_http_url,
                    vehicle_id=vehicle_id,
                    ingest_token=ingest_token,
                    timeout=http_timeout,
                )
                print(
                    "Accepted {} CAN frame(s) from {}:{} -> HTTP {}".format(
                        len(frames), address[0], address[1], status
                    )
                )
            except ValueError as exc:
                print("Rejected CAN UDP payload from {}:{}: {}".format(address[0], address[1], exc))
            except error.HTTPError as exc:
                print("Cloud rejected CAN data: HTTP {} {}".format(exc.code, exc.reason))
            except (error.URLError, socket.timeout, TimeoutError, OSError, RuntimeError) as exc:
                print("Cloud CAN forwarding failed: {}".format(exc))
    except KeyboardInterrupt:
        print("\nCANoe UDP bridge stopped.")
    finally:
        sock.close()


def build_argument_parser():
    parser = argparse.ArgumentParser(description="CANoe UDP JSON to cockpit CAN cloud bridge")
    parser.add_argument("--host", default=DEFAULT_UDP_HOST, help="UDP listen address")
    parser.add_argument("--port", type=int, default=DEFAULT_UDP_PORT, help="UDP listen port")
    parser.add_argument("--cloud-url", default=DEFAULT_CLOUD_HTTP_URL, help="cloud HTTP base URL")
    parser.add_argument("--vehicle-id", default=DEFAULT_VEHICLE_ID, help="vehicle identifier")
    parser.add_argument("--token", default=DEFAULT_INGEST_TOKEN, help="vehicle ingest bearer token")
    parser.add_argument("--http-timeout", type=float, default=5.0, help="cloud POST timeout in seconds")
    parser.add_argument("--send-test", action="store_true", help="send front-defrost test UDP frames and exit")
    parser.add_argument("--target-host", default="127.0.0.1", help="test UDP target host")
    parser.add_argument("--count", type=int, default=1200, help="number of test frames to send")
    parser.add_argument("--interval", type=float, default=0.05, help="seconds between test frames")
    return parser


def main():
    parser = build_argument_parser()
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if args.send_test:
        send_test_packets(args.target_host, args.port, max(1, args.count), max(0.0, args.interval))
        return
    if not args.token:
        parser.error("VEHICLE_INGEST_TOKEN or --token is required in bridge mode")
    run_receiver(
        args.host,
        args.port,
        args.cloud_url,
        args.vehicle_id,
        args.token,
        max(0.1, args.http_timeout),
    )


if __name__ == "__main__":
    main()
