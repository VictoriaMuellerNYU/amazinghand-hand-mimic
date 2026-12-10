"""U1 control UI: pick a pose or move one finger at a chosen speed, see the live read-back plot.

Run (from the project folder):
  hand_mimic/run.sh hand_mimic/control_ui.py              # the hand MOVES (Enter in Terminal first)
  hand_mimic/run.sh hand_mimic/control_ui.py --dry-run    # no hand: fake servos that take time to move

Window
  left   pose buttons (open, half, fist, rock, paper, scissors), finger radio + close / open of that
         finger alone, speed radio (1 / 3 / 5 / 7), "Speed comparison", "Save figure"
  right  top: live theta1 / theta2 read-back of the selected finger over the last 5 s (dashed =
         target) with pose, speed, max read-back error and updates/s; bottom: speed comparison
         (theta1 vs time since command, one colour per speed, closing and opening)

Safety (all of it in hand_driver.py / rps_poses.py, nothing new here):
  every command goes PoseMover -> HandDriver (clamping, speed limit, finger stagger at speed > 3,
  Enter before the first move); closing the window, q, Esc or Ctrl+C -> safe stop (open slowly at
  speed 3, torque off). Buttons are greyed out while a command runs. "half" (curl 0.5) is not one of
  the RPS poses, so it runs faster than speed 3 only after it has been reached once at speed 3.
  The speed comparison asks for a click ("Continue: speed 7") before its speed-7 moves.

Servo reads happen in a matplotlib timer (50 Hz) in the main thread; the serial controller is never
used from a second thread. The speed comparison samples the selected servos on a shared time axis
and blocks the window for one move at a time (at most 4 s).

Logs (hand_mimic/logs/):
  control_ui_<time>.csv           every timer tick: t, command, speed, 8 read-back angles, 8 targets
  control_ui_<time>_commands.csv  one row per command: time to reach, max error, updates/s
  control_ui_<time>_compare.csv   speed comparison samples (same columns as speed_test; plot_speed.py)
"""
import argparse
import csv
import os
import signal
import statistics
import sys
import time
from collections import deque

import matplotlib

if "--headless" in sys.argv:
    matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.widgets import Button, RadioButtons  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hand_config import FINGERS, SAFE_SPEED, SERVO_IDS  # noqa: E402
from hand_driver import HandDriver, curl_to_angles  # noqa: E402
from motion_log import TOL, record_group_move  # noqa: E402
from rps_poses import POSES, ROBOT_FINGERS, PoseMover  # noqa: E402

LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
FIG_DIR = os.path.join(LOG_DIR, "figures")
SPEEDS = (1, 3, 5, 7)
TICK_MS = 20                 # 50 Hz timer
WINDOW_S = 5.0               # live plot length
STILL_DEG, STILL_S = 0.5, 0.3
CMD_TIMEOUT_S = 5.0
POSE_CURLS = {
    "open": {f: 0.0 for f in ROBOT_FINGERS},
    "half": {f: 0.5 for f in ROBOT_FINGERS},
    "fist": {f: 1.0 for f in ROBOT_FINGERS},
    **POSES,                 # rock, paper, scissors from rps_poses
}
NEW_POSES = {"half"}         # not in rps_poses.POSES: speed 3 first
# ordinal blue ramp (same as plot_speed.py); theta1 / theta2 in the live plot: blue / orange
RAMP = {1: "#84b9f3", 3: "#338ced", 5: "#1b64be", 7: "#0e3d7e"}
FINGER_STYLES = dict(zip(FINGERS, ("-", "--", "-.", ":")))
C_TH1, C_TH2 = "#2370cd", "#e8710a"
INK, INK_2, GRID, OFF = "#1f1f1f", "#5c5c5c", "#e6e6e6", "#d9d9d9"
BTN, BTN_HOVER = "#f2f2f2", "#dce9fb"


class ControlUI:
    speeds = SPEEDS
    speed_colors = RAMP

    def __init__(self, hand, mover, log_base, clock=time.perf_counter, print_fn=print):
        self.hand, self.mover, self.clock, self.print = hand, mover, clock, print_fn
        self.log_base = log_base
        self.finger, self.speed = "index", SAFE_SPEED
        self.pose_name = "open"
        self.half_ok = False
        self.busy = None             # dict of the running command, or None
        self.compare = None          # speed comparison state, or None
        self.stop_requested = False
        self.t0 = clock()
        self.buf = deque()           # (t, {sid: angle})
        self.draw_times = deque()    # times of live-plot updates (updates/s)
        self.cmd_rows = []
        self.bg = None
        self.compare_data = {}       # (speed, direction, finger) -> samples
        self._open_logs()
        self._build()

    # ------------------------------------------------------------------ logs
    def _open_logs(self):
        self.f_ticks = open(self.log_base + ".csv", "w", newline="")
        self.w_ticks = csv.writer(self.f_ticks)
        self.w_ticks.writerow(["t_s", "command", "speed", "busy"] + [f"a{s}" for s in SERVO_IDS]
                              + [f"target{s}" for s in SERVO_IDS])
        self.f_cmd = open(self.log_base + "_commands.csv", "w", newline="")
        self.w_cmd = csv.writer(self.f_cmd)
        self.w_cmd.writerow(["t_s", "command", "speed", "reached_ms", "how", "max_err_deg", "worst_servo",
                             "updates_per_s"])
        self.f_cmp = None

    def close_logs(self):
        for f in (self.f_ticks, self.f_cmd, self.f_cmp):
            if f is not None and not f.closed:
                f.close()

    # ------------------------------------------------------------------ window
    def _build(self):
        plt.rcParams.update({"font.size": 9, "axes.edgecolor": INK_2, "axes.labelcolor": INK,
                             "xtick.color": INK_2, "ytick.color": INK_2})
        self.fig = fig = plt.figure(figsize=(12, 7))
        try:
            fig.canvas.manager.set_window_title("AmazingHand control")
        except Exception:
            pass
        fig.text(0.02, 0.955, "AmazingHand control", fontsize=13, weight="bold", color=INK)
        self.buttons = {}

        def button(key, rect, label, cb):
            b = Button(fig.add_axes(rect), label, color=BTN, hovercolor=BTN_HOVER)
            b.on_clicked(lambda _e: cb())
            self.buttons[key] = b
            return b

        fig.text(0.02, 0.905, "Hand pose", fontsize=10, weight="bold", color=INK)
        for i, name in enumerate(POSE_CURLS):
            r, c = divmod(i, 2)
            button(f"pose:{name}", [0.02 + c * 0.105, 0.835 - r * 0.065, 0.095, 0.055], name,
                   lambda n=name: self.on_pose(n))

        self._build_finger_controls(fig, button)

        fig.text(0.02, 0.355, "Speed", fontsize=10, weight="bold", color=INK)
        self._build_speed(fig)

        button("compare", [0.02, 0.19, 0.2, 0.06], "Speed comparison", self.on_compare)
        button("save", [0.02, 0.11, 0.2, 0.06], "Save figure", self.on_save)
        self.msg = fig.text(0.02, 0.012, "", fontsize=8.5, color=INK_2)

        # live plot: x = seconds relative to now (fixed axis, so it can be blitted)
        ax = self.ax = fig.add_axes([0.30, 0.58, 0.67, 0.35])
        ax.set_xlim(-WINDOW_S, 0)
        ax.set_ylim(-100, 122)           # top strip for the one-line info text
        ax.set_yticks([-90, -35, 0, 35, 90])
        ax.set_xlabel("time (s, 0 = now)")
        ax.set_ylabel("read-back (°)")
        ax.grid(True, color=GRID, lw=0.6)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        (self.l1,) = ax.plot([], [], color=C_TH1, lw=2, label="θ1", animated=True)
        (self.l2,) = ax.plot([], [], color=C_TH2, lw=2, label="θ2", animated=True)
        self.t1 = ax.axhline(0, color=C_TH1, lw=1, ls=(0, (4, 3)), animated=True)
        self.t2 = ax.axhline(0, color=C_TH2, lw=1, ls=(0, (4, 3)), animated=True)
        self.info = ax.text(0.005, 0.985, "", transform=ax.transAxes, va="top", fontsize=9.5, color=INK,
                            animated=True)
        ax.legend(loc="lower right", frameon=False, title="dashed = target", title_fontsize=8)
        self.ax_title = ax.set_title("", loc="left", fontsize=10, color=INK)

        # speed comparison: closing | opening
        self.cax = []
        for i, title in enumerate(("Speed comparison: closing", "opening")):
            c = fig.add_axes([0.30 + i * 0.35, 0.10, 0.32, 0.36])
            c.set_title(title, loc="left", fontsize=10, color=INK)
            c.set_xlabel("time since command (ms)")
            c.set_ylim(-45, 100)
            c.set_yticks([-35, 0, 45, 90])
            c.grid(True, color=GRID, lw=0.6)
            for side in ("top", "right"):
                c.spines[side].set_visible(False)
            self.cax.append(c)
        self.cax[0].set_ylabel("θ1 read-back (°)")
        self._redraw_compare()

        fig.canvas.mpl_connect("draw_event", self._on_draw)
        fig.canvas.mpl_connect("key_press_event", self._on_key)
        fig.canvas.mpl_connect("close_event", lambda _e: self._on_close())
        self.timer = fig.canvas.new_timer(interval=TICK_MS)
        self.timer.add_callback(self.tick)
        self._set_enabled(True)
        self._title()

    def _build_finger_controls(self, fig, button):
        fig.text(0.02, 0.62, "One finger", fontsize=10, weight="bold", color=INK)
        self.radio_finger = RadioButtons(fig.add_axes([0.02, 0.475, 0.2, 0.135]), list(FINGERS),
                                         active=list(FINGERS).index(self.finger), activecolor=C_TH1)
        self.radio_finger.on_clicked(self.on_finger)
        button("finger:close", [0.02, 0.405, 0.095, 0.055], "close", lambda: self.on_finger_move(1.0))
        button("finger:open", [0.125, 0.405, 0.095, 0.055], "open", lambda: self.on_finger_move(0.0))

    def _build_speed(self, fig):
        self.radio_speed = RadioButtons(fig.add_axes([0.02, 0.29, 0.2, 0.06]), [str(s) for s in self.speeds],
                                        active=self.speeds.index(self.speed), activecolor=C_TH1,
                                        layout="horizontal")
        self.radio_speed.on_clicked(lambda lab: setattr(self, "speed", int(lab)))

    def _title(self):
        self.ax_title.set_text(f"Live read-back: {self.finger} (servos {FINGERS[self.finger][0]}, "
                               f"{FINGERS[self.finger][1]})")

    def say(self, text):
        self.msg.set_text(text)
        self.print(text)
        self.fig.canvas.draw_idle()

    def _set_enabled(self, on):
        for key, b in self.buttons.items():
            if key == "save" or (key == "compare" and self.compare and self.compare.get("await7")):
                on_k = True
            else:
                on_k = on
            b.color = BTN if on_k else OFF
            b.hovercolor = BTN_HOVER if on_k else OFF
            b.ax.set_facecolor(b.color)
            b.label.set_color(INK if on_k else "#9a9a9a")
        self.fig.canvas.draw_idle()

    # ------------------------------------------------------------------ commands
    def _start(self, label, curls):
        if self.busy or self.compare:
            return False
        if label in NEW_POSES and self.speed > SAFE_SPEED and not self.half_ok:
            self.say(f"'{label}' is a new pose: run it once at speed {SAFE_SPEED} first (watch for collisions).")
            return False
        self.mover.set_curls(curls, self.speed)
        t = self.clock()
        self.busy = {"label": label, "speed": self.speed, "t": t, "last_move": t, "ref": None,
                     "draws0": len(self.draw_times)}
        self._set_enabled(False)
        return True

    def on_pose(self, name):
        if self._start(name, POSE_CURLS[name]):
            self.pose_name = name
            self.say(f"{name} at speed {self.speed} ...")

    def on_finger(self, label):
        self.finger = label
        self.buf_trim()
        self._title()
        self.fig.canvas.draw_idle()

    def on_finger_move(self, curl):
        word = "close" if curl else "open"
        if self._start(f"{self.finger} {word}", {self.finger: curl}):
            self.pose_name = f"{self.finger} {word}"
            self.say(f"{self.finger} {word} at speed {self.speed} ...")

    def on_save(self):
        os.makedirs(FIG_DIR, exist_ok=True)
        path = os.path.join(FIG_DIR, f"ui_{time.strftime('%Y%m%d_%H%M%S')}.png")
        self.save_figure(path)
        self.say(f"saved {os.path.relpath(path, os.path.dirname(LOG_DIR))}")
        return path

    def save_figure(self, path):
        # blitted artists are 'animated' and are left out of savefig: show them for the save
        arts = (self.l1, self.l2, self.t1, self.t2, self.info)
        animated = [artist.get_animated() for artist in arts]
        try:
            for artist in arts:
                artist.set_animated(False)
            self.fig.savefig(path, dpi=150)
        finally:
            for artist, was_animated in zip(arts, animated):
                artist.set_animated(was_animated)
            self.fig.canvas.draw_idle()

    # ------------------------------------------------------------------ speed comparison
    def comparison_fingers(self):
        return (self.finger,)

    def on_compare(self):
        if self.compare and self.compare.get("await7"):
            self.compare["await7"] = False
            self.buttons["compare"].label.set_text("Speed comparison")
            self.say(f"speed 7 on {', '.join(self.compare['fingers'])} ...")
            self._set_enabled(False)
            return
        if self.busy or self.compare:
            return
        fingers = self.comparison_fingers()
        if not fingers:
            self.say("Select at least one finger for Speed comparison.")
            return
        # start from an open hand (no finger in the way), at speed 3
        self.mover.set_curls(POSE_CURLS["open"], SAFE_SPEED)
        t = self.clock()
        self.busy = {"label": "open (before comparison)", "speed": SAFE_SPEED, "t": t, "last_move": t,
                     "ref": None, "draws0": len(self.draw_times)}
        self.pose_name = "open"
        steps = [(sp, d, c) for sp in self.speeds for d, c in (("close", 1.0), ("open", 0.0))]
        self.compare = {"fingers": fingers, "steps": steps, "await7": False}
        self.compare_data = {}
        if self.f_cmp is None:
            self.f_cmp = open(self.log_base + "_compare.csv", "w", newline="")
            self.w_cmp = csv.writer(self.f_cmp)
            self.w_cmp.writerow(["speed", "trial", "direction", "t_ms", "theta1", "theta2", "target1",
                                 "target2", "finger"])
        self.compare_run = getattr(self, "compare_run", 0) + 1
        self._redraw_compare()
        self._set_enabled(False)
        self.say(f"speed comparison on {', '.join(fingers)}: opening the hand first (speed 3) ...")

    def _compare_step(self):
        """Record one group move. Called from the timer when idle."""
        c = self.compare
        if c["await7"]:
            return
        if not c["steps"]:
            self.compare = None
            self._set_enabled(True)
            self.say(f"speed comparison done ({', '.join(c['fingers'])}), samples in the _compare.csv log")
            return
        sp, direction, curl = c["steps"][0]
        if sp == 7 and not c.get("asked7"):
            c["asked7"] = c["await7"] = True
            self.buttons["compare"].label.set_text("Continue: speed 7")
            self._set_enabled(False)
            self.say("speed 7 next, watch the finger: click 'Continue: speed 7'")
            return
        c["steps"].pop(0)
        fingers = c["fingers"]
        self.pose_name = f"{', '.join(fingers)} {direction} (comparison)"
        group = record_group_move(self.hand, self.mover, fingers, curl, sp, clock=self.clock)
        tgt = curl_to_angles(curl)
        for finger, samples in group.items():
            for t, a1, a2 in samples:
                self.w_cmp.writerow([sp, self.compare_run, direction, f"{t:.2f}", f"{a1:.3f}", f"{a2:.3f}",
                                     tgt[0], tgt[1], finger])
            self.compare_data[(sp, direction, finger)] = samples
        self.f_cmp.flush()
        self._redraw_compare()
        self.fig.canvas.draw_idle()

    def _redraw_compare(self):
        for c, direction in zip(self.cax, ("close", "open")):
            for ln in list(c.lines):
                ln.remove()
            tgt = curl_to_angles(1.0 if direction == "close" else 0.0)[0]
            c.axhline(tgt, color=INK_2, lw=0.8, ls=(0, (4, 3)), zorder=0)
            t_end = 500
            plotted_speeds, plotted_fingers = set(), set()
            for (sp, move, finger), samples in self.compare_data.items():
                if move != direction or not samples:
                    continue
                c.plot([x[0] for x in samples], [x[1] for x in samples],
                       color=self.speed_colors[sp], ls=FINGER_STYLES[finger], lw=2)
                plotted_speeds.add(sp)
                plotted_fingers.add(finger)
                t_end = max(t_end, samples[-1][0])
            c.set_xlim(0, t_end)
            if c.get_legend():
                c.get_legend().remove()
            if plotted_speeds:
                handles = [Line2D([], [], color=self.speed_colors[sp], label=f"speed {sp}")
                           for sp in self.speeds if sp in plotted_speeds]
                if len(plotted_fingers) > 1:
                    handles.extend(Line2D([], [], color=INK_2, ls=FINGER_STYLES[f], label=f)
                                   for f in FINGERS if f in plotted_fingers)
                c.legend(handles=handles, loc="lower right" if direction == "close" else "upper right",
                         frameon=False, fontsize=8, ncol=2)

    # ------------------------------------------------------------------ timer
    def buf_trim(self, now=None):
        now = self.clock() if now is None else now
        while self.buf and self.buf[0][0] < now - WINDOW_S:
            self.buf.popleft()

    def tick(self):
        if self.stop_requested:
            self.stop_requested = False
            plt.close(self.fig)
            return
        self.mover.update()
        a = self.hand.read_angles()
        now = self.clock()
        self.buf.append((now, a))
        self.buf_trim(now)
        tg = self.hand.targets
        self.w_ticks.writerow([f"{now - self.t0:.4f}", self.pose_name, self.speed, int(bool(self.busy))]
                              + [f"{a[s]:.2f}" if a[s] is not None else "" for s in SERVO_IDS]
                              + [tg[s] if tg[s] is not None else "" for s in SERVO_IDS])
        errs = self.hand.errors(a)
        max_err = max((abs(e) for e in errs.values()), default=0.0)
        if self.busy:
            self._check_done(now, a, errs)
        elif self.compare:
            self._compare_step()
        self._draw_live(now, max_err)

    def _check_done(self, now, a, errs):
        b = self.busy
        if b["ref"] is None or max(abs(a[s] - b["ref"][s]) for s in SERVO_IDS
                                   if a[s] is not None and b["ref"][s] is not None) > STILL_DEG:
            b["ref"], b["last_move"] = a, now
        worst = max(errs.items(), key=lambda kv: abs(kv[1]), default=(None, 0.0))
        within = not self.mover.busy and abs(worst[1]) <= TOL
        still = not self.mover.busy and now - b["last_move"] >= STILL_S and now - b["t"] > 0.2
        timeout = now - b["t"] > CMD_TIMEOUT_S
        if not (within or still or timeout):
            return
        # keep reading a moment after entering the 5-deg band so the error is the settled one
        if within and not still and not timeout:
            b.setdefault("t_within", now)
            if now - b["t_within"] < STILL_S:
                return
        how = "within 5°" if within else ("stopped moving" if still else "timeout")
        t_reach = (b.get("t_within", now) - b["t"]) * 1000
        draws = [t for t in self.draw_times if t >= b["t"]]
        ups = (len(draws) - 1) / (draws[-1] - draws[0]) if len(draws) > 2 and draws[-1] > draws[0] else 0.0
        self.w_cmd.writerow([f"{b['t'] - self.t0:.3f}", b["label"], b["speed"], f"{t_reach:.0f}", how,
                             f"{abs(worst[1]):.2f}", worst[0], f"{ups:.1f}"])
        self.cmd_rows.append({"label": b["label"], "speed": b["speed"], "ms": t_reach, "how": how,
                              "err": abs(worst[1]), "servo": worst[0], "ups": ups})
        if b["label"] in NEW_POSES and b["speed"] <= SAFE_SPEED and within:
            self.half_ok = True
        self.busy = None
        if not self.compare:
            self._set_enabled(True)
        self.say(f"{b['label']} at speed {b['speed']}: {how} after {t_reach:.0f} ms, max error "
                 f"{abs(worst[1]):.1f}° (servo {worst[0]}), {ups:.0f} updates/s")

    def _on_draw(self, _event):
        self.bg = self.fig.canvas.copy_from_bbox(self.ax.bbox) if self.fig.canvas.supports_blit else None
        self._draw_artists()

    def _draw_artists(self):
        for art in (self.t1, self.t2, self.l1, self.l2, self.info):
            self.ax.draw_artist(art)

    def _draw_live(self, now, max_err):
        id1, id2 = FINGERS[self.finger]
        ts = [t - now for t, _ in self.buf]
        self.l1.set_data(ts, [x[id1] if x[id1] is not None else float("nan") for _, x in self.buf])
        self.l2.set_data(ts, [x[id2] if x[id2] is not None else float("nan") for _, x in self.buf])
        tg = self.hand.targets
        self.t1.set_ydata([tg[id1]] * 2 if tg[id1] is not None else [float("nan")] * 2)
        self.t2.set_ydata([tg[id2]] * 2 if tg[id2] is not None else [float("nan")] * 2)
        self.draw_times.append(now)
        while self.draw_times and self.draw_times[0] < now - 10:
            self.draw_times.popleft()
        recent = [t for t in self.draw_times if t >= now - 1.0]
        state = "moving" if (self.busy or self.compare) else "ready"
        self.info.set_text(f"pose: {self.pose_name}   ·   speed {self.speed}   ·   max read-back error "
                           f"{max_err:.1f}°   ·   {len(recent)} updates/s   ·   {state}")
        canvas = self.fig.canvas
        if self.bg is not None:
            canvas.restore_region(self.bg)
            self._draw_artists()
            canvas.blit(self.ax.bbox)
        else:
            canvas.draw_idle()

    def _on_key(self, event):
        if event.key in ("q", "escape"):
            plt.close(self.fig)

    def _on_close(self):
        try:
            self.timer.stop()
        except Exception:
            pass
        self.closed = True

    def summary(self):
        if not self.cmd_rows:
            return "no commands"
        lines = ["\ncommands (time to within 5°, settled max read-back error, live-plot updates/s):"]
        for r in self.cmd_rows:
            lines.append(f"  {r['label']:<28} speed {r['speed']}  {r['how']:<14} {r['ms']:6.0f} ms  "
                         f"max err {r['err']:4.1f}° (servo {r['servo']})  {r['ups']:5.1f} updates/s")
        errs = [r["err"] for r in self.cmd_rows]
        ups = [r["ups"] for r in self.cmd_rows if r["ups"] > 0]
        lines.append(f"worst error {max(errs):.1f}° · updates/s while moving: min {min(ups):.0f}, "
                     f"mean {statistics.mean(ups):.0f}" if ups else f"worst error {max(errs):.1f}°")
        return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="no hand: MovingFakeController")
    ap.add_argument("--headless", action="store_true", help="Agg backend, no window (tests)")
    ap.add_argument("--port")
    args = ap.parse_args()
    os.makedirs(LOG_DIR, exist_ok=True)
    base = os.path.join(LOG_DIR, f"control_ui_{'dry_' if args.dry_run else ''}{time.strftime('%Y%m%d_%H%M%S')}")
    if args.dry_run:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
        from test_clamp import MovingFakeController
        start = {s: (-35.0 if s % 2 else 35.0) for s in SERVO_IDS}
        hand = HandDriver(controller=MovingFakeController(start), input_fn=lambda m: "")
    else:
        hand = HandDriver(port=args.port)
    print(f"port {hand.port}, log {base}.csv")
    with hand:
        hand.open_hand(SAFE_SPEED)                  # first move: the driver asks for Enter here
        hand.wait_settled(tol=TOL, timeout=4.0)
        mover = PoseMover(hand)
        mover.curls.update(POSE_CURLS["open"])
        ui = ControlUI(hand, mover, base)
        # Ctrl+C / SIGTERM: close the window from the timer, then the 'with' runs safe_stop
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: setattr(ui, "stop_requested", True))
        ui.timer.start()
        print("window open: q / Esc / close the window / Ctrl+C = safe stop")
        plt.show()
        ui.close_logs()
        print(ui.summary())
        print(f"logs: {base}.csv (+ _commands.csv, _compare.csv)")
    print("torque after stop: " + " ".join(str(_torque(hand, s)) for s in SERVO_IDS) + "   (0 = off)")


def _torque(hand, sid):
    try:
        v = hand.c.read_torque_enable(sid)
        return int(v[0] if isinstance(v, (list, tuple)) else v)
    except Exception:
        return None


if __name__ == "__main__":
    main()
