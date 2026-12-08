"""The ONLY code that writes to the AmazingHand servos.

Safety, all enforced here (callers cannot skip it):
- every finger angle is clamped to [-90, 90] deg; NaN/inf is refused
- speed is clamped to [1, 7] (on SCS servos speed 0 means "full speed", so 0 is never sent)
- the first move of a session prints the 8 target angles and waits for Enter
- safe_stop(): open the hand slowly (speed 3), wait for it to settle, then torque OFF
- use it as a context manager: any exception, Ctrl+C or SIGTERM runs safe_stop()

Angles are "relative" degrees: goal sent to servo k = deg2rad(MIDDLE_POS[k-1] + angle).

Usage:
    with HandDriver() as hand:
        hand.set_curl("index", 0.5)
        hand.wait_settled()
        print(hand.read_angles())
"""
import math
import signal
import time

import numpy as np

from hand_config import (ANGLE_MAX, ANGLE_MIN, BAUDRATE, FINGERS, MIDDLE_POS, OPEN,
                         SAFE_SPEED, SERVO_IDS, find_port)

SPEED_MIN, SPEED_MAX = 1, 7
TORQUE_ON, TORQUE_OFF = 1, 0  # value 0 = off, as in Pollen's AHControl (Rust) code
WRITE_PAUSE_S = 0.0002        # same short pauses as the official demo


def clamp_angle(a):
    a = float(a)
    if not math.isfinite(a):
        raise ValueError(f"angle must be a finite number, got {a}")
    return max(ANGLE_MIN, min(ANGLE_MAX, a))


def clamp_speed(s):
    s = float(s)
    if not math.isfinite(s):
        raise ValueError(f"speed must be a finite number, got {s}")
    s = max(SPEED_MIN, min(SPEED_MAX, s))
    return int(s) if s.is_integer() else s  # send 3, like the demo, not 3.0


def curl_to_angles(curl):
    """curl 0 = open (-35, 35), 1 = closed (90, -90). Curl is clamped to [0, 1]."""
    curl = float(curl)
    if not math.isfinite(curl):
        raise ValueError(f"curl must be a finite number, got {curl}")
    curl = max(0.0, min(1.0, curl))
    bend = -35.0 + 125.0 * curl
    return bend, -bend


def _scalar(v):
    if isinstance(v, (list, tuple, np.ndarray)):
        return float(v[0])
    return float(v)


class HandDriver:
    def __init__(self, port=None, controller=None, confirm_first_move=True,
                 input_fn=input, print_fn=print, timeout=0.1):
        """controller: pass a fake for tests; otherwise a real Scs0009PyController is opened."""
        self.print = print_fn
        self.input = input_fn
        self.confirm_first_move = confirm_first_move
        if controller is None:
            from rustypot import Scs0009PyController
            self.port = port or find_port()
            controller = Scs0009PyController(serial_port=self.port, baudrate=BAUDRATE,
                                             timeout=timeout)
        else:
            self.port = port or "fake"
        self.c = controller
        self.targets = {sid: None for sid in SERVO_IDS}  # last commanded relative angle
        self.torque_on = False
        self._stopped = False
        self._old_handlers = {}

    # ---------- context manager / signals ----------
    def __enter__(self):
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                self._old_handlers[sig] = signal.signal(sig, self._on_signal)
            except ValueError:  # not in main thread
                pass
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is not None and exc_type is not KeyboardInterrupt:
            self.print(f"\n!! error: {exc_type.__name__}: {exc} -> safe stop")
        self.safe_stop()
        for sig, h in self._old_handlers.items():
            signal.signal(sig, h)
        return exc_type is KeyboardInterrupt  # Ctrl+C: stop quietly, no traceback

    def _on_signal(self, signum, frame):
        raise KeyboardInterrupt(f"signal {signum}")

    # ---------- low level ----------
    def _write_servo(self, sid, rel_deg, speed):
        self.c.write_goal_speed(sid, speed)
        time.sleep(WRITE_PAUSE_S)
        self.c.write_goal_position(sid, float(np.deg2rad(MIDDLE_POS[sid - 1] + rel_deg)))
        self.targets[sid] = rel_deg

    def _enable_torque_holding(self):
        """Torque on WITHOUT a jump: first set each goal to where the servo is now."""
        for sid in SERVO_IDS:
            raw = _scalar(self.c.read_present_position(sid))
            self.c.write_goal_speed(sid, SAFE_SPEED)
            time.sleep(WRITE_PAUSE_S)
            self.c.write_goal_position(sid, raw)
        for sid in SERVO_IDS:
            self.c.write_torque_enable(sid, TORQUE_ON)
        self.torque_on = True

    def _confirm(self, new_targets, speed):
        current = self.read_angles()
        self.print("\nFIRST MOVE of this session. 8 target angles (deg, relative to MiddlePos):")
        self.print(f"{'finger':<7} {'id':>2} {'now':>7} {'target':>7}")
        for finger, ids in FINGERS.items():
            for sid in ids:
                now = current.get(sid)
                now_s = f"{now:7.1f}" if now is not None else "      ?"
                tgt = new_targets.get(sid)
                tgt_s = f"{tgt:7.1f}" if tgt is not None else "   hold"
                self.print(f"{finger:<7} {sid:>2} {now_s} {tgt_s}")
        self.print(f"speed {speed}")
        try:
            self.input("Press Enter to move the hand (Ctrl+C to abort) ... ")
        except EOFError:
            raise RuntimeError(
                "no keyboard input (stdin closed), so the first move cannot be confirmed; "
                "the hand was NOT moved. Run with 'hand_mimic/run.sh <script>' "
                "(plain 'conda run' gives Python no stdin)") from None
        self.confirm_first_move = False

    # ---------- public API ----------
    def set_pose(self, pose, speed=SAFE_SPEED):
        """pose: {finger: (theta1, theta2)} in relative degrees. Clamped here."""
        if self._stopped:
            raise RuntimeError("driver was stopped; create a new HandDriver")
        speed = clamp_speed(speed)
        new = {}
        for finger, (t1, t2) in pose.items():
            id1, id2 = FINGERS[finger]
            new[id1], new[id2] = clamp_angle(t1), clamp_angle(t2)
        if self.confirm_first_move:
            self._confirm(new, speed)
        if not self.torque_on:
            self._enable_torque_holding()
        for sid, a in new.items():
            self._write_servo(sid, a, speed)
        return new

    def set_finger(self, finger, theta1, theta2, speed=SAFE_SPEED):
        return self.set_pose({finger: (theta1, theta2)}, speed)

    def set_curl(self, finger, curl, speed=SAFE_SPEED):
        return self.set_pose({finger: curl_to_angles(curl)}, speed)

    def set_curls(self, curls, speed=SAFE_SPEED):
        """curls: {finger: curl 0..1}"""
        return self.set_pose({f: curl_to_angles(v) for f, v in curls.items()}, speed)

    def open_hand(self, speed=SAFE_SPEED):
        return self.set_pose({f: OPEN for f in FINGERS}, speed)

    def read_angles(self):
        """{servo id: relative degrees or None if no answer}"""
        return self.read_servos(SERVO_IDS)

    def read_servos(self, ids):
        """Read-back of only these servos (fast: ~0.5 ms per servo). {id: relative deg or None}"""
        out = {}
        for sid in ids:
            try:
                raw = float(np.rad2deg(_scalar(self.c.read_present_position(sid))))
                out[sid] = raw - MIDDLE_POS[sid - 1]
            except Exception:
                out[sid] = None
        return out

    def errors(self, angles=None):
        """{servo id: read-back minus target} for servos that have a target."""
        angles = angles if angles is not None else self.read_angles()
        return {sid: angles[sid] - t for sid, t in self.targets.items()
                if t is not None and angles.get(sid) is not None}

    def wait_settled(self, tol=5.0, timeout=4.0, still_deg=0.5, poll=0.05):
        """Wait until every commanded servo is within tol of its target, or until
        the positions stop changing (a blocked finger), or timeout. Returns
        (angles, seconds waited, reason)."""
        t0 = time.perf_counter()
        prev = None
        still_count = 0
        while True:
            angles = self.read_angles()
            errs = self.errors(angles)
            if errs and max(abs(e) for e in errs.values()) <= tol:
                return angles, time.perf_counter() - t0, "within tol"
            if prev is not None:
                moved = max((abs(angles[s] - prev[s]) for s in SERVO_IDS
                             if angles[s] is not None and prev[s] is not None), default=0)
                still_count = still_count + 1 if moved < still_deg else 0
                if still_count >= 6:  # ~0.3 s without motion
                    return angles, time.perf_counter() - t0, "stopped moving"
            if time.perf_counter() - t0 > timeout:
                return angles, time.perf_counter() - t0, "timeout"
            prev = angles
            time.sleep(poll)

    def torque_off(self):
        for sid in SERVO_IDS:
            try:
                self.c.write_torque_enable(sid, TORQUE_OFF)
            except Exception as e:
                self.print(f"  torque off failed for servo {sid}: {e}")
        self.torque_on = False

    def safe_stop(self):
        """Open slowly, wait, torque off. Safe to call twice. Ctrl+C is ignored while it runs."""
        if self._stopped:
            return
        self._stopped = True
        try:
            old = signal.signal(signal.SIGINT, signal.SIG_IGN)
        except ValueError:
            old = None
        try:
            if self.torque_on:
                self.print("safe stop: opening the hand slowly (speed 3) ...")
                for finger, ids in FINGERS.items():
                    for sid, a in zip(ids, OPEN):
                        try:
                            self._write_servo(sid, a, SAFE_SPEED)
                        except Exception as e:
                            self.print(f"  open failed for servo {sid}: {e}")
                try:
                    _, dt, why = self.wait_settled(tol=5.0, timeout=4.0)
                    self.print(f"safe stop: hand open ({why}, {dt:.2f} s)")
                except Exception as e:
                    self.print(f"  could not read back: {e}")
            self.torque_off()
            self.print("safe stop: torque off")
        finally:
            if old is not None:
                signal.signal(signal.SIGINT, old)
