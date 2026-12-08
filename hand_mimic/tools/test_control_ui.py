"""U1 headless test of control_ui.py. NO HARDWARE: Agg backend + MovingFakeController (real clock).

Run:  hand_mimic/run.sh hand_mimic/tools/test_control_ui.py
Clicks every button / radio through its real matplotlib callback, runs the timer by hand.
Exit code 0 = all tests pass. Takes ~25 s (the fake servos move at a realistic pace).
"""
import os
import sys
import time

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import control_ui as cu  # noqa: E402
from hand_config import FINGERS, SERVO_IDS  # noqa: E402
from hand_driver import HandDriver  # noqa: E402
from rps_poses import PoseMover  # noqa: E402
from test_clamp import MovingFakeController  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append(bool(cond))
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")


def click(ui, key):
    ui.buttons[key]._observers.process("clicked", None)


def run_idle(ui, timeout=10.0):
    t0 = time.perf_counter()
    while (ui.busy or (ui.compare and not ui.compare.get("await7"))) and time.perf_counter() - t0 < timeout:
        ui.tick()
        time.sleep(0.005)
    for _ in range(3):
        ui.tick()


def main():
    start = {s: (-35.0 if s % 2 else 35.0) for s in SERVO_IDS}
    fc = MovingFakeController(start)          # real clock, 0.5 ms per read
    hand = HandDriver(controller=fc, input_fn=lambda m: "", print_fn=lambda *a: None)
    base = os.path.join(cu.LOG_DIR, f"control_ui_test_{time.strftime('%Y%m%d_%H%M%S')}")
    with hand:
        hand.open_hand(3)
        hand.wait_settled()
        mover = PoseMover(hand)
        mover.curls.update(cu.POSE_CURLS["open"])
        ui = cu.ControlUI(hand, mover, base, print_fn=lambda *a: None)
        ui.fig.canvas.draw()
        check("blitting available (Agg)", ui.bg is not None)

        # 1. every pose button, at speed 3
        for name, curls in cu.POSE_CURLS.items():
            click(ui, f"pose:{name}")
            run_idle(ui)
            r = ui.cmd_rows[-1]
            exp = {sid: a for f, c in curls.items() for sid, a in zip(FINGERS[f], cu.curl_to_angles(c))}
            ok_t = all(abs(hand.targets[s] - exp[s]) < 1e-6 for s in exp)
            check(f"pose '{name}' reached", r["label"] == name and r["err"] <= cu.TOL and ok_t,
                  f"({r['how']}, {r['ms']:.0f} ms, max err {r['err']:.1f}°)")

        # 2. 'half' (new pose) refused above speed 3 until reached once at speed 3
        ui2 = cu.ControlUI(hand, mover, base + "_b", print_fn=lambda *a: None)
        ui2.radio_speed.set_active(cu.SPEEDS.index(5))
        check("speed radio sets speed 5", ui2.speed == 5)
        n = len(ui2.cmd_rows)
        click(ui2, "pose:half")
        check("half at speed 5 refused before a speed-3 run", ui2.busy is None and len(ui2.cmd_rows) == n,
              f"(message: {ui2.msg.get_text()[:45]}...)")
        ui2.radio_speed.set_active(cu.SPEEDS.index(3))
        click(ui2, "pose:paper")
        run_idle(ui2)
        click(ui2, "pose:half")
        run_idle(ui2)
        ui2.radio_speed.set_active(cu.SPEEDS.index(5))
        click(ui2, "pose:paper")
        run_idle(ui2)
        click(ui2, "pose:half")
        run_idle(ui2)
        check("half at speed 5 allowed after the speed-3 run", ui2.cmd_rows[-1]["label"] == "half"
              and ui2.cmd_rows[-1]["speed"] == 5)
        ui2.close_logs()
        plt.close(ui2.fig)

        # 3. single fingers: radio + close / open move only that finger
        ui.radio_speed.set_active(cu.SPEEDS.index(7))
        click(ui, "pose:open")
        run_idle(ui)
        for f in FINGERS:
            ui.radio_finger.set_active(list(FINGERS).index(f))
            before = dict(hand.targets)
            click(ui, "finger:close")
            busy_seen = ui.busy is not None
            grey = ui.buttons["pose:rock"].color == cu.OFF      # read now, before the move ends
            # while busy, another click does nothing
            n = len(ui.cmd_rows)
            click(ui, "pose:rock")
            ignored = ui.busy is not None and ui.busy["label"] == f"{f} close"
            run_idle(ui)
            changed = [s for s in SERVO_IDS if hand.targets[s] != before[s]]
            r = ui.cmd_rows[-1]
            check(f"{f} close at speed 7: only servos {FINGERS[f]} commanded, reached",
                  ui.finger == f and changed == list(FINGERS[f]) and r["err"] <= cu.TOL and len(ui.cmd_rows) == n + 1,
                  f"(changed {changed}, {r['ms']:.0f} ms, err {r['err']:.1f}°)")
            check(f"{f}: buttons disabled while moving, click ignored", busy_seen and ignored and grey)
            click(ui, "finger:open")
            run_idle(ui)
        check("buttons enabled again when idle", ui.buttons["pose:rock"].color == cu.BTN)

        # 4. rock <-> paper <-> scissors at speed 7 goes through PoseMover (stagger on paper -> rock)
        for p in ("paper", "rock", "scissors", "paper", "scissors", "rock", "paper"):
            click(ui, f"pose:{p}")
            stag = mover.busy
            run_idle(ui)
            if p == "rock" and ui.cmd_rows[-2]["label"] == "paper":
                check("paper -> rock at speed 7 staggered by PoseMover", stag)
        check("rock/paper/scissors at speed 7 all reached",
              all(r["err"] <= cu.TOL for r in ui.cmd_rows[-7:]), f"(max err {max(r['err'] for r in ui.cmd_rows[-7:]):.1f}°)")

        # 5. speed comparison: stops before speed 7, continues on click, logs 8 moves
        ui.radio_finger.set_active(list(FINGERS).index("index"))
        click(ui, "compare")
        run_idle(ui, timeout=30)
        check("comparison waits before speed 7", ui.compare is not None and ui.compare["await7"]
              and ui.buttons["compare"].label.get_text() == "Continue: speed 7",
              f"(moves so far {len(ui.compare_data) if ui.compare else '-'})")
        click(ui, "compare")
        run_idle(ui, timeout=30)
        check("comparison done: 4 speeds x 2 directions", ui.compare is None and len(ui.compare_data) == 8)
        ui.f_cmp.flush()
        lines = open(base + "_compare.csv").read().count("\n")
        check("comparison samples logged, ~1 ms apart", 4000 < lines < 12000, f"({lines - 1} rows)")
        check("comparison lines drawn", sum(len(c.lines) for c in ui.cax) >= 8 + 2)

        # 6. Save figure
        path = ui.on_save()
        check("Save figure writes a PNG", os.path.exists(path) and os.path.getsize(path) > 50_000,
              f"({os.path.basename(path)}, {os.path.getsize(path) // 1000} kB)")

        # 7. tick cost (headless Agg: not the real window rate)
        click(ui, "pose:rock")
        t0 = time.perf_counter()
        k = 0
        while ui.busy:
            ui.tick()
            k += 1
        dt = (time.perf_counter() - t0) / max(1, k)
        check("tick (8 fake reads + blit) fast enough for 50 Hz", dt < 0.02, f"({dt * 1000:.1f} ms/tick)")

        # 8. Ctrl+C / close: stop flag closes the window, 'with' runs safe stop
        ui.stop_requested = True
        ui.tick()
        check("stop request closes the window", not plt.fignum_exists(ui.fig.number))
        ui.close_logs()
    check("after close: hand opened and torque off",
          all(v == 0 for v in fc.torque.values())
          and all(abs(hand.targets[s] - (-35 if s % 2 else 35)) < 1e-6 for s in SERVO_IDS))
    os.remove(path)                       # fake screenshot: keep logs/figures/ for real ones
    print(f"\n(fake screenshot {os.path.basename(path)} checked and removed)")
    print(f"{sum(results)}/{len(results)} passed")
    for f in (base, base + "_b"):
        for suf in (".csv", "_commands.csv", "_compare.csv"):
            if os.path.exists(f + suf):
                os.remove(f + suf)
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
