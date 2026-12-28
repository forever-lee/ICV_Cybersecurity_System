"""Connect the device WLAN, then replace this worker with the Wi-Fi sender."""
import os
import subprocess
import sys


def nmcli(arguments):
    result = subprocess.run(
        ["nmcli"] + arguments, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        universal_newlines=True, timeout=40,
        env=dict(os.environ, LC_ALL="C"),
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "nmcli failed")
    return result.stdout


def connect(interface, ssid):
    listing = nmcli(["-t", "--escape", "no", "-f", "ACTIVE,SSID", "device",
                     "wifi", "list", "ifname", interface])
    if "yes:" + ssid in listing.splitlines():
        return
    nmcli(["device", "wifi", "rescan", "ifname", interface])
    command = ["--wait", "30", "device", "wifi", "connect", ssid, "ifname", interface]
    password = os.environ.get("EDGE_WIFI_PASSWORD")
    if password:
        command.extend(["password", password])
    nmcli(command)


if __name__ == "__main__":
    try:
        connect(sys.argv[1], sys.argv[2])
        os.environ.pop("EDGE_WIFI_PASSWORD", None)
        os.execv(sys.executable, [sys.executable, "-m", "wifi_sender.bms_wifi_sender"])
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        # TimeoutExpired includes argv, which can contain a Wi-Fi password.
        sys.exit("Wi-Fi setup timed out" if isinstance(exc, subprocess.TimeoutExpired) else str(exc))