"""Bounded TCP framing and client connection; Python standard library only."""
import socket


class LineFramer:
    """Discard the whole oversized line, including fragments in later reads."""
    def __init__(self, max_length=127):
        self.max_length = max_length
        self.buffer = bytearray()
        self.dropping = False

    def feed(self, data):
        lines = []
        for byte in data:
            if byte == 10:
                if not self.dropping:
                    lines.append(bytes(self.buffer))
                self.buffer.clear()
                self.dropping = False
            elif not self.dropping:
                if len(self.buffer) >= self.max_length:
                    self.buffer.clear()
                    self.dropping = True
                else:
                    self.buffer.append(byte)
        return lines


def connect_tcp(host, port):
    sock = socket.create_connection((host, port), timeout=3.0)
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        # Bound a blocked write; the receive loop uses select first.
        sock.settimeout(3.0)
        return sock
    except Exception:
        sock.close()
        raise
