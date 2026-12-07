"""Checkpoint 1: list serial ports and pick the hand's port automatically.

Run:  conda run --no-capture-output -n amazinghand python hand_mimic/tools/find_port.py
Exit code 0 = exactly one USB serial port found (printed), 1 = none or several.
Does not open the port.
"""
import glob
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from hand_config import PORT_PATTERNS, find_port  # noqa: E402


def main():
    print("All serial devices:")
    for p in sorted(glob.glob("/dev/cu.*") + glob.glob("/dev/tty.usb*")):
        print("  ", p)
    print("USB candidates (patterns: " + ", ".join(PORT_PATTERNS) + "):")
    try:
        port = find_port()
    except RuntimeError as e:
        print("RESULT: FAIL -", e)
        return 1
    print("  ", port)
    print(f"RESULT: OK - hand port = {port}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
