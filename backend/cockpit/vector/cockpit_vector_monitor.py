"""Receive Vector CAN data frames and forward them to the ICV cockpit service."""

import argparse
from collections import deque
import getpass
import os
import sys
import threading
import time
import uuid

if __package__:
    from .canoe_can_bridge import FrameUploader
else:
    from canoe_can_bridge import FrameUploader


def vector_frame(msg, capture_id, sequence, channel):
    """Preserve the capture timestamp, even when a batch shares one HTTP timestamp."""
    if msg.is_error_frame or msg.is_remote_frame:
        return None
    stamp = round(msg.timestamp * 1_000_000)
    if stamp <= 0:
        raise ValueError("Vector 未返回有效时间戳")
    return {
        "source": "Vector XL", "capture_id": capture_id, "sequence": sequence,
        "can_id": f"0x{msg.arbitration_id:X}", "channel": str(channel),
        "captured_at_us": stamp, "captured_at_ms": stamp // 1000,
        "dlc": len(msg.data), "data_hex": bytes(msg.data).hex(" ").upper(),
        "is_rx": bool(msg.is_rx), "is_fd": bool(msg.is_fd),
        "is_extended_id": bool(msg.is_extended_id),
    }


class LiveUpload:
    """Keep acquisition independent of network delays. Sequence gaps are visible upstream."""

    def __init__(self, uploader, capacity=4096):
        self.uploader = uploader
        self.pending = deque(maxlen=capacity)
        self.ready = threading.Condition()
        self.stopping = threading.Event()
        self.sent = self.dropped = self.unconfirmed = 0
        self.thread = threading.Thread(target=self.run, name="cockpit-upload", daemon=True)

    def submit(self, frame):
        with self.ready:
            if len(self.pending) == self.pending.maxlen:
                self.dropped += 1
            self.pending.append((time.monotonic(), frame))
            if len(self.pending) in (1, 100):
                self.ready.notify()

    def batch(self):
        with self.ready:
            self.ready.wait_for(lambda: self.pending or self.stopping.is_set())
            if not self.pending:
                return []
            delay = self.pending[0][0] + 0.025 - time.monotonic()
            if delay > 0:
                self.ready.wait_for(lambda: len(self.pending) >= 100 or self.stopping.is_set(), delay)
            cutoff = time.monotonic() - 1.0
            while self.pending and self.pending[0][0] < cutoff:
                self.pending.popleft()
                self.dropped += 1
            return [self.pending.popleft()[1] for _ in range(min(100, len(self.pending)))]

    def run(self):
        delay = 0.25
        try:
            while True:
                batch = self.batch()
                if not batch:
                    if self.stopping.is_set():
                        return
                    continue
                try:
                    self.uploader.post(batch)
                    self.sent += len(batch)
                    delay = 0.25
                except Exception as exc:
                    # A lost response may mean the server has already stored the frames.
                    self.unconfirmed += len(batch)
                    print(f"上传未确认，下一批将重新连接。{exc}", flush=True)
                    if self.stopping.wait(delay):
                        return
                    delay = min(4, delay * 2)
        finally:
            self.uploader.close()

    def close(self):
        with self.ready:
            self.stopping.set()
            self.ready.notify_all()
        self.thread.join(timeout=4)


def monitor(bus, upload, channel):
    capture_id = uuid.uuid4().hex
    sequence = 0
    next_report = time.monotonic() + 2
    upload.thread.start()
    try:
        while True:
            message = bus.recv(timeout=0.2)
            if message is not None:
                frame = vector_frame(message, capture_id, sequence + 1, channel)
                if frame is not None:
                    sequence += 1
                    upload.submit(frame)
            if time.monotonic() >= next_report:
                if not upload.thread.is_alive():
                    raise RuntimeError("上传线程已退出")
                print(f"接收 {sequence}  已确认 {upload.sent}  排队 {len(upload.pending)}  "
                      f"丢弃 {upload.dropped}  未确认 {upload.unconfirmed}", flush=True)
                next_report = time.monotonic() + 2
    finally:
        upload.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cloud", default=os.getenv("CLOUD_HTTP_URL"))
    parser.add_argument("--vehicle", default=os.getenv("VEHICLE_ID", "VHC-001"))
    parser.add_argument("--channel", type=int, default=os.getenv("VECTOR_CHANNEL"))
    parser.add_argument("--app-name", default=os.getenv("VECTOR_APP_NAME", "CANoe"),
                        help="Vector Hardware Config 应用名，global 表示使用全局通道编号")
    args = parser.parse_args()
    try:
        import can
    except ImportError:
        parser.error("需要安装 python-can 4.6.1")
    cloud = (args.cloud or input("ICV 服务器地址（含 http:// 或 https:// 和端口）> ")).strip().rstrip("/")
    channel = args.channel
    if channel is None:
        channel = int(input(f"{args.app_name} 通道索引（从 0 开始）> "))
    if channel < 0:
        parser.error("通道索引必须为非负整数")
    token = os.getenv("VEHICLE_INGEST_TOKEN") or getpass.getpass("车辆上传令牌（输入不回显）> ")
    upload = LiveUpload(FrameUploader(cloud, args.vehicle, token.strip()))
    app = None if args.app_name.lower() == "global" else args.app_name
    print(f"接收 {args.app_name} 通道 {channel} → {cloud} / {args.vehicle}，按 Ctrl+C 停止")
    # Do not set a bitrate, change the channel mode or transmit any CAN frames.
    with can.Bus(interface="vector", channel=channel, app_name=app,
                 ignore_config=True, receive_own_messages=False) as bus:
        monitor(bus, upload, channel)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("已停止采集")
    except Exception as error:
        print(f"采集失败，请核对 Vector XL 驱动、应用映射、通道和服务器设置。{error}", file=sys.stderr)
        sys.exit(1)
