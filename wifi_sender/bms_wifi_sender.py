"""TCP1 charging client: automatic local IP, line framing and reconnect."""
import argparse
import random
import select
import struct
import time
from collections import OrderedDict
if __package__:
    from .wifi_control_protocol import parse_command
    from .tcp_transport import LineFramer, connect_tcp
else:
    from wifi_control_protocol import parse_command
    from tcp_transport import LineFramer, connect_tcp

ESP_HOST, ESP_PORT = "192.168.3.1", 8080
ROUND_SECONDS, START_SOC = 120, 20.0


def timestamp_ms():
    return int(time.time() * 1000)


class SenderControl:
    def __init__(self, sock, host, port, clock=None, monotonic=None):
        self.sock = sock
        self.clock = clock or timestamp_ms
        self.monotonic = monotonic or time.monotonic
        self.paused = False
        self.framer = LineFramer(127)
        self.seen = OrderedDict()
        self.highest_order = self.last_order = 0
        self.mode = "NONE"
        self.attack_at = self.attack_until = 0
        self.active_time = 0.0
        self.last_tick = self.monotonic()

    def attack_mode(self):
        if self.mode == "FLOOD" and self.active_time >= self.attack_until:
            self.mode = "NONE"
        return self.mode

    def receive(self, timeout):
        readable, _, _ = select.select([self.sock], [], [], timeout)
        if not readable:
            return
        data = self.sock.recv(4096)
        if not data:
            raise ConnectionError("ESP32 closed the TCP connection")
        for raw in self.framer.feed(data):
            cmd = parse_command(raw.rstrip(b"\r").decode("ascii", errors="replace"))
            if not cmd:
                continue
            action, ident, order = cmd["command"], cmd["id"], cmd["order"]
            signature = (action, order, cmd["expires_at_ms"])
            result = "OK"
            if ident in self.seen:
                if self.seen[ident] != signature:
                    continue
                # Duplicate is acknowledged with CURRENT state, never reapplied.
            elif cmd["expires_at_ms"] <= self.clock():
                result = "EXPIRED"
            elif order <= self.highest_order:
                result = "STALE"
            else:
                self.highest_order = order
                self.seen[ident] = signature
                if len(self.seen) > 256:
                    self.seen.popitem(last=False)
                if action != "status":
                    self.last_order = order
                if action == "pause":
                    self.paused = True
                    self.mode = "NONE"  # pause cancels scheduled/active attacks
                elif action == "resume":
                    self.paused = False
                elif action == "stop":
                    self.mode = "NONE"
                elif action in {"soc", "flood"}:
                    if not self.paused:
                        self.mode = action.upper()
                        self.attack_at = self.active_time + 2.0
                        self.attack_until = self.attack_at + 10.0
                print("[CONTROL] {} {} state={} mode={}".format(ident, action, self.paused, self.mode), flush=True)
            ack = "ACK,ID={},ACTION={},STATUS={},STATE={},MODE={},LAST={}\n".format(
                ident, action.upper(), result, "PAUSED" if self.paused else "RUNNING", self.attack_mode(), self.last_order)
            self.sock.sendall(ack.encode("ascii"))

    def tick(self, timeout=0.02):
        running = not self.paused
        self.receive(timeout)
        now = self.monotonic()
        if running:
            self.active_time += max(0, now - self.last_tick)
        self.last_tick = now

    def wait(self, seconds):
        end = self.active_time + seconds
        while self.active_time < end or self.paused:
            self.tick(min(0.02, max(0, end - self.active_time)) if not self.paused else 0.02)
        self.receive(0)
        while self.paused:
            self.tick()


def countdown(seconds, control):
    for remaining in range(seconds, 0, -1):
        print("Starts in {}...".format(remaining), flush=True)
        control.wait(1)


def build_report(kind, sequence, soc, state, remaining_seconds=None):
    soc_raw = max(0, min(1000, int(round(soc * 10))))
    remaining = max(0, (ROUND_SECONDS - sequence + 59) // 60) if remaining_seconds is None else max(0, int((remaining_seconds + 59) // 60))
    data = struct.pack("<BHH", 0x74, soc_raw, remaining).hex().upper()
    return "GBT74,{},SEQ={:04d},DATA={},STATE={},TS={}".format(kind, sequence, data, state, timestamp_ms())


def tampered_soc(soc):
    magnitude = random.uniform(15, 25)
    return soc + magnitude if soc + magnitude <= 100 else soc - magnitude


def send_report(sock, host, port, text, attack=False):
    sock.sendall((text + "\n").encode("ascii"))
    print("[{}] {}".format("ATTACK" if attack else "NORMAL", text), flush=True)


def run_round(sock, host, port, round_number, interval=1.0, control=None):
    control = control or SenderControl(sock, host, port)
    control.wait(0)  # Reconnect must not emit START while paused.
    start = control.active_time
    sequence = 0
    next_send = start + interval
    print("=== TCP1 charging round {} (manual attacks only) ===".format(round_number), flush=True)
    send_report(sock, host, port, build_report("START", 0, START_SOC, "CHARGING"))
    while True:
        control.tick()
        if control.paused:
            continue
        mode = control.attack_mode()
        flooding = mode == "FLOOD" and control.active_time >= control.attack_at
        period = 0.1 if flooding else interval
        # On starting a flood, do not wait for the old one-second deadline.
        if control.active_time < min(next_send, start + ROUND_SECONDS) and not (flooding and next_send - control.active_time > period):
            continue
        elapsed = min(ROUND_SECONDS, control.active_time - start)
        sequence += 1
        soc = START_SOC + (100 - START_SOC) * elapsed / ROUND_SECONDS
        attack = mode == "SOC" and control.active_time >= control.attack_at
        if attack:
            soc = tampered_soc(soc)
            control.mode = "NONE"
        send_report(sock, host, port, build_report("DATA", sequence, soc, "FULL" if elapsed >= ROUND_SECONDS else "CHARGING", ROUND_SECONDS - elapsed), attack or flooding)
        next_send = control.active_time + period
        if elapsed >= ROUND_SECONDS:
            return


def main():
    parser = argparse.ArgumentParser(description="TCP1 client; no fixed computer IP or local port")
    parser.add_argument("--host", default=ESP_HOST)
    parser.add_argument("--port", type=int, default=ESP_PORT)
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--rounds", type=int, default=0)
    parser.add_argument("--startup-delay", type=int, default=3,
                        help="seconds before reports after the TCP connection is established")
    parser.add_argument("--retry-delay", type=float, default=2.0)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or args.rounds < 0 or args.startup_delay < 0:
        parser.error("invalid port, rounds or startup delay")
    if not 0.1 <= args.interval <= 60 or not 0.1 <= args.retry_delay <= 60:
        parser.error("interval/retry-delay must be between 0.1 and 60 seconds")
    control = None
    number = 1
    try:
        while args.rounds == 0 or number <= args.rounds:
            sock = None
            try:
                sock = connect_tcp(args.host, args.port)
                print("[TCP CONNECTED] {} -> {} (local port chosen automatically)".format(
                    sock.getsockname(), sock.getpeername()), flush=True)
                if control is None:
                    control = SenderControl(sock, args.host, args.port)
                else:
                    # Preserve confirmed pause/order/dedup state, but never join
                    # partial frames or count offline time as charging progress.
                    control.sock = sock
                    control.framer = LineFramer(127)
                    control.last_tick = control.monotonic()
                    control.mode = "NONE"
                countdown(args.startup_delay, control)
                while args.rounds == 0 or number <= args.rounds:
                    run_round(sock, args.host, args.port, number, args.interval, control)
                    number += 1
                    if args.rounds == 0 or number <= args.rounds:
                        countdown(3, control)
            except OSError as exc:
                print("[TCP WAIT] {}. Check hotspot / ESP32 TCP server; retrying.".format(exc), flush=True)
            finally:
                if sock is not None:
                    sock.close()
            if args.rounds == 0 or number <= args.rounds:
                time.sleep(args.retry_delay)
    except KeyboardInterrupt:
        print("TCP1 sender stopped.", flush=True)


if __name__ == "__main__":
    main()
