"""Settings of OUR hand (from AmazingHand_Setting.pdf) and serial-port discovery.

Every script imports these constants from here; nothing is copied from the demo.
"""
import glob

BAUDRATE = 1_000_000

# finger -> (servo id for theta1, servo id for theta2)
FINGERS = {
    "index": (1, 2),
    "middle": (3, 4),
    "ring": (5, 6),
    "thumb": (7, 8),
}
SERVO_IDS = [1, 2, 3, 4, 5, 6, 7, 8]

# Tuned middle positions, degrees, servo ID 1 -> 8. Goal for servo k = deg2rad(MIDDLE_POS[k-1] + angle)
MIDDLE_POS = [-4, 4, -12, 12, 0, -6, -8, 4]

ANGLE_MIN, ANGLE_MAX = -90.0, 90.0
SAFE_SPEED = 3
OPEN = (-35.0, 35.0)
CLOSED = (90.0, -90.0)

PORT_PATTERNS = ["/dev/cu.usbmodem*", "/dev/cu.usbserial*", "/dev/ttyACM*", "/dev/ttyUSB*"]


def find_ports():
    """All candidate USB serial ports on this machine (macOS: cu.* preferred over tty.*)."""
    ports = []
    for pat in PORT_PATTERNS:
        ports += sorted(glob.glob(pat))
    return ports


def find_port():
    """Return the single hand port, or raise RuntimeError with a clear message."""
    ports = find_ports()
    if not ports:
        raise RuntimeError(
            "No USB serial port found. Is the USB cable plugged into the driver board and the Mac? "
            "(looked for: " + ", ".join(PORT_PATTERNS) + ")")
    if len(ports) > 1:
        raise RuntimeError(f"Several serial ports found {ports}; pass one with --port.")
    return ports[0]
