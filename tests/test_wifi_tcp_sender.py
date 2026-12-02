"""Local TCP tests, never connect to the ESP32."""
import contextlib
import io
import socket
import struct
import subprocess
import sys
import time
import unittest
from pathlib import Path

from wifi_sender import bms_wifi_sender as sender
from wifi_sender.tcp_transport import LineFramer, connect_tcp


def command(action, order, ident=None, expires=9999999999999):
    return ('CTRL,ID={},ACTION={},SEQ={},EXP={}\n'.format(
        ident or 'c{}'.format(order), action, order, expires)).encode('ascii')


class TCPTests(unittest.TestCase):
    def setUp(self):
        self.listener = socket.socket()
        self.listener.bind(('127.0.0.1', 0))
        self.listener.listen(1)
        self.client = connect_tcp(*self.listener.getsockname())
        self.server, _ = self.listener.accept()
        self.server.settimeout(2)
        self.clock = 1000
        self.control = sender.SenderControl(self.client, '127.0.0.1', 0,
                                            clock=lambda: self.clock)

    def tearDown(self):
        self.client.close()
        self.server.close()
        self.listener.close()

    def exchange(self, data):
        self.server.sendall(data)
        with contextlib.redirect_stdout(io.StringIO()):
            self.control.receive(1)
        received = b''
        expected = data.count(b'\n')
        while received.count(b'\n') < expected:
            received += self.server.recv(4096)
        return received

    def test_60_pause_resume_cycles(self):
        for cycle in range(60):
            pause = 2 * cycle + 1
            self.assertIn(b'STATE=PAUSED', self.exchange(command('PAUSE', pause)))
            self.assertTrue(self.control.paused)
            self.assertIn(b'STATE=RUNNING', self.exchange(command('RESUME', pause + 1)))
            self.assertFalse(self.control.paused)

    def test_split_and_combined_commands(self):
        data = command('PAUSE', 1)
        self.server.sendall(data[:13])
        self.control.receive(1)
        self.assertFalse(self.control.paused)
        reply = self.exchange(data[13:] + command('RESUME', 2))
        self.assertEqual(reply.count(b'ACK,'), 2)
        self.assertFalse(self.control.paused)

    def test_duplicate_and_expired_and_stale(self):
        self.exchange(command('PAUSE', 10))
        self.exchange(command('RESUME', 20))
        self.assertIn(b'STATE=RUNNING', self.exchange(command('PAUSE', 10)))
        self.assertFalse(self.control.paused)
        self.assertIn(b'STATUS=EXPIRED', self.exchange(command('PAUSE', 30, expires=999)))
        self.assertIn(b'STATUS=STALE', self.exchange(command('PAUSE', 15)))
        self.assertFalse(self.control.paused)

    def test_attack_cancelled_on_pause(self):
        self.exchange(command('FLOOD', 1))
        self.assertEqual(self.control.mode, 'FLOOD')
        self.exchange(command('PAUSE', 2))
        self.assertEqual(self.control.mode, 'NONE')

    def test_eof_detected(self):
        self.server.shutdown(socket.SHUT_RDWR)
        with self.assertRaises(ConnectionError):
            self.control.receive(1)

    def test_telemetry_bytes(self):
        report = sender.build_report('DATA', 8, 39.3, 'CHARGING')
        with contextlib.redirect_stdout(io.StringIO()):
            sender.send_report(self.client, None, None, report)
        self.assertEqual(self.server.recv(4096), (report + '\n').encode())
        self.assertIn('DATA=' + struct.pack('<BHH', 0x74, 393, 2).hex().upper(), report)

    def test_paused_clock_does_not_advance(self):
        now = [0.0]
        self.control.monotonic = lambda: now[0]
        self.control.last_tick = 0.0
        self.control.paused = True
        now[0] = 40.0
        self.control.tick(0)
        self.assertEqual(self.control.active_time, 0.0)


class FramingTests(unittest.TestCase):
    def test_bytewise_and_crlf(self):
        f = LineFramer()
        data = command('PAUSE', 1).replace(b'\n', b'\r\n')
        output = []
        for byte in data:
            output.extend(f.feed(bytes([byte])))
        self.assertEqual(output, [data[:-1]])

    def test_oversize_cannot_inject_suffix(self):
        f = LineFramer()
        self.assertEqual(f.feed(b'x' * 200), [])
        self.assertEqual(f.feed(command('PAUSE', 1)), [])
        self.assertEqual(f.feed(command('RESUME', 2)), [command('RESUME', 2)[:-1]])


class ReconnectTest(unittest.TestCase):
    def test_main_reconnects_without_binding_6001(self):
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.listen(2)
            listener.settimeout(8)
            port = listener.getsockname()[1]
            code = ('from wifi_sender import bms_wifi_sender as s; s.ROUND_SECONDS=0.3; '
                    's.main()')
            process = subprocess.Popen(
                [sys.executable, '-u', '-c', code, '--host', '127.0.0.1',
                 '--port', str(port), '--rounds', '1', '--startup-delay', '0',
                 '--retry-delay', '0.1'], cwd=str(Path(__file__).resolve().parents[1]),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            try:
                first, _ = listener.accept()
                first.settimeout(3)
                self.assertIn(b'GBT74,START', first.recv(4096))
                first.sendall(command('PAUSE', 1))
                reply = b''
                while b'ACK,' not in reply:
                    reply += first.recv(4096)
                self.assertIn(b'STATE=PAUSED', reply)
                first.close()
                second, _ = listener.accept()
                second.settimeout(3)
                with second:
                    second.sendall(command('STATUS', 2))
                    reply = second.recv(4096)
                    self.assertIn(b'STATE=PAUSED', reply)
                    second.sendall(command('RESUME', 3))
                    reports = b''
                    while b'STATE=FULL' not in reports:
                        chunk = second.recv(4096)
                        if not chunk:
                            break
                        reports += chunk
                    self.assertIn(b'GBT74,START', reports)
                    self.assertIn(b'STATE=FULL', reports)
                output, _ = process.communicate(timeout=5)
                self.assertEqual(process.returncode, 0, output.decode())
                self.assertIn(b'[TCP WAIT]', output)
                self.assertEqual(output.count(b'[TCP CONNECTED]'), 2)
            finally:
                if process.poll() is None:
                    process.terminate()
                    process.communicate(timeout=5)


class TutorialEntryTests(unittest.TestCase):
    def test_module_and_direct_script_entry_points(self):
        root = Path(__file__).resolve().parents[1]
        for entry in (['-m', 'wifi_sender.bms_wifi_sender'],
                      [str(root / 'wifi_sender' / 'bms_wifi_sender.py')]):
            with self.subTest(entry=entry):
                result = subprocess.run([sys.executable] + entry + ['--help'],
                                        cwd=str(root), capture_output=True, timeout=8)
                self.assertEqual(result.returncode, 0, result.stderr.decode())
                self.assertIn(b'TCP1 client', result.stdout)


if __name__ == '__main__':
    unittest.main(verbosity=2)
