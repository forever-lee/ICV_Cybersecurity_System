"""Identify the Linux interface that owns a configured Jetson IPv4 address."""

import subprocess


def interface_for_address(address, configured=""):
    if configured and configured.strip():
        return configured.strip()
    try:
        output = subprocess.check_output(
            ["ip", "-o", "-4", "addr", "show"],
            stderr=subprocess.DEVNULL,
            timeout=3,
        ).decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    for line in output.splitlines():
        fields = line.split()
        if len(fields) >= 4 and fields[2] == "inet" and fields[3].split("/", 1)[0] == address:
            return fields[1].split("@", 1)[0]
    return "unknown"
