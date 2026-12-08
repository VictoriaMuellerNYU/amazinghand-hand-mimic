"""Robot poses for rock paper scissors. Every move goes through HandDriver.set_curls
(clamping, speed limit, first-move confirmation, safe stop all stay in hand_driver.py).

Poses (curl 0 = open, 1 = closed; TASK_RPS.md):
    rock     index 1, middle 1, ring 1, thumb 1
    paper    index 0, middle 0, ring 0, thumb 0
    scissors index 0, middle 0, ring 1, thumb 1   (thumb folded over the ring finger)

pump() is one half of a countdown squeeze: it loosens the fist to curl 1 - amplitude and
returns at once (no sleep, so the camera loop keeps running). The caller brings the hand back
with show(driver, "rock") a moment later. Amplitude, speed and timing are chosen in checkpoint 2.
"""
from hand_config import SAFE_SPEED

ROBOT_FINGERS = ("index", "middle", "ring", "thumb")
POSES = {
    "rock": {"index": 1.0, "middle": 1.0, "ring": 1.0, "thumb": 1.0},
    "paper": {"index": 0.0, "middle": 0.0, "ring": 0.0, "thumb": 0.0},
    "scissors": {"index": 0.0, "middle": 0.0, "ring": 1.0, "thumb": 1.0},
}


def show(driver, pose, speed=SAFE_SPEED):
    """Move to rock / paper / scissors. Returns the {servo id: angle} the driver sent."""
    if pose not in POSES:
        raise ValueError(f"unknown pose {pose!r}; expected one of {list(POSES)}")
    return driver.set_curls(POSES[pose], speed)


def pump_curls(amplitude):
    """The loosened fist of a pump: every finger at curl 1 - amplitude (amplitude 0..1)."""
    amplitude = float(amplitude)
    if not 0.0 <= amplitude <= 1.0:
        raise ValueError(f"pump amplitude must be in [0, 1], got {amplitude}")
    return {f: 1.0 - amplitude for f in ROBOT_FINGERS}


def pump(driver, amplitude, speed=SAFE_SPEED):
    """First half of a squeeze: loosen the fist. Call show(driver, "rock") to close it again."""
    return driver.set_curls(pump_curls(amplitude), speed)


# Chosen in checkpoint 2 (option A): when thumb and index both close, the thumb goes first and
# index, middle and ring follow together 100 ms later. 0 ms: thumb hits the index at speed 7;
# 50 and 100 ms: clean (2/2 each); 100 ms keeps a margin. Option B (same start, fingers at speed 5)
# was also clean; both looked fine to the user.
STAGGER_S = 0.1
LATE_FINGERS = ("index", "middle", "ring")
# The collision was only seen at speed 7; paper -> rock at speed 3 was clean (checkpoint 1), and the
# 100 ms wait made the speed-3 countdown pump land 51-196 ms after SHOOT. So: stagger only above this.
STAGGER_ABOVE_SPEED = 3
# Countdown pump (checkpoint 2, chosen by the user): curl 1.0 -> 0.8 (25 deg dip), speed 3.
PUMP_AMPLITUDE = 0.2


class PoseMover:
    """Same moves as show() / pump(), plus the finger stagger from checkpoint 2.

    At speed 7 the thumb hits the index finger when both CLOSE at the same time (paper -> rock,
    and the closing half of a pump). Closing the index first was tried (200 ms): the thumb then
    lands on the closed index and stops ~4.5 deg short (85 instead of 90), so the hand doesn't
    close fully. So: if a command closes both the thumb and the index, every finger except the
    `late` ones (default: the index) goes at once, and the late ones follow `stagger` s later
    and/or at the lower speed `late_speed` (the thumb is already at the maximum speed 7, so
    "thumb faster" = the other fingers slower).
    Non-blocking: call update() often (every camera frame / read sweep); it sends them when due.
    Moves that do not close both (everything out of rock, scissors -> rock) go out in one command,
    and so does every move at speed <= STAGGER_ABOVE_SPEED (no collision there).
    """

    def __init__(self, driver, stagger=STAGGER_S, late=LATE_FINGERS, late_speed=None, clock=None):
        import time
        self.d = driver
        self.stagger = float(stagger)
        self.late = tuple(late)
        self.late_speed = late_speed      # None = same speed as the command
        self.clock = clock or time.perf_counter
        self.curls = {}          # last curl SENT per finger (missing = unknown, e.g. before the 1st move)
        self.pending = None      # (time due, {finger: curl}, speed)

    @property
    def busy(self):
        """True while the late fingers have not been sent yet."""
        return self.pending is not None

    def _closing(self, finger, new):
        old = self.curls.get(finger)
        return old is not None and new > old + 1e-9   # unknown start (first move): no stagger

    def set_curls(self, curls, speed=SAFE_SPEED, t=None):
        t = self.clock() if t is None else t
        self.pending = None      # a new command replaces fingers that are still waiting
        if ((self.stagger > 0 or self.late_speed is not None) and speed > STAGGER_ABOVE_SPEED
                and "thumb" in curls and "index" in curls
                and self._closing("thumb", curls["thumb"]) and self._closing("index", curls["index"])):
            now = {f: c for f, c in curls.items() if f not in self.late}
            later = {f: c for f, c in curls.items() if f in self.late}
            late_speed = speed if self.late_speed is None else min(speed, self.late_speed)
            sent = self.d.set_curls(now, speed)
            self.curls.update(now)
            if self.stagger > 0:
                self.pending = (t + self.stagger, later, late_speed)
            else:                         # same moment, lower speed
                sent = {**sent, **self.d.set_curls(later, late_speed)}
                self.curls.update(later)
            return sent
        sent = self.d.set_curls(curls, speed)
        self.curls.update(curls)
        return sent

    def update(self, t=None):
        """Send the late fingers if their time has come. Returns True if they were sent now."""
        if self.pending is None:
            return False
        t = self.clock() if t is None else t
        due, later, speed = self.pending
        if t < due:
            return False
        self.pending = None
        self.d.set_curls(later, speed)
        self.curls.update(later)
        return True

    def show(self, pose, speed=SAFE_SPEED, t=None):
        if pose not in POSES:
            raise ValueError(f"unknown pose {pose!r}; expected one of {list(POSES)}")
        return self.set_curls(POSES[pose], speed, t)

    def pump(self, amplitude, speed=SAFE_SPEED, t=None):
        return self.set_curls(pump_curls(amplitude), speed, t)


# ---------------------------------------------------------------- game actions -> pose commands
READY_SPEED = 3          # ready (go to rock), pump, open: always speed 3 (ground rules)
THROW_SPEED = 7          # the robot's throw (checkpoint 2: rock->paper 376 ms, rock->scissors 367 ms)


class VirtualHand:
    """Stand-in for PoseMover in --dry-run: same set_curls / update interface, moves nothing.
    Remembers the last commanded curls so the screen can draw the robot."""

    def __init__(self):
        self.curls = {f: 0.0 for f in ROBOT_FINGERS}   # starts open
        self.speed = None
        self.log = []                                  # (t, curls, speed)

    def set_curls(self, curls, speed=SAFE_SPEED, t=None):
        self.curls.update(curls)
        self.speed = speed
        self.log.append((t, dict(curls), speed))
        return curls

    def update(self, t=None):
        return False

    def pose_name(self):
        for name, c in POSES.items():
            if all(abs(self.curls[f] - c[f]) < 1e-6 for f in ROBOT_FINGERS):
                return name
        return "pump" if all(0 < self.curls[f] < 1 for f in ROBOT_FINGERS) else "?"


class LiveHand(VirtualHand):
    """Live backend for ActionPlayer: every command goes PoseMover -> HandDriver (the only code that
    writes to the servos); like VirtualHand it remembers the commanded curls for the screen."""

    def __init__(self, mover, clock=None):
        import time
        super().__init__()
        self.m = mover
        self.clock = clock or time.perf_counter
        self.t_write = None          # clock right after the last command was written

    def set_curls(self, curls, speed=SAFE_SPEED, t=None):
        sent = self.m.set_curls(curls, speed, t)
        self.t_write = self.clock()
        super().set_curls(curls, speed, t)
        return sent

    def update(self, t=None):
        return self.m.update(t)


class ActionPlayer:
    """Turns rps_logic actions into pose commands on a backend (PoseMover live, VirtualHand dry).
    Non-blocking: call handle() for every action and update() every frame.
      ready        -> rock at READY_SPEED
      pump k       -> loosen to PUMP_AMPLITUDE now, back to rock `pump_down` s later (READY_SPEED)
      throw g      -> pose g at throw_speed (cancels a pending pump close)
      open         -> paper at READY_SPEED
    """

    def __init__(self, backend, beat=0.7, pump_amplitude=PUMP_AMPLITUDE, pump_down=None,
                 throw_speed=THROW_SPEED, clock=None):
        import time
        self.b = backend
        self.pump_amplitude = pump_amplitude
        self.pump_down = beat / 2 if pump_down is None else pump_down
        self.throw_speed = throw_speed
        self.clock = clock or time.perf_counter
        self._close_at = None
        self.last_throw = None      # (t, gesture)

    def handle(self, action, t=None):
        t = self.clock() if t is None else t
        kind = action.kind
        if kind == "ready":
            self._close_at = None
            self.b.set_curls(POSES["rock"], READY_SPEED, t)
        elif kind == "pump":
            self.b.set_curls(pump_curls(self.pump_amplitude), READY_SPEED, t)
            self._close_at = t + self.pump_down
        elif kind == "throw":
            self._close_at = None
            self.b.set_curls(POSES[action.arg], self.throw_speed, t)
            self.last_throw = (t, action.arg)
        elif kind == "open":
            self._close_at = None
            self.b.set_curls(POSES["paper"], READY_SPEED, t)
        else:
            raise ValueError(f"unknown action {kind!r}")

    def update(self, t=None):
        t = self.clock() if t is None else t
        if self._close_at is not None and t >= self._close_at:
            self._close_at = None
            self.b.set_curls(POSES["rock"], READY_SPEED, t)
        self.b.update(t)
