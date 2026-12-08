"""Rock paper scissors against the AmazingHand: webcam -> classifier -> game -> strategy -> robot.

Run (in Terminal, needs camera permission):
  hand_mimic/run.sh hand_mimic/rps_game.py --dry-run                  # fair mode, robot only on screen
  hand_mimic/run.sh hand_mimic/rps_game.py --dry-run --mode rigged
  hand_mimic/run.sh hand_mimic/rps_game.py --mode fair                # LIVE: the hand moves (checkpoint 5)
  hand_mimic/run.sh hand_mimic/rps_game.py --mode rigged              # LIVE (checkpoint 6)

Live: the hand first opens at speed 3 (the driver prints the 8 angles and waits for Enter in the
Terminal), then the camera window opens. Ready / pump / open at speed 3, the throw at speed 7
(--throw-speed). q / Esc / Ctrl+C / any error -> the driver's safe stop (open slowly, torque off).
All 8 servos are read back once per camera frame (logged), so "robot started moving" and "robot
reached its throw pose (all within 5 deg)" have a resolution of one frame (~36 ms).

How to play: show your right hand (palm to the camera). Hold a fist ~1 s (or press Space): the
countdown runs 1 / 2 / 3 / SHOOT! with a tick per beat and a high tone on SHOOT (D1, beat 0.7 s).
Throw on SHOOT. First to 3 wins the match (ties and unclear throws are replayed). After a rock
throw, open your hand once before the next fist hold. No hand for 5 s -> idle.
Keys: q / Esc = quit (any state), Space = start, m = switch fair/rigged (only between rounds).

Modes (D3, D4):
  fair    the robot picks at random at countdown start, BEFORE any throw-window frame exists, and
          shows sha256(choice:nonce)[:8]; after the round it reveals choice + nonce (full hash in the log).
          It shows that sealed choice when MY throw locks (same timing as rigged), so it never
          moves before I have thrown (D3, changed after live run 1). --fair-throw shoot = old
          behaviour: sent at SHOOT - ROBOT_LEAD_S so it lands on SHOOT (I could see it coming).
  rigged  the robot holds rock and answers my locked throw with the winning move.

Logs: hand_mimic/logs/rps_game_<time>_rounds.csv (one row per round) and _frames.csv (every frame:
state, my gesture and curls, wrist position (landmark 0), the robot's commanded pose).
"""
import os

os.environ.setdefault("GLOG_minloglevel", "2")

import argparse  # noqa: E402
import csv  # noqa: E402
import statistics  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rps_sound  # noqa: E402
import rps_ui  # noqa: E402
from rps_logic import (COUNTDOWN, IDLE, MATCH_OVER, READY, THROW_WINDOW,  # noqa: E402
                       FairStrategy, RiggedStrategy, Round, Settings, classify, verify_commit, winner)
from hand_config import FINGERS, SERVO_IDS  # noqa: E402
from hand_driver import clamp_angle, curl_to_angles  # noqa: E402
from rps_poses import POSES, ROBOT_FINGERS, THROW_SPEED, ActionPlayer, LiveHand, PoseMover, VirtualHand  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(HERE, "logs")
# Fair mode: the throw is sent this early so the robot lands on SHOOT. Checkpoint 2, speed 7, out of
# rock: rock->paper 376 +- 2 ms, rock->scissors 367 +- 1 ms (command -> within 5 deg); the larger one.
ROBOT_LEAD_S = 0.376
STRATEGIES = {"fair": FairStrategy, "rigged": RiggedStrategy}
ROUND_COLS = ["n", "mode", "dry_run", "t_countdown", "t_shoot", "t_chosen_ms", "chosen_before_window",
              "commit", "nonce", "verified", "robot_planned", "user", "lock_ms", "robot", "throw_cmd_ms",
              "outcome", "reason", "scored", "score_user", "score_robot", "score_tie",
              "robot_write_ms", "robot_start_ms", "robot_reached_ms"]   # live only, all vs SHOOT
FRAME_COLS = ["t", "state", "mode", "hand", "gesture", "index", "middle", "ring", "thumb",
              "wrist_x", "wrist_y", "robot_pose", "t_read"] + [f"servo{i}" for i in SERVO_IDS]
REACH_TOL = 5.0      # deg, same tolerance as checkpoints 1-2
START_DEG = 2.0      # deg, "started moving" as in checkpoint 2
REACH_WAIT_S = 1.5   # give up waiting for the pose after this (row written with robot_reached_ms empty)


def pose_targets(pose):
    """{servo id: relative angle} the driver sends for a pose (same clamping as the driver)."""
    out = {}
    for f, c in POSES[pose].items():
        t1, t2 = curl_to_angles(c)
        id1, id2 = FINGERS[f]
        out[id1], out[id2] = clamp_angle(t1), clamp_angle(t2)
    return out


class ReachWatch:
    """After a throw command: first read where any servo moved > START_DEG, and first read where all
    8 are within REACH_TOL of the throw pose. Fed with the once-per-frame read-back."""

    def __init__(self, t_write, pose, angles_before):
        self.t_write, self.target, self.before = t_write, pose_targets(pose), angles_before or {}
        self.t_start = self.t_reached = None

    def feed(self, t, angles):
        if self.t_start is None and any(
                angles.get(s) is not None and self.before.get(s) is not None
                and abs(angles[s] - self.before[s]) > START_DEG for s in SERVO_IDS):
            self.t_start = t
        if self.t_reached is None and all(
                angles.get(s) is not None and abs(angles[s] - a) <= REACH_TOL for s, a in self.target.items()):
            self.t_reached = t


def ms_vs(t, ref):
    return "" if t is None or ref is None else f"{(t - ref) * 1000:.0f}"


def round_row(rec, game, dry):
    c = rec.commitment
    s = game.s
    return {
        "n": rec.n, "mode": rec.mode, "dry_run": int(dry),
        "t_countdown": f"{rec.t_countdown:.3f}", "t_shoot": f"{rec.t_shoot:.3f}",
        "t_chosen_ms": ms_vs(rec.t_chosen, rec.t_shoot),
        "chosen_before_window": ("" if rec.t_chosen is None
                                 else int(rec.t_chosen < rec.t_shoot - s.window_before)),
        "commit": c.digest if c else "", "nonce": (c.nonce or "") if c else "",
        "verified": (int(verify_commit(c.digest, c.choice, c.nonce)) if c and c.nonce else ""),
        "robot_planned": rec.robot_planned or "", "user": rec.user or "",
        "lock_ms": ms_vs(rec.t_lock, rec.t_shoot), "robot": rec.robot or "",
        "throw_cmd_ms": ms_vs(rec.t_throw_cmd, rec.t_shoot),
        "outcome": rec.outcome, "reason": rec.reason, "scored": int(rec.scored),
        "score_user": game.score["user"], "score_robot": game.score["robot"], "score_tie": game.score["tie"],
    }


def summary(rows, fps_all, fps_countdown):
    out = []
    for mode in ("fair", "rigged"):
        rs = [r for r in rows if r["mode"] == mode]
        if not rs:
            continue
        sc = [r for r in rs if r["scored"]]
        bad = [r["n"] for r in sc if winner(r["user"], r["robot"]) != r["outcome"]]
        res = {k: sum(r["outcome"] == k for r in sc) for k in ("user", "robot", "tie")}
        out.append(f"{mode}: {len(rs)} rounds, {len(sc)} scored, {len(rs) - len(sc)} again "
                   f"({', '.join(sorted({r['reason'] for r in rs if not r['scored']})) or '-'}); "
                   f"I won {res['user']}, robot won {res['robot']}, tie {res['tie']}; "
                   f"scoring errors (outcome != winner(user, robot)): {len(bad)}{' ' + str(bad) if bad else ''}")
        if mode == "fair":
            v = [r for r in rs if r["commit"]]
            out.append(f"   fair: commitments verified {sum(r['verified'] == 1 for r in v)}/{len(v)}; "
                       f"chosen before the throw window {sum(r['chosen_before_window'] == 1 for r in v)}/{len(v)}")
    live = [r for r in rows if r.get("robot_write_ms") not in ("", None)]
    if live:
        def ms(vals):
            vals = [float(v) for v in vals if v not in ("", None)]
            if not vals:
                return "-"
            sd = statistics.stdev(vals) if len(vals) > 1 else 0.0
            return f"{statistics.mean(vals):.0f} +- {sd:.0f} ms (n={len(vals)})"
        for mode in ("fair", "rigged"):
            rs = [r for r in live if r["mode"] == mode and r["scored"]]
            if not rs:
                continue
            out.append(f"   {mode} robot vs SHOOT: command written {ms(r['robot_write_ms'] for r in rs)}, "
                       f"started moving {ms(r['robot_start_ms'] for r in rs)}, "
                       f"pose reached {ms(r['robot_reached_ms'] for r in rs)}")
            early = [r["n"] for r in rs if r["robot_start_ms"] not in ("", None)
                     and float(r["robot_start_ms"]) < float(r["lock_ms"])]
            moved = sum(r["robot_start_ms"] not in ("", None) for r in rs)
            out.append(f"   {mode}: robot started moving BEFORE my throw locked in {len(early)}/{moved} rounds"
                       f"{' ' + str(early) if early else ''} (rounds where it moved)")
            if mode == "rigged":
                for g in ("rock", "paper", "scissors"):
                    gs = [r for r in rs if r["user"] == g]
                    if gs:
                        out.append(f"      I threw {g:8}: locked {ms(r['lock_ms'] for r in gs)}, "
                                   f"robot reached {ms(r['robot_reached_ms'] for r in gs)}")
        missing = [r["n"] for r in live if r["robot_reached_ms"] in ("", None)]
        if missing:
            out.append(f"   pose NOT reached within {REACH_WAIT_S} s in rounds {missing}")
    if fps_all:
        out.append(f"loop FPS: all frames {fps_all:.1f}, countdown + throw window {fps_countdown:.1f}")
    return "\n".join(out)


def fps_of(times):
    if len(times) < 2:
        return 0.0
    gaps = [b - a for a, b in zip(times, times[1:]) if 0 < b - a < 0.5]   # skip gaps between rounds
    return 1.0 / statistics.mean(gaps) if gaps else 0.0


def result_text(rec):
    if not rec.scored:
        return f"again ({rec.reason})"
    who = {"user": "YOU WIN", "robot": "ROBOT WINS", "tie": "TIE"}[rec.outcome]
    return f"you {rec.user.upper()}  robot {rec.robot.upper()}  ->  {who}"


# ---------------------------------------------------------------- main loop
def run(args):
    import cv2
    from tracker import Calibration, CurlFilter, HandTracker, clip01, finger_distances

    calib = Calibration()
    if not calib.ready_robot():
        print("ERROR: calibration.json missing or incomplete; calibrate with tracker.py (o / f) first")
        return 1
    settings = Settings(beat=args.beat, first_to=args.first_to, robot_lead=ROBOT_LEAD_S,
                        fair_throw=args.fair_throw)
    game = Round(STRATEGIES[args.mode](), settings)
    live = not args.dry_run
    driver = None
    if live:
        from hand_driver import HandDriver
        driver = HandDriver(port=args.port)
        hand = LiveHand(PoseMover(driver))
    else:
        hand = VirtualHand()
    player = ActionPlayer(hand, beat=settings.beat, throw_speed=args.throw_speed)
    screen = rps_ui.Screen(settings.first_to)
    sound_path = None if args.no_sound or not rps_sound.available() else rps_sound.make_countdown_wav(settings.beat)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    os.makedirs(LOG_DIR, exist_ok=True)
    rpath = os.path.abspath(os.path.join(LOG_DIR, f"rps_game_{stamp}_rounds.csv"))
    fpath = rpath.replace("_rounds.csv", "_frames.csv")
    print(f"{'DRY RUN' if args.dry_run else 'LIVE on ' + driver.port}  mode {args.mode}  beat {settings.beat} s  "
          f"first to {settings.first_to}  rock deadline {settings.rock_confirm} s  fair throw at {settings.fair_throw}  "
          f"throw speed {args.throw_speed}  sound {'on' if sound_path else 'off'}")
    print(f"logs: {rpath}\n      {fpath}")
    print("keys: q/Esc quit, Space start, m switch fair/rigged (between rounds)")

    rows, t_all, t_cd = [], [], []
    pending, watches = [], {}        # round rows waiting for the robot's reach time (live)
    last_throw, angles = None, {}
    last_seen, sound_for, note, note_until = None, None, "", 0.0
    filt = CurlFilter("euro")
    tr = None
    if driver is not None:
        driver.__enter__()           # Ctrl+C / errors -> safe stop (open slowly, torque off)
    try:
        if driver is not None:
            hand.set_curls(POSES["paper"], 3)     # first move: the driver prints the angles, waits for Enter
            _, dt, why = driver.wait_settled()
            print(f"hand open ({why}, {dt:.2f} s); starting the camera ...")
            angles = driver.read_angles()
        tr = HandTracker()
        with open(rpath, "w", newline="") as fr, open(fpath, "w", newline="") as ff:
            rw, fw = csv.DictWriter(fr, ROUND_COLS), csv.writer(ff)
            rw.writeheader()
            fw.writerow(FRAME_COLS)

            def write_row(rec, row, w):
                if w is not None:
                    row["robot_write_ms"] = ms_vs(w.t_write, rec.t_shoot)
                    row["robot_start_ms"] = ms_vs(w.t_start, rec.t_shoot)
                    row["robot_reached_ms"] = ms_vs(w.t_reached, rec.t_shoot)
                rows.append(row)
                rw.writerow(row)
                fr.flush()
                extra = ""
                if rec.commitment is not None:
                    extra = f"  commit {rec.commitment.short} reveal {rec.commitment.choice} " \
                            f"{'OK' if row['verified'] == 1 else 'MISMATCH'}"
                if w is not None:
                    extra += f"  robot reached {row['robot_reached_ms'] or 'NOT'} ms"
                print(f"{rec.n:3d} {rec.mode:6} {result_text(rec):<42} lock {row['lock_ms'] or '-':>5} ms"
                      f"  score {row['score_user']}:{row['score_robot']}{extra}")

            while True:
                r = tr.read()
                if r is None:
                    raise RuntimeError("camera returned no frame")
                t = r.t_capture
                curls = None
                wrist = ("", "")
                if r.right is not None:
                    hh, ww = r.frame.shape[:2]
                    raw = calib.robot_curls(finger_distances(r.right, ww, hh), clip=False)
                    if last_seen is None or t - last_seen > 0.5:
                        filt.reset()
                    last_seen = t
                    curls = clip01(filt(raw, t))
                    x, y, _ = r.right.landmarks[0]
                    wrist = (f"{x:.4f}", f"{y:.4f}")
                gesture = classify(curls) if curls is not None else None

                key = cv2.waitKey(1) & 0xFF
                if key in (ord("q"), 27):
                    print("q pressed")
                    break
                if key == ord("m"):
                    if game.state in (IDLE, READY, MATCH_OVER):
                        new = "rigged" if game.mode == "fair" else "fair"
                        game.set_strategy(STRATEGIES[new]())
                        note, note_until = f"mode -> {new.upper()}", t + 2
                        print(note)
                    else:
                        note, note_until = "mode can only change between rounds", t + 2

                n_hist = len(game.history)
                angles_before = angles
                for a in game.update(t, gesture, start=(key == ord(" "))):
                    player.handle(a, t)
                player.update(t)
                if live and player.last_throw is not last_throw and game.current is not None:
                    last_throw = player.last_throw
                    watches[id(game.current)] = ReachWatch(hand.t_write, last_throw[1], angles_before)
                if game.state == COUNTDOWN and game.current is not sound_for:
                    sound_for = game.current
                    if sound_path:
                        rps_sound.play(sound_path)

                t_read = ""
                if live:                      # read-back once per frame (~4 ms for 8 servos)
                    t0 = time.perf_counter()
                    angles = driver.read_angles()
                    tr_ = (t0 + time.perf_counter()) / 2
                    t_read = f"{tr_:.4f}"
                    for w in watches.values():
                        w.feed(tr_, angles)

                t_all.append(t)
                if game.state in (COUNTDOWN, THROW_WINDOW):
                    t_cd.append(t)
                fw.writerow([f"{t:.4f}", game.state, game.mode, int(r.right is not None), gesture or "none"]
                            + [("" if curls is None else f"{curls[f]:.3f}") for f in ROBOT_FINGERS]
                            + list(wrist) + [hand.pose_name(), t_read]
                            + [("" if angles.get(i) is None else f"{angles[i]:.1f}") for i in SERVO_IDS])
                if len(game.history) > n_hist:
                    rec = game.history[-1]
                    pending.append((rec, round_row(rec, game, args.dry_run)))
                    if game.match_winner is None and game.match_decided:
                        print(f"    match over: {'I win' if game.score['user'] > game.score['robot'] else 'robot wins'}")
                still = []
                for rec, row in pending:     # write once the robot reached its pose (or gave up)
                    w = watches.get(id(rec))
                    now = time.perf_counter()
                    if w is None or w.t_reached is not None or now - w.t_write > REACH_WAIT_S:
                        write_row(rec, row, w)
                        watches.pop(id(rec), None)
                    else:
                        still.append((rec, row))
                pending = still

                img = screen.draw(r.frame, r.right, r.hands, game, t, gesture, curls, hand, args,
                                  fps=r.fps, detect_ms=r.detect_ms, note=note if t < note_until else "",
                                  robot_label="virtual" if args.dry_run else "live")
                cv2.imshow(screen.WINDOW, img)
            for rec, row in pending:
                write_row(rec, row, watches.get(id(rec)))
    except KeyboardInterrupt:
        print("\nCtrl+C")
    finally:
        if tr is not None:
            tr.close()
        cv2.destroyAllWindows()
        if driver is not None:
            driver.safe_stop()        # open slowly (speed 3), torque off; also after errors
            driver.__exit__(None, None, None)
    print("\n" + summary(rows, fps_of(t_all), fps_of(t_cd)))
    print(f"logs: {rpath}")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="robot only drawn on screen, nothing sent")
    ap.add_argument("--mode", choices=list(STRATEGIES), default="fair")
    ap.add_argument("--beat", type=float, default=Settings().beat)
    ap.add_argument("--first-to", type=int, default=Settings().first_to)
    ap.add_argument("--words", action="store_true", help="countdown ROCK/PAPER/SCISSORS instead of 1/2/3")
    ap.add_argument("--no-sound", action="store_true")
    ap.add_argument("--throw-speed", type=int, choices=range(1, 8), default=THROW_SPEED,
                    help="speed of the robot's throw (7 needs checkpoint 2 passed; ROBOT_LEAD_S is for 7)")
    ap.add_argument("--fair-throw", choices=["lock", "shoot"], default=Settings().fair_throw,
                    help="fair: show the sealed choice when my throw locks (default) or land it at SHOOT")
    ap.add_argument("--port")
    args = ap.parse_args()
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
