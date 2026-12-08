"""Webcam + MediaPipe HandLandmarker (Tasks API). No robot.

Keeps ONLY the right hand. Draws its 21 landmarks, FPS, state, and a curl bar per finger
(0 = open, 1 = fist) once calibration.json has an open hand and a fist.

Run:  hand_mimic/run.sh hand_mimic/tracker.py [--method mixed|world|img] [--filter none|avg|euro]
      keys: o = record open hand, f = record fist, q / Esc = quit

Left/right: we flip the camera frame horizontally (selfie/mirror view) before detection.
On this Mac with mediapipe 1.3.0 (Tasks API) the Left/Right labels on that mirrored image
come out REVERSED (user's left hand, palm to camera, was labelled "Right 0.96"), so by
default we swap them (swap_labels=True). --no-swap / --no-mirror exist only for testing.
"""
import os

os.environ.setdefault("GLOG_minloglevel", "2")       # quiet MediaPipe C++ logs
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")

import argparse  # noqa: E402
import collections  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import statistics  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
from dataclasses import dataclass, field  # noqa: E402

import cv2  # noqa: E402
import mediapipe as mp  # noqa: E402
from mediapipe.tasks.python import BaseOptions, vision  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_PATH = os.path.join(HERE, "models", "hand_landmarker.task")
CONNECTIONS = [(c.start, c.end) for c in vision.HandLandmarksConnections.HAND_CONNECTIONS]


@dataclass
class HandResult:
    landmarks: list          # 21 x (x, y, z), x/y normalized to the (mirrored) image
    world: list              # 21 x (x, y, z) in metres, origin near the hand centre
    label: str               # "Right" / "Left" after the optional swap
    score: float


@dataclass
class TrackResult:
    frame: object            # BGR image as shown (mirrored if mirror=True)
    right: HandResult = None # the right hand, or None
    hands: list = field(default_factory=list)  # all detected hands
    t_capture: float = 0.0   # perf_counter when the frame was read
    t_done: float = 0.0      # perf_counter when detection finished
    read_ms: float = 0.0     # time spent in cap.read()
    detect_ms: float = 0.0   # time spent in MediaPipe
    fps: float = 0.0         # frames per second over the last ~1 s
    prep_ms: float = 0.0     # flip + colour conversion

    @property
    def state(self):
        if self.right is not None:
            return "RIGHT hand"
        if self.hands:
            return "only " + "/".join(h.label.upper() for h in self.hands) + " hand (ignored)"
        return "no hand"


# ---------------------------------------------------------------- finger curl
# base -> tip landmark pairs. thumb_alt (tip 4 -> little-finger base 17) is a second thumb
# measure, logged to compare: folding the thumb into the palm moves mostly at its root,
# so 2 -> 4 may change little.
SEGMENTS = {"index": (5, 8), "middle": (9, 12), "ring": (13, 16), "thumb": (2, 4), "thumb_alt": (4, 17)}
ROBOT_FINGERS = ["index", "middle", "ring", "thumb"]
# Two ways to make the distance independent of how far the hand is from the camera:
#   world: 3D distance in MediaPipe's world landmarks (metres, model-estimated hand scale)
#   img:   2D image distance divided by palm size (wrist 0 -> middle base 9) in the same image
METHODS = ("world", "img")
DEFAULT_METHOD = "world"
# Which (method, segment) drives each robot finger. Chosen from test_curl run 2026-12-06 22:12:
#  - thumb 2->4 barely changes (open 0.063 m, fist 0.065 m) -> useless; thumb_alt (4->17) works
#  - world under-reads single-finger bends (index 0.37, middle 0.44, ring 0.62; img 1.00)
#  - only world thumb_alt stayed within 0.1 when stepping back 50 cm (0.08; img thumb_alt 0.12)
CURL_SOURCE = {"index": ("img", "index"), "middle": ("img", "middle"),
               "ring": ("img", "ring"), "thumb": ("world", "thumb_alt")}
CALIB_PATH = os.path.join(HERE, "calibration.json")


def _dist(a, b):
    return math.sqrt(sum((p - q) ** 2 for p, q in zip(a, b)))


def finger_distances(hand, width, height):
    """{method: {segment: distance}} for one hand. img uses pixels so x and y have equal scale."""
    px = [(x * width, y * height) for x, y, _ in hand.landmarks]
    palm = _dist(px[0], px[9]) or 1e-9
    return {
        "world": {k: _dist(hand.world[a], hand.world[b]) for k, (a, b) in SEGMENTS.items()},
        "img": {k: _dist(px[a], px[b]) / palm for k, (a, b) in SEGMENTS.items()},
    }


class Calibration:
    """Open-hand and fist distance per segment and method; curl = (open - d) / (open - fist)."""

    def __init__(self, path=CALIB_PATH):
        self.path = path
        self.data = {m: {} for m in METHODS}   # data[method][segment] = {"open": d, "fist": d}
        self.info = {}
        if os.path.exists(path):
            with open(path) as f:
                saved = json.load(f)
            for m in METHODS:
                self.data[m] = saved.get(m, {})
            self.info = saved.get("info", {})

    def record(self, pose, samples):
        """pose 'open' or 'fist'; samples: list of finger_distances() dicts. Saves to disk."""
        for m in METHODS:
            for k in SEGMENTS:
                vals = [s[m][k] for s in samples]
                self.data[m].setdefault(k, {})[pose] = statistics.mean(vals)
        self.info[pose] = {"frames": len(samples), "time": time.strftime("%Y-%m-%d %H:%M:%S")}
        self.save()

    def save(self):
        with open(self.path, "w") as f:
            json.dump({**self.data, "info": self.info}, f, indent=2)

    def ready(self, method=DEFAULT_METHOD):
        return all("open" in self.data[method].get(k, {}) and "fist" in self.data[method].get(k, {})
                   for k in SEGMENTS)

    def curls(self, dists, method=DEFAULT_METHOD, clip=True):
        """{segment: curl}; 0 = open, 1 = fist. clip=False keeps raw values (for testing)."""
        out = {}
        for k in SEGMENTS:
            c = self.data[method].get(k, {})
            if "open" not in c or "fist" not in c or abs(c["open"] - c["fist"]) < 1e-9:
                out[k] = None
                continue
            v = (c["open"] - dists[method][k]) / (c["open"] - c["fist"])
            out[k] = min(1.0, max(0.0, v)) if clip else v
        return out

    def ready_robot(self, source=None):
        source = source or CURL_SOURCE
        return all(k in self.data[m] and "open" in self.data[m][k] and "fist" in self.data[m][k]
                   for m, k in source.values())

    def robot_curls(self, dists, source=None, clip=True):
        """{robot finger: curl} using CURL_SOURCE (method + segment per finger)."""
        source = source or CURL_SOURCE
        per = {m: self.curls(dists, m, clip) for m in {m for m, _ in source.values()}}
        return {f: per[m][k] for f, (m, k) in source.items()}


# ---------------------------------------------------------------- smoothing
FILTERS = ("none", "avg", "euro")
EURO_MIN_CUTOFF = 1.0   # Hz: smoothing while the hand is still (lower = smoother, more lag)
EURO_BETA = 3.0         # how fast the cutoff rises with speed (per curl unit/s); from test_filters --sweep
EURO_D_CUTOFF = 1.0     # Hz: smoothing of the speed estimate


class _OneEuro:
    """One-Euro filter (Casiez et al., CHI 2012) for one value with real timestamps."""

    def __init__(self, min_cutoff, beta, d_cutoff):
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self.x = self.dx = self.t = None

    @staticmethod
    def _alpha(cutoff, dt):
        tau = 1.0 / (2 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def __call__(self, x, t):
        if self.x is None:
            self.x, self.dx, self.t = x, 0.0, t
            return x
        dt = max(t - self.t, 1e-4)
        dx = (x - self.x) / dt
        a_d = self._alpha(self.d_cutoff, dt)
        self.dx = a_d * dx + (1 - a_d) * self.dx
        a = self._alpha(self.min_cutoff + self.beta * abs(self.dx), dt)
        self.x = a * x + (1 - a) * self.x
        self.t = t
        return self.x


class CurlFilter:
    """Smooths {finger: curl}. kind: none | avg (N-frame moving average) | euro (One-Euro).
    Feed UNCLIPPED curls and clip afterwards (clipping first would hide noise near 0 and 1).
    Call reset() when the hand was lost, so old values don't leak into the new pose."""

    def __init__(self, kind="none", n_avg=3, min_cutoff=EURO_MIN_CUTOFF, beta=EURO_BETA,
                 d_cutoff=EURO_D_CUTOFF):
        if kind not in FILTERS:
            raise ValueError(f"filter must be one of {FILTERS}")
        self.kind, self.n_avg = kind, n_avg
        self.euro_args = (min_cutoff, beta, d_cutoff)
        self.reset()

    def reset(self):
        self._hist = {}
        self._euro = {}

    def __call__(self, curls, t):
        out = {}
        for f, v in curls.items():
            if v is None or self.kind == "none":
                out[f] = v
            elif self.kind == "avg":
                h = self._hist.setdefault(f, collections.deque(maxlen=self.n_avg))
                h.append(v)
                out[f] = sum(h) / len(h)
            else:
                e = self._euro.setdefault(f, _OneEuro(*self.euro_args))
                out[f] = e(v, t)
        return out


def clip01(curls):
    return {f: (None if v is None else min(1.0, max(0.0, v))) for f, v in curls.items()}


class ThreadedCapture:
    """Reads the camera in a background thread; read() returns the NEWEST frame it has not
    returned before (waits for one if needed). So slow processing skips old frames instead
    of falling a whole camera frame behind."""

    STARTUP_TIMEOUT = 8.0
    FRAME_TIMEOUT = 2.0

    def __init__(self, cap):
        self.cap = cap
        self._cond = threading.Condition()
        self._frame, self._t, self._seq, self._last_seq = None, 0.0, 0, 0
        self._ok = True
        self._run = True
        self._th = threading.Thread(target=self._loop, daemon=True)
        self._th.start()

    def _loop(self):
        frame_deadline = time.monotonic() + self.STARTUP_TIMEOUT
        while self._run:
            ok, frame = self.cap.read()
            t = time.perf_counter()
            # AVFoundation can return an empty read at startup or between frames.
            if not ok and time.monotonic() < frame_deadline:
                time.sleep(0.05)
                continue
            if ok:
                frame_deadline = time.monotonic() + self.FRAME_TIMEOUT
            with self._cond:
                self._ok = ok
                if ok:
                    self._frame, self._t, self._seq = frame, t, self._seq + 1
                self._cond.notify_all()
            if not ok:
                break

    def read(self):
        with self._cond:
            timeout = self.STARTUP_TIMEOUT if self._last_seq == 0 else self.FRAME_TIMEOUT
            self._cond.wait_for(lambda: self._seq > self._last_seq or not self._ok, timeout=timeout)
            if self._seq == self._last_seq:
                return False, None
            self._last_seq = self._seq
            self.frame_time = self._t   # when this frame arrived from the camera
            return True, self._frame

    def release(self):
        self._run = False
        self._th.join(timeout=1.0)
        self.cap.release()


class HandTracker:
    def __init__(self, camera=0, capture=None, mirror=True, swap_labels=True,
                 num_hands=2, min_score=0.5, model_path=MODEL_PATH, width=640, height=480,
                 threaded=True):
        # defaults chosen from tools/diag_fps.py: with a hand in view, 1280x720 unthreaded = 15.0 FPS
        # (each loop missed every 2nd camera frame); 640x480 + capture thread = 27.7 FPS
        if not os.path.exists(model_path):
            raise FileNotFoundError(f"MediaPipe model missing: {model_path}")
        if capture is None:
            capture = cv2.VideoCapture(camera, cv2.CAP_AVFOUNDATION)
            if width:
                capture.set(cv2.CAP_PROP_FRAME_WIDTH, width)
            if height:
                capture.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
            if not capture.isOpened():
                raise RuntimeError(f"cannot open camera {camera} (camera permission for this terminal app?)")
        self.cap = ThreadedCapture(capture) if threaded else capture
        self.num_hands = num_hands
        self.mirror = mirror
        self.swap_labels = swap_labels
        self.min_score = min_score
        opts = vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=model_path),
            running_mode=vision.RunningMode.VIDEO,
            num_hands=num_hands,
            min_hand_detection_confidence=0.5,
            min_hand_presence_confidence=0.5,
            min_tracking_confidence=0.5,
        )
        self.landmarker = vision.HandLandmarker.create_from_options(opts)
        self._t0 = time.perf_counter()
        self._last_ts = -1
        self._times = collections.deque()

    def read(self):
        """Grab one frame and detect. Returns TrackResult, or None if the camera gave no frame."""
        t0 = time.perf_counter()
        ok, frame = self.cap.read()
        t_read = t_cap = time.perf_counter()
        if not ok or frame is None:
            return None
        t_cap = getattr(self.cap, "frame_time", t_cap)  # threaded: when the camera delivered it
        if self.mirror:
            frame = cv2.flip(frame, 1)
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        t_prep = time.perf_counter()
        ts = int((t_cap - self._t0) * 1000)
        ts = max(ts, self._last_ts + 1)      # VIDEO mode needs strictly increasing timestamps
        self._last_ts = ts
        res = self.landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts)
        t_done = time.perf_counter()

        hands = []
        for lms, wlms, hd in zip(res.hand_landmarks, res.hand_world_landmarks, res.handedness):
            label, score = hd[0].category_name, float(hd[0].score)
            if self.swap_labels:
                label = {"Left": "Right", "Right": "Left"}.get(label, label)
            hands.append(HandResult([(p.x, p.y, p.z) for p in lms], [(p.x, p.y, p.z) for p in wlms],
                                    label, score))
        rights = [h for h in hands if h.label == "Right" and h.score >= self.min_score]
        right = max(rights, key=lambda h: h.score) if rights else None

        self._times.append(t_done)
        while self._times and t_done - self._times[0] > 1.0:
            self._times.popleft()
        fps = (len(self._times) - 1) / (self._times[-1] - self._times[0]) if len(self._times) > 1 else 0.0
        return TrackResult(frame, right, hands, t_cap, t_done, (t_read - t0) * 1000,
                           (t_done - t_prep) * 1000, fps, (t_prep - t_read) * 1000)

    def close(self):
        try:
            self.landmarker.close()
        finally:
            self.cap.release()


def draw(result, extra_lines=()):
    """Draw the right hand's landmarks and the status text onto result.frame (in place)."""
    img = result.frame
    h, w = img.shape[:2]
    for hand in result.hands:
        is_right = hand is result.right
        pts = [(int(x * w), int(y * h)) for x, y, _ in hand.landmarks]
        if is_right:
            for a, b in CONNECTIONS:
                cv2.line(img, pts[a], pts[b], (255, 255, 255), 2)
            for i, p in enumerate(pts):
                cv2.circle(img, p, 5, (0, 0, 255) if i in (4, 8, 12, 16, 20) else (0, 200, 0), -1)
        else:  # ignored hand: only a grey box, so we can see it was seen and ignored
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            cv2.rectangle(img, (min(xs), min(ys)), (max(xs), max(ys)), (128, 128, 128), 1)
        cv2.putText(img, f"{hand.label} {hand.score:.2f}", (pts[0][0] - 30, pts[0][1] + 25),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0) if is_right else (128, 128, 128), 2)

    color = (0, 200, 0) if result.right is not None else (0, 0, 255)
    lines = [f"FPS {result.fps:4.1f}   detect {result.detect_ms:4.1f} ms",
             result.state, *extra_lines]
    for i, text in enumerate(lines):
        y = 30 + 30 * i
        cv2.putText(img, text, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 4)
        cv2.putText(img, text, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.8, color if i == 1 else (255, 255, 255), 2)
    return img


def draw_curls(img, curls, title="curl"):
    """One horizontal bar per robot finger (0 = open, 1 = fist) at the bottom left."""
    h = img.shape[0]
    x0, bw, bh = 10, 200, 18
    y0 = h - 20 - (bh + 8) * (len(ROBOT_FINGERS) + 1)
    cv2.putText(img, title, (x0, y0), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
    for i, f in enumerate(ROBOT_FINGERS):
        y = y0 + 10 + i * (bh + 8)
        v = curls.get(f) if curls else None
        cv2.rectangle(img, (x0 + 70, y), (x0 + 70 + bw, y + bh), (60, 60, 60), -1)
        if v is not None:
            cv2.rectangle(img, (x0 + 70, y), (x0 + 70 + int(bw * v), y + bh), (0, 200, 255), -1)
        cv2.putText(img, f, (x0, y + bh - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        txt = f"{v:.2f}" if v is not None else "--"
        cv2.putText(img, txt, (x0 + 80 + bw, y + bh - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    return img


class CalibRecorder:
    """Press o / f: average the next ~1 s of right-hand frames into the calibration."""

    def __init__(self, calib, seconds=1.0):
        self.calib, self.seconds = calib, seconds
        self.pose, self.t_end, self.samples = None, 0.0, []

    def start(self, pose):
        self.pose, self.t_end, self.samples = pose, time.perf_counter() + self.seconds, []

    def update(self, result):
        """Feed every frame. Returns a status text while recording / just after."""
        if self.pose is None:
            return None
        if result.right is not None:
            h, w = result.frame.shape[:2]
            self.samples.append(finger_distances(result.right, w, h))
        if time.perf_counter() < self.t_end:
            return f"recording {self.pose.upper()} ... ({len(self.samples)} frames)"
        pose, n = self.pose, len(self.samples)
        self.pose = None
        if n < 10:
            return f"{pose} NOT saved: only {n} frames with the right hand"
        self.calib.record(pose, self.samples)
        return f"{pose} saved ({n} frames)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--no-mirror", action="store_true", help="don't flip the image (labels may swap)")
    ap.add_argument("--no-swap", action="store_true", help="use MediaPipe's Left/Right labels as they are")
    ap.add_argument("--method", choices=("mixed",) + METHODS, default="mixed",
                    help="mixed = CURL_SOURCE (img fingers, world thumb_alt)")
    ap.add_argument("--filter", choices=FILTERS, default="euro", help="curl smoothing (euro chosen in checkpoint 5)")
    args = ap.parse_args()

    tr = HandTracker(camera=args.camera, mirror=not args.no_mirror, swap_labels=not args.no_swap)
    calib = Calibration()
    rec = CalibRecorder(calib)
    filt = CurlFilter(args.filter)
    last_seen = 0.0
    msg, msg_until = "", 0.0
    print("keys: o = record OPEN hand, f = record FIST (1 s each), q / Esc = quit")
    print(f"calibration file: {calib.path} ({'loaded' if calib.ready_robot() else 'not complete yet'})")
    try:
        while True:
            r = tr.read()
            if r is None:
                print("camera returned no frame")
                break
            status = rec.update(r)
            if status:
                msg, msg_until = status, time.perf_counter() + 2.0
                if "saved" in status:
                    print(status)
            curls = None
            ready = calib.ready_robot() if args.method == "mixed" else calib.ready(args.method)
            if r.right is not None and ready:
                h, w = r.frame.shape[:2]
                d = finger_distances(r.right, w, h)
                raw = calib.robot_curls(d, clip=False) if args.method == "mixed" \
                    else calib.curls(d, args.method, clip=False)
                if r.t_capture - last_seen > 0.5:   # hand was lost: start the filter fresh
                    filt.reset()
                last_seen = r.t_capture
                curls = clip01(filt(raw, r.t_capture))
            lines = [msg] if time.perf_counter() < msg_until else []
            if not ready:
                lines.append("not calibrated: press o (open hand), then f (fist)")
            img = draw_curls(draw(r, lines), curls, f"curl ({args.method}, filter {args.filter})")
            cv2.imshow("tracker (o open, f fist, q quit)", img)
            k = cv2.waitKey(1) & 0xFF
            if k in (ord("q"), 27):
                break
            if k == ord("o"):
                rec.start("open")
            elif k == ord("f"):
                rec.start("fist")
    finally:
        tr.close()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
