"""RPS checkpoints 1 + 2 hardware test: the hand MOVES.

Run (from the project folder):
  # checkpoint 1 (speed 3)
  hand_mimic/run.sh hand_mimic/tools/test_rps_poses.py                  # 3 poses, 6 transitions, by eye
  hand_mimic/run.sh hand_mimic/tools/test_rps_poses.py --ctrlc          # Ctrl+C during a pose change
  # checkpoint 2
  hand_mimic/run.sh hand_mimic/tools/test_rps_poses.py --timing --speed 7       # 6 transitions x 3 trials, timed
  hand_mimic/run.sh hand_mimic/tools/test_rps_poses.py --stress 50 --speed 7    # 50 fast changes in a row
  hand_mimic/run.sh hand_mimic/tools/test_rps_poses.py --pump                   # countdown pump, amplitudes 0.2/0.3/0.4
  hand_mimic/run.sh hand_mimic/tools/test_rps_poses.py --ctrlc --speed 7        # safe stop after speed-7 moves
  # any mode: --fake = no hardware (fake servos that move instantly, no questions)

The first move of every run goes to PAPER at speed 3 (the driver prints the 8 angles and waits for
Enter); all timing starts after that, so the Enter wait is never inside a measurement.

Timed moves (--timing, --stress) read all 8 servos in a tight loop (no sleep, ~4 ms per sweep):
  t_start = first sweep where any servo moved > 2 deg from where it was
  t_reach = first sweep where every servo is within 5 deg of its target
Servo temperature (read only) is printed at the start and end of every mode.
After safe stop the hand must open at speed 3 even if the last move was at speed 7: the script
ends --timing / --stress with a speed-7 move to ROCK, so the safe-stop open time can be compared
with rock -> paper at speed 3 (0.76 s in checkpoint 1).
Trajectories and results go to hand_mimic/logs/test_rps_poses_<mode>_<time>.csv.
"""
import argparse
import csv
import itertools
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from hand_config import FINGERS, OPEN, SAFE_SPEED, SERVO_IDS  # noqa: E402
from hand_driver import HandDriver, curl_to_angles  # noqa: E402
from rps_poses import LATE_FINGERS, POSES, PUMP_AMPLITUDE, STAGGER_S, PoseMover, pump_curls  # noqa: E402

TOL = 5.0
MOVED_DEG = 2.0
SEQUENCE = ["paper", "rock", "scissors", "paper", "scissors", "rock", "paper"]
TRANSITIONS = [("rock", "paper"), ("rock", "scissors"), ("paper", "rock"),
               ("paper", "scissors"), ("scissors", "rock"), ("scissors", "paper")]
LOG_DIR = os.path.join(os.path.dirname(__file__), "..", "logs")
THETA1_IDS = [ids[0] for ids in FINGERS.values()]   # 1, 3, 5, 7
MOVER = None   # PoseMover, set in main(); every move in this script goes through it


def settle(hand, **kw):
    """Send staggered fingers that are still waiting, then wait for the servos to settle."""
    while MOVER.busy:
        MOVER.update()
        time.sleep(0.002)
    return hand.wait_settled(**kw)


def fmt(v):
    return f"{v:6.1f}" if v is not None else "     -"


def ms(v):
    return f"{v * 1000:6.0f}" if v is not None else "     -"


def mean_sd(vals):
    vals = [v for v in vals if v is not None]
    if not vals:
        return "-"
    sd = statistics.stdev(vals) if len(vals) > 1 else 0.0
    return f"{statistics.mean(vals) * 1000:.0f} ± {sd * 1000:.0f} ms"


def temperatures(hand):
    out = {}
    for s in SERVO_IDS:
        try:
            v = hand.c.read_present_temperature(s)
            out[s] = float(v[0] if isinstance(v, (list, tuple)) else v)
        except Exception:
            out[s] = None
    return out


def print_temps(hand, label):
    t = temperatures(hand)
    vals = [v for v in t.values() if v is not None]
    print(f"temperature {label}: " + " ".join(fmt(t[s]) for s in SERVO_IDS)
          + (f"   (max {max(vals):.0f})" if vals else "   (not readable)"))
    return t


def ask_by_eye(ask, items):
    """Ask every by-eye item of the test list; returns {item: answer} ('' = fine)."""
    out = {}
    print()
    for it in items:
        out[it] = ask(f"   {it}? Enter = no / fine, or describe it: ").strip()
    return out


def first_move(hand):
    """Untimed first move (driver asks for Enter), then rest."""
    MOVER.show("paper", SAFE_SPEED)
    settle(hand, tol=TOL, timeout=4.0)
    time.sleep(0.3)


SETTLE_READ_S = 0.3   # keep reading this long after "reached": settled angles, not the 5-deg crossing


def timed_move(hand, pose, speed, timeout=3.0):
    """Command pose at speed; tight-poll until every servo is within TOL, then keep reading
    SETTLE_READ_S more. Returns dict(t_send, t_start, t_reach, t_late, max_err, settled, traj)
    with times in s after the command. max_err and settled are from the LAST reading (settled),
    not from the moment of reaching the 5-deg band (which is ~5 deg off by construction)."""
    before = hand.read_angles()
    t0 = time.perf_counter()
    MOVER.show(pose, speed)
    t_send = time.perf_counter() - t0
    traj, t_start, t_reach, t_late = [], None, None, None
    while True:
        if MOVER.update():
            t_late = time.perf_counter() - t0
        a = hand.read_angles()
        t = time.perf_counter() - t0
        traj.append((t, a))
        if t_start is None and max((abs(a[s] - before[s]) for s in SERVO_IDS
                                    if a[s] is not None and before[s] is not None), default=0) > MOVED_DEG:
            t_start = t
        errs = hand.errors(a)
        if t_reach is None and errs and not MOVER.busy and max(abs(e) for e in errs.values()) <= TOL:
            t_reach = t
        if t_reach is not None and t - t_reach >= SETTLE_READ_S:
            break
        if t_reach is None and t > timeout:
            break
    errs = hand.errors(traj[-1][1])
    return {"t_send": t_send, "t_start": t_start, "t_reach": t_reach, "t_late": t_late,
            "max_err": max(abs(e) for e in errs.values()), "settled": traj[-1][1], "traj": traj}


def write_traj(writer, mode, label, trial, speed, traj):
    for t, a in traj:
        writer.writerow([mode, label, trial, speed, f"{t * 1000:.1f}"] + [a[s] for s in SERVO_IDS])


# ---------------------------------------------------------------- checkpoint 1 (unchanged)
def run_pose(hand, prev, pose, speed, writer, results, ask):
    t0 = time.perf_counter()
    MOVER.show(pose, speed)
    t_cmd = (time.perf_counter() - t0) * 1000
    _, dt, why = settle(hand, tol=TOL, timeout=4.0)
    time.sleep(0.3)
    angles = hand.read_angles()
    errs = hand.errors(angles)
    max_err = max(abs(e) for e in errs.values())
    per_finger = {f: max(abs(errs[s]) for s in ids if s in errs) for f, ids in FINGERS.items()}
    name = f"{prev or 'start'} -> {pose}"
    print(f"\n== {name}   settled in {dt:.2f} s ({why}), write {t_cmd:.1f} ms"
)
    print("   id " + " ".join(f"{s:>6}" for s in SERVO_IDS))
    print("target " + " ".join(fmt(hand.targets[s]) for s in SERVO_IDS))
    print("  read " + " ".join(fmt(angles[s]) for s in SERVO_IDS))
    print("   err " + " ".join(fmt(errs.get(s)) for s in SERVO_IDS))
    print("   max |err| per finger: " + ", ".join(f"{f} {v:.1f}" for f, v in per_finger.items())
          + f"   -> {'PASS' if max_err <= TOL else 'FAIL'}")
    note = ask(f"   Look at the hand ({pose.upper()}). Enter = looks right, or type what is wrong: ").strip()
    ok = max_err <= TOL and note == ""
    results.append((name, max_err, per_finger, dt, why, note, ok))
    for s in SERVO_IDS:
        writer.writerow(["sequence", name, pose, speed, "", s, hand.targets[s], angles[s], errs.get(s),
                         f"{dt:.3f}", why, note])


def sequence(hand, writer, ask, speed):
    results = []
    prev = None
    for pose in SEQUENCE:
        run_pose(hand, prev, pose, speed if prev else SAFE_SPEED, writer, results, ask)
        prev = pose
    print(f"\n================ SUMMARY (speed {speed}) ================")
    print(f"{'transition':<22} {'max|err|':>8} {'thumb':>6} {'ring':>6} {'settle s':>8}  result")
    for name, me, pf, dt, why, note, ok in results:
        print(f"{name:<22} {me:8.1f} {pf['thumb']:6.1f} {pf['ring']:6.1f} {dt:8.2f}  "
              f"{'PASS' if ok else 'FAIL'} ({why}){'  note: ' + note if note else ''}")
    worst = max(r[1] for r in results)
    print(f"\nmax read-back error over all poses: {worst:.1f} deg (limit {TOL})")
    blocked = [r[0] for r in results if r[4] == "stopped moving" and r[1] > TOL]
    print("blocked finger (stopped moving outside tolerance): " + (", ".join(blocked) if blocked else "none"))
    eye = ask_by_eye(ask, ["Any servo buzzing", "Any servo warm to the touch"])
    notes = [f"{r[0]}: {r[5]}" for r in results if r[5]] + [f"{k}: {v}" for k, v in eye.items() if v]
    print("your notes: " + ("; ".join(notes) if notes else "none"))
    print("RESULT:", "OK" if all(r[6] for r in results) and not any(eye.values()) else "FAIL")


# ---------------------------------------------------------------- checkpoint 2
def config_name():
    ls = "same speed" if MOVER.late_speed is None else f"speed {MOVER.late_speed}"
    return f"stagger {MOVER.stagger * 1000:.0f} ms, {'+'.join(MOVER.late)} at {ls}"


def timing(hand, writer, ask, speed, trials, ask_each=False, only=None, staggers=(0.0,),
           late_speeds=(None,)):
    for st, ls in itertools.product(staggers, late_speeds):
        MOVER.stagger, MOVER.late_speed = st, ls
        print(f"\n######## {config_name()} (thumb first) ########")
        _timing(hand, writer, ask, speed, trials, ask_each, only)


def _timing(hand, writer, ask, speed, trials, ask_each=False, only=None):
    """Each of the 6 transitions `trials` times at `speed`. ask_each: ask about a collision
    after every move. only: list of (from, to) to test instead of all 6."""
    transitions = only or TRANSITIONS
    res = {tr: [] for tr in transitions}
    seen = []
    for trial in range(1, trials + 1):
        for a, b in transitions:
            MOVER.show(a, speed)                       # set up the start pose (not measured)
            settle(hand, tol=TOL, timeout=3.0)
            time.sleep(0.4)
            r = timed_move(hand, b, speed)
            res[(a, b)].append(r)
            write_traj(writer, f"timing {config_name()}", f"{a}->{b}", trial, speed, r["traj"])
            print(f"trial {trial}  {a:>8} -> {b:<8}  start {ms(r['t_start'])} ms  reached {ms(r['t_reach'])} ms"
                  f"  settled max|err| {r['max_err']:4.1f}"
                  + (f"  index sent {ms(r['t_late'])} ms" if r["t_late"] is not None else "")
                  + f"  settled thumb {fmt(r['settled'][7])}/{fmt(r['settled'][8])}"
                    f" index {fmt(r['settled'][1])}/{fmt(r['settled'][2])}"
                  + ("" if r["t_reach"] is not None else "  NOT REACHED (blocked?)"))
            if ask_each:
                note = ask(f"      {a} -> {b}: collision, or looks odd? Enter = clean, or describe: ").strip()
                seen.append((trial, a, b, note))
                print(f"      {config_name()}: {'NOTE: ' + note if note else 'clean'}")
                writer.writerow(["note", f"{a}->{b}", trial, speed, "", note])
            time.sleep(0.3)
    timed_move(hand, "rock", speed)                    # end with a fast move to rock (safe-stop check)
    print(f"\n================ TIMING SUMMARY (speed {speed}, {config_name()}, "
          f"{trials} trials, mean ± SD) ================")
    print(f"{'transition':<22} {'command -> moving':>18} {'command -> within 5 deg':>24}")
    for (a, b), rs in res.items():
        print(f"{a + ' -> ' + b:<22} {mean_sd([r['t_start'] for r in rs]):>18} "
              f"{mean_sd([r['t_reach'] for r in rs]):>24}")
    all_r = [r for rs in res.values() for r in rs]
    reached = [r["t_reach"] for r in all_r if r["t_reach"] is not None]
    if reached:
        print(f"slowest single move: {max(reached) * 1000:.0f} ms;  not reached: "
              f"{sum(r['t_reach'] is None for r in all_r)} / {len(all_r)}")
    sweep = [(r["traj"][-1][0] / len(r["traj"])) for r in all_r if r["traj"]]
    print(f"time resolution (one 8-servo read sweep): {statistics.mean(sweep) * 1000:.1f} ms")
    if ask_each:
        hits = [x for x in seen if x[3]]
        print(f"\ncollisions reported: {len(hits)} / {len(seen)} moves")
        for trial, a, b, note in hits:
            print(f"   trial {trial} {a} -> {b}: {note}")
    ask_by_eye(ask, ["Any buzzing", "Any finger collision (thumb hitting ring/index)"])


def stress(hand, writer, ask, speed, n):
    rnd = random.Random()
    cur, times, fails = "paper", [], 0
    MOVER.show("rock", SAFE_SPEED)
    settle(hand, tol=TOL, timeout=4.0)
    cur = "rock"
    t_all = time.perf_counter()
    for i in range(1, n + 1):
        nxt = rnd.choice([p for p in POSES if p != cur])
        r = timed_move(hand, nxt, speed)
        write_traj(writer, "stress", f"{cur}->{nxt}", i, speed, r["traj"])
        times.append(r["t_reach"])
        fails += r["t_reach"] is None
        print(f"{i:3d} {cur:>8} -> {nxt:<8} reached {ms(r['t_reach'])} ms  settled max|err| {r['max_err']:4.1f}")
        cur = nxt
    if cur != "rock":
        timed_move(hand, "rock", speed)               # end with a fast move to rock (safe-stop check)
    dur = time.perf_counter() - t_all
    ok = [t for t in times if t is not None]
    print(f"\n{n} changes at speed {speed} in {dur:.1f} s; reached {len(ok)} / {n}; "
          f"time to reach {mean_sd(ok)}, max {max(ok) * 1000:.0f} ms" if ok else "none reached")
    ask_by_eye(ask, ["Any buzzing", "Any servo warm to the touch", "Any finger collision"])


def pump_test(hand, writer, ask, amplitudes, speeds, beat, down):
    """3 pumps at `beat` s per beat; on each beat loosen the fist (pump) and after `down` s
    close it again. At SHOOT (3 beats) the hand must be back in full rock."""
    MOVER.show("rock", SAFE_SPEED)
    settle(hand, tol=TOL, timeout=4.0)
    rows = []
    for amp, spd in itertools.product(amplitudes, speeds):
        MOVER.show("rock", SAFE_SPEED)
        settle(hand, tol=TOL, timeout=3.0)
        print(f"\n--- pump amplitude {amp} (curl 1.0 -> {1 - amp:.2f}, "
              f"commanded dip {125 * amp:.0f} deg), speed {spd}. Watch the hand ...")
        time.sleep(1.5)
        target_dip = 90.0 - curl_to_angles(pump_curls(amp)["index"])[0]
        events = [(k * beat, "pump", k) for k in range(3)] + [(k * beat + down, "rock", k) for k in range(3)]
        events.sort()
        traj, ei = [], 0
        t0 = time.perf_counter()
        shoot = 3 * beat
        while True:
            t = time.perf_counter() - t0
            while ei < len(events) and t >= events[ei][0]:
                _, kind, _ = events[ei]
                MOVER.pump(amp, spd) if kind == "pump" else MOVER.show("rock", spd)
                ei += 1
            MOVER.update()
            a = hand.read_angles()
            traj.append((time.perf_counter() - t0, a))
            if t > shoot + 0.3:
                break
        write_traj(writer, "pump", f"amp{amp}", 0, spd, traj)
        # visible dip per pump: mean theta1 over the 4 fingers, lowest point in each beat
        dips = []
        for k in range(3):
            seg = [a for t, a in traj if k * beat <= t < (k + 1) * beat]
            th1 = [statistics.mean(a[s] for s in THETA1_IDS if a[s] is not None) for a in seg]
            dips.append(90.0 - min(th1) if th1 else None)
        at_shoot = min(traj, key=lambda x: abs(x[0] - shoot))[1]
        err_shoot = max(abs(at_shoot[s] - hand.targets[s]) for s in SERVO_IDS if at_shoot[s] is not None)
        back = next((t for t, a in traj if t > 2 * beat + down
                     and max(abs(a[s] - hand.targets[s]) for s in SERVO_IDS if a[s] is not None) <= TOL), None)
        print(f"   reached dip per pump: " + ", ".join(f"{d:.0f}" for d in dips if d is not None)
              + f" deg (commanded {target_dip:.0f});  max |err| vs rock at SHOOT {err_shoot:.1f} deg;"
              f"  back in rock {ms(back - shoot) if back is not None else '  never'} ms vs SHOOT")
        vis = ask("   Clearly visible as 3 squeezes? Enter = yes, or describe: ").strip()
        rows.append((amp, spd, dips, err_shoot, back, vis))
    print(f"\n================ PUMP SUMMARY (beat {beat} s, down {down} s) ================")
    print(f"{'amp':>4} {'speed':>5} {'dip deg (3 pumps)':>20} {'err@SHOOT':>9} {'rock vs SHOOT':>14}  visible")
    for amp, spd, dips, es, back, vis in rows:
        d = "/".join(f"{x:.0f}" for x in dips if x is not None)
        print(f"{amp:4.2f} {spd:5} {d:>20} {es:9.1f} {ms(back - 3 * beat) if back else ' never':>11} ms  "
              f"{'yes' if not vis else vis}")
    ask_by_eye(ask, ["Any buzzing"])


def ctrlc_test(hand, writer, speed):
    print(f"\n>>> Changing poses at speed {speed} (rock / scissors / paper, ~0.6 s each). "
          "PRESS Ctrl+C NOW, while the fingers are moving. <<<")
    time.sleep(1.0)
    t0 = time.perf_counter()
    last, pose = None, None
    try:
        while time.perf_counter() - t0 < 15:
            for pose in ("rock", "scissors", "paper"):
                MOVER.show(pose, speed)
                t_pose = time.perf_counter()
                while time.perf_counter() - t_pose < 0.6:
                    MOVER.update()
                    last = hand.read_angles()
                    writer.writerow(["ctrlc", pose, pose, speed, f"{(time.perf_counter() - t0) * 1000:.1f}"]
                                    + [last[s] for s in SERVO_IDS])
                    time.sleep(0.02)
        print("No Ctrl+C within 15 s; opening normally.")
    except KeyboardInterrupt:
        print(f"\nCtrl+C at {time.perf_counter() - t0:.2f} s, while moving to {pose.upper()} at speed {speed}. "
              "Angles then:")
        print("   id " + " ".join(f"{s:>6}" for s in SERVO_IDS))
        print("  read " + " ".join(fmt(last[s]) if last else "     -" for s in SERVO_IDS))
        raise  # HandDriver.__exit__ runs safe_stop (open at speed 3, torque off)


def main():
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--ctrlc", action="store_true", help="Ctrl+C safe-stop test during pose changes")
    mode.add_argument("--timing", action="store_true", help="6 transitions x --trials, timed")
    mode.add_argument("--stress", type=int, metavar="N", help="N fast pose changes in a row")
    mode.add_argument("--pump", action="store_true", help="countdown pump test")
    ap.add_argument("--speed", type=int, choices=range(1, 8), default=SAFE_SPEED,
                    help="speed of the tested moves (setup and first move always 3)")
    ap.add_argument("--trials", type=int, default=3)
    ap.add_argument("--stagger", type=float, nargs="+", default=[STAGGER_S],
                    help="s the index waits when it and the thumb both close (--timing: list = sweep)")
    ap.add_argument("--late", nargs="+", default=list(LATE_FINGERS), choices=["index", "middle", "ring"],
                    help="fingers that wait / move slower when thumb and index both close")
    ap.add_argument("--late-speed", type=int, nargs="+", default=None,
                    help="speed of the --late fingers in that move (thumb keeps --speed); list = sweep")
    ap.add_argument("--ask-each", action="store_true", help="--timing: ask about a collision after every move")
    ap.add_argument("--only", nargs="+", metavar="FROM-TO",
                    help="--timing: only these transitions, e.g. paper-rock rock-paper")
    ap.add_argument("--amplitude", type=float, nargs="+", default=[PUMP_AMPLITUDE])
    ap.add_argument("--pump-speed", type=int, nargs="+", default=[SAFE_SPEED])
    ap.add_argument("--beat", type=float, default=0.5)
    ap.add_argument("--down", type=float, default=None, help="s from loosening to closing (default beat/2)")
    ap.add_argument("--fake", action="store_true", help="no hardware: fake servos, no questions")
    ap.add_argument("--port")
    args = ap.parse_args()
    for s in args.pump_speed:
        if not 1 <= s <= 7:
            ap.error("--pump-speed must be 1..7")

    name = ("ctrlc" if args.ctrlc else "timing" if args.timing else "stress" if args.stress
            else "pump" if args.pump else "")
    tag = ("fake_" if args.fake else "") + (name + "_" if name else "")
    os.makedirs(LOG_DIR, exist_ok=True)
    path = os.path.abspath(os.path.join(LOG_DIR, f"test_rps_poses_{tag}{time.strftime('%Y%m%d_%H%M%S')}.csv"))
    if args.fake:
        from test_clamp import FakeController
        hand = HandDriver(controller=FakeController(), input_fn=lambda m: "")
        ask = lambda m: ""  # noqa: E731
    else:
        hand = HandDriver(port=args.port)
        ask = input
    print(f"port {hand.port}, mode {name or 'sequence'}, speed {args.speed}, log {path}")
    print("poses (curl): " + "; ".join(f"{p} {c}" for p, c in POSES.items()))
    with open(path, "w", newline="") as fcsv:
        w = csv.writer(fcsv)
        w.writerow(["mode", "label", "trial", "speed", "t_ms"] + [f"servo{s}" for s in SERVO_IDS])
        global MOVER
        MOVER = PoseMover(hand, args.stagger[0], late=args.late,
                          late_speed=args.late_speed[0] if args.late_speed else None)
        print(f"when thumb and index both close: thumb first; {'+'.join(args.late)} "
              f"{', '.join(f'{x * 1000:.0f}' for x in args.stagger)} ms later"
              + (f", at speed {'/'.join(map(str, args.late_speed))}" if args.late_speed else ""))
        with hand:
            first_move(hand)
            print_temps(hand, "start")
            if args.ctrlc:
                ctrlc_test(hand, w, args.speed)
            elif args.timing:
                only = [tuple(x.split("-")) for x in args.only] if args.only else None
                if only and any(len(t) != 2 or t[0] not in POSES or t[1] not in POSES for t in only):
                    raise SystemExit("--only: use FROM-TO with rock/paper/scissors, e.g. paper-rock")
                timing(hand, w, ask, args.speed, args.trials, args.ask_each, only, args.stagger,
                       args.late_speed or [None])
            elif args.stress:
                stress(hand, w, ask, args.speed, args.stress)
            elif args.pump:
                pump_test(hand, w, ask, args.amplitude, args.pump_speed, args.beat,
                          args.down if args.down is not None else args.beat / 2)
            else:
                sequence(hand, w, ask, args.speed)
            print_temps(hand, "end  ")
            if args.timing or args.stress:
                print("last move was at speed", args.speed, "to ROCK; safe stop now opens at speed 3 "
                      "(compare its time with rock -> paper at speed 3 = 0.76 s in checkpoint 1)")

    # after safe_stop: confirm the hand is open and torque is really off
    angles = hand.read_angles()
    torque = []
    for s in SERVO_IDS:
        try:
            v = hand.c.read_torque_enable(s)
            torque.append(int(v[0] if isinstance(v, (list, tuple)) else v))
        except Exception:
            torque.append(None)
    print("\nafter safe stop:")
    print("  read " + " ".join(fmt(angles[s]) for s in SERVO_IDS))
    print("torque " + " ".join(f"{t!s:>6}" for t in torque) + "   (0 = off)")
    open_err = max(abs(angles[s] - (OPEN[0] if s % 2 else OPEN[1])) for s in SERVO_IDS
                   if angles[s] is not None)
    print(f"max distance from open pose: {open_err:.1f} deg")


if __name__ == "__main__":
    main()
