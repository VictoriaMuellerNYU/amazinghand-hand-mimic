"""RPS checkpoint 3: reading MY throw. Camera only, no robot.

Run (in Terminal, needs camera permission):
  hand_mimic/run.sh hand_mimic/tools/test_rps_gesture.py                    # 60 throws (20 each), hand still
  hand_mimic/run.sh hand_mimic/tools/test_rps_gesture.py --rounds 10 --style pump   # motion-blur check
  hand_mimic/run.sh hand_mimic/tools/test_rps_gesture.py --analyze logs/rps_gesture_<time>_rounds.csv
  ... --analyze <file> --rock-confirm 0.45     # re-score the logged frames with another rock deadline

Measurement defaults (run 2 on): rock deadline 0.6 s, window until SHOOT + 0.8 s, so no late throw is
cut off; frames are logged until the window ends, so any shorter deadline can be re-scored offline.
Sound: a tick on beats 1, 2, 3 and a high tone on SHOOT (rps_sound.py, macOS afplay); --no-sound.
Screen: the countdown shows 1 / 2 / 3 / SHOOT! (no gesture names), the gesture to throw is the only
big word (run 1 showed ROCK / PAPER / SCISSORS as countdown words, which confused me).

Each round uses the REAL game logic (rps_logic.Round, robot actions ignored):
  1. The screen says which gesture to throw next (random order, balanced).
  2. Hold a fist ~1 s (or press Space) -> ROCK ... PAPER ... SCISSORS ... SHOOT! (--beat 0.5)
  3. Throw the gesture on SHOOT. The round's result is the gesture the game locked
     (3 stable frames; rock only from SHOOT + 0.35 s), or "unclear" if nothing locked.
  After a rock throw, open your hand once before the next fist hold (D1).
  --style pump: pump your fist up and down on each beat (motion blur check).

Logs (hand_mimic/logs/rps_gesture_<time>_rounds.csv and _frames.csv):
  rounds: target, locked gesture, outcome (correct / wrong / unclear), SHOOT -> lock (ms), style
  frames: every frame from countdown start to the result: t vs SHOOT, raw + filtered curls of index,
          middle, ring, thumb, an UNCALIBRATED little-finger ratio (17->20 / palm), classifier output.
At the end (or with --analyze): confusion matrix, accuracy, lock times per gesture, the suggested
rock-confirm time (95th percentile of paper/scissors lock times + 1 frame) and how often a paper
throw passed through "scissors" frames on the way.
Keys: q / Esc = stop (the rounds so far are kept), Space = start a round.
"""
import os

os.environ.setdefault("GLOG_minloglevel", "2")

import argparse  # noqa: E402
import csv  # noqa: E402
import math  # noqa: E402
import random  # noqa: E402
import statistics  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from rps_logic import (COUNTDOWN, GESTURES, READY, RESULT, THROW_WINDOW, UNCLEAR,  # noqa: E402
                       FairStrategy, Round, Settings, classify)
import rps_sound  # noqa: E402

LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "logs")
CURL_FINGERS = ("index", "middle", "ring", "thumb")
ROUND_COLS = ["n", "target", "locked", "outcome", "reason", "lock_ms", "style", "t_shoot", "rock_confirm_ms"]
FRAME_COLS = (["n", "target", "style", "t_ms", "state", "hand"] + [f"raw_{f}" for f in CURL_FINGERS]
              + [f"{f}" for f in CURL_FINGERS] + ["little_ratio", "gesture"])


def make_targets(n, rnd):
    """Balanced random order: n throws, as equal per gesture as possible."""
    t = [GESTURES[i % 3] for i in range(n)]
    rnd.shuffle(t)
    return t


def little_ratio(hand, w, h):
    """Little finger base 17 -> tip 20, divided by palm size (wrist 0 -> middle base 9), in pixels.
    Not calibrated (calibration.json has no little finger): only logged for offline comparison."""
    px = [(x * w, y * h) for x, y, _ in hand.landmarks]
    palm = math.dist(px[0], px[9]) or 1e-9
    return math.dist(px[17], px[20]) / palm


def percentile(vals, p):
    """Linear-interpolated percentile (like numpy's default), p in 0..100."""
    v = sorted(vals)
    if not v:
        return None
    k = (len(v) - 1) * p / 100
    lo, hi = math.floor(k), math.ceil(k)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def rescore(rounds, frames, rock_confirm_ms, window_after_ms=600, window_before_ms=100, stable=3):
    """Re-run the lock rule of rps_logic.Round on the logged frames with another rock deadline.
    Only valid up to the window the run was recorded with (frames end there)."""
    by_n = {}
    for f in frames:
        by_n.setdefault(str(f["n"]), []).append(f)
    out = []
    for r in rounds:
        run_g, run_len, locked, lock_ms = None, 0, None, None
        for f in by_n.get(str(r["n"]), []):
            t = float(f["t_ms"])
            if t < -window_before_ms or t > window_after_ms:
                continue
            g = f["gesture"]
            if g in GESTURES and g == run_g:
                run_len += 1
            elif g in GESTURES:
                run_g, run_len = g, 1
            else:
                run_g, run_len = None, 0
            if run_g and run_len >= stable and (run_g != "rock" or t >= rock_confirm_ms):
                locked, lock_ms = run_g, t
                break
        outcome = "unclear" if locked is None else ("correct" if locked == r["target"] else "wrong")
        out.append({**r, "locked": locked or UNCLEAR, "outcome": outcome,
                    "lock_ms": "" if lock_ms is None else f"{lock_ms:.0f}"})
    return out


def summarize(rounds, frames=None, frame_ms=1000 / 28, rock_confirm_ms=350):
    """rounds: list of dicts with target, locked, outcome, lock_ms. frames: optional frame dicts.
    Returns the summary text (also used by --analyze)."""
    out = []
    cols = list(GESTURES) + [UNCLEAR]
    n = len(rounds)
    out.append(f"{n} rounds")
    out.append("confusion matrix (rows = what I threw, columns = what the game locked):")
    out.append(f"{'':>10}" + "".join(f"{c:>10}" for c in cols) + f"{'n':>6}")
    for g in GESTURES:
        rs = [r for r in rounds if r["target"] == g]
        out.append(f"{g:>10}" + "".join(f"{sum(r['locked'] == c for r in rs):>10}" for c in cols) + f"{len(rs):>6}")
    correct = sum(r["outcome"] == "correct" for r in rounds)
    wrong = sum(r["outcome"] == "wrong" for r in rounds)
    unclear = sum(r["outcome"] == "unclear" for r in rounds)
    if n:
        out.append(f"accuracy {correct}/{n} = {100 * correct / n:.1f} %   wrong class {wrong}/{n}   unclear {unclear}/{n}")
    out.append("SHOOT -> lock (correct rounds), mean ± SD [min..max]:")
    lock = {}
    for g in GESTURES:
        v = [float(r["lock_ms"]) for r in rounds if r["target"] == g and r["outcome"] == "correct"]
        lock[g] = v
        if v:
            sd = statistics.stdev(v) if len(v) > 1 else 0.0
            out.append(f"   {g:<9} {statistics.mean(v):5.0f} ± {sd:3.0f} ms  [{min(v):.0f}..{max(v):.0f}]  n={len(v)}")
        else:
            out.append(f"   {g:<9} -")
    ps = lock["paper"] + lock["scissors"]
    if ps:
        p95 = percentile(ps, 95)
        out.append(f"paper+scissors lock time: 95th percentile {p95:.0f} ms -> suggested rock-confirm "
                   f"{p95 + frame_ms:.0f} ms (+1 frame)  (this run: {rock_confirm_ms:.0f} ms)")
    if frames:
        # paper rounds: frames classified scissors between window start and the lock / end
        by_n = {}
        for f in frames:
            by_n.setdefault(str(f["n"]), []).append(f)
        paper_rounds = [r for r in rounds if r["target"] == "paper"]
        passed = 0
        for r in paper_rounds:
            fs = [f for f in by_n.get(str(r["n"]), []) if float(f["t_ms"]) >= -100
                  and (r["lock_ms"] in ("", None) or float(f["t_ms"]) <= float(r["lock_ms"]))]
            passed += any(f["gesture"] == "scissors" for f in fs)
        locked_sc = sum(r["locked"] == "scissors" for r in paper_rounds)
        out.append(f"paper throws with >= 1 'scissors' frame on the way: {passed}/{len(paper_rounds)}; "
                   f"locked as scissors: {locked_sc}/{len(paper_rounds)}")
        styles = sorted({r.get("style", "") for r in rounds})
        if len(styles) > 1:
            for s in styles:
                rs = [r for r in rounds if r.get("style") == s]
                c = sum(r["outcome"] == "correct" for r in rs)
                w = sum(r["outcome"] == "wrong" for r in rs)
                out.append(f"style {s}: correct {c}/{len(rs)}, wrong {w}/{len(rs)}")
    return "\n".join(out)


def analyze(path, rock_confirm=None, window_after=None):
    with open(path) as f:
        rounds = list(csv.DictReader(f))
    fpath = path.replace("_rounds.csv", "_frames.csv")
    frames = None
    if os.path.exists(fpath):
        with open(fpath) as f:
            frames = list(csv.DictReader(f))
    if rock_confirm is None:
        print(summarize(rounds, frames))
        return
    if frames is None:
        raise SystemExit("re-scoring needs the _frames.csv next to the rounds file")
    rc, wa = rock_confirm * 1000, (window_after or 0.8) * 1000
    # after a lock the player may open the hand, so only deadlines up to the recorded one are valid
    recorded = min(float(r.get("rock_confirm_ms") or 350) for r in rounds)
    if rc > recorded:
        raise SystemExit(f"--rock-confirm {rc:.0f} ms is later than the {recorded:.0f} ms this run was "
                         "recorded with: after a lock the hand may change, so that can't be re-scored")
    print(f"RE-SCORED with rock deadline {rc:.0f} ms, window until {wa:.0f} ms (recorded with {recorded:.0f} ms)")
    print(summarize(rescore(rounds, frames, rc, wa), frames, rock_confirm_ms=rc))
    print("\nsweep of the rock deadline:")
    for x in list(range(300, int(recorded), 50)) + [int(recorded)]:
        rs = rescore(rounds, frames, x, wa)
        c = sum(r["outcome"] == "correct" for r in rs)
        w = sum(r["outcome"] == "wrong" for r in rs)
        rl = [float(r["lock_ms"]) for r in rs if r["target"] == "rock" and r["outcome"] == "correct"]
        print(f"   {x:4d} ms: correct {c}/{len(rs)}  wrong {w}  unclear {len(rs) - c - w}"
              + (f"   rock locked at {statistics.mean(rl):.0f} ms" if rl else ""))


def big_text(img, text, y, scale=2.0, color=(255, 255, 255)):
    import cv2
    (tw, _), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, 5)
    x = (img.shape[1] - tw) // 2
    cv2.putText(img, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 9)
    cv2.putText(img, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, color, 4)


def run(args):
    import cv2
    from tracker import Calibration, CurlFilter, HandTracker, clip01, draw, draw_curls, finger_distances

    calib = Calibration()
    if not calib.ready_robot():
        print("ERROR: calibration.json missing or incomplete; calibrate with tracker.py (o / f) first")
        return 1
    seed = int(time.time())
    targets = make_targets(args.rounds, random.Random(seed))
    stamp = time.strftime("%Y%m%d_%H%M%S")
    os.makedirs(LOG_DIR, exist_ok=True)
    rpath = os.path.abspath(os.path.join(LOG_DIR, f"rps_gesture_{stamp}_rounds.csv"))
    fpath = rpath.replace("_rounds.csv", "_frames.csv")
    print(f"{args.rounds} throws, style {args.style}, beat {args.beat} s, filter {args.filter}, seed {seed}, "
          f"rock deadline {args.rock_confirm} s, window until SHOOT + {args.window_after} s, "
          f"sound {'off' if args.no_sound else 'on'}")
    print(f"logs: {rpath}\n      {fpath}")
    print("Hold a fist ~1 s (or Space) to start each round; throw the gesture shown on SHOOT. q = stop.")

    settings = Settings(beat=args.beat, rock_confirm=args.rock_confirm, window_after=args.window_after,
                        first_to=10 ** 9, idle_after=10 ** 9)
    game = Round(FairStrategy(), settings)
    sound_path = None
    if not args.no_sound:
        if rps_sound.available():
            sound_path = rps_sound.make_countdown_wav(args.beat)
        else:
            print("WARNING: afplay not found, no sound")
    sound_for = None      # the round whose countdown sound was started
    filt = CurlFilter(args.filter)
    tr = HandTracker()
    rounds, frames = [], []
    last_seen = None
    fps_list = []
    msg = ""
    with open(rpath, "w", newline="") as fr, open(fpath, "w", newline="") as ff:
        rw, fw = csv.writer(fr), csv.writer(ff)
        rw.writerow(ROUND_COLS)
        fw.writerow(FRAME_COLS)
        try:
            while len(rounds) < len(targets):
                k = len(rounds)
                target = targets[k]
                r = tr.read()
                if r is None:
                    raise RuntimeError("camera returned no frame")
                t = r.t_capture
                raw = curls = None
                lr = ""
                if r.right is not None:
                    h, w = r.frame.shape[:2]
                    raw = calib.robot_curls(finger_distances(r.right, w, h), clip=False)
                    if last_seen is None or t - last_seen > 0.5:
                        filt.reset()
                    last_seen = t
                    curls = clip01(filt(raw, t))
                    lr = f"{little_ratio(r.right, w, h):.4f}"
                gesture = classify(curls) if curls is not None else None
                key = cv2.waitKey(1) & 0xFF
                if key in (ord("q"), 27):
                    print("q pressed: stopping, rounds so far are kept")
                    break
                n_hist = len(game.history)
                game.update(t, gesture, start=(key == ord(" ")))
                if game.state == COUNTDOWN and game.current is not sound_for:
                    sound_for = game.current
                    if sound_path:
                        rps_sound.play(sound_path)
                # log every frame from countdown start until the window ends (also after a lock),
                # so the lock rule can be re-scored offline with another rock deadline
                if game.current is not None and (game.state in (COUNTDOWN, THROW_WINDOW)
                                                 or t <= game.current.t_shoot + args.window_after + 0.05):
                    rec = game.current
                    kk = game.current.n    # round number of the game record (== k + 1 while it runs)
                    fw.writerow([kk, targets[kk - 1], args.style, f"{(t - rec.t_shoot) * 1000:.1f}", game.state,
                                 int(r.right is not None)]
                                + [("" if raw is None or raw[f] is None else f"{raw[f]:.4f}") for f in CURL_FINGERS]
                                + [("" if curls is None or curls[f] is None else f"{curls[f]:.4f}") for f in CURL_FINGERS]
                                + [lr, gesture or "none"])
                if len(game.history) > n_hist:
                    rec = game.history[-1]
                    locked = rec.user if rec.scored else UNCLEAR
                    outcome = "unclear" if not rec.scored else ("correct" if rec.user == target else "wrong")
                    lock_ms = f"{(rec.t_lock - rec.t_shoot) * 1000:.0f}" if rec.scored else ""
                    row = {"n": k + 1, "target": target, "locked": locked, "outcome": outcome,
                           "reason": rec.reason, "lock_ms": lock_ms, "style": args.style,
                           "t_shoot": f"{rec.t_shoot:.3f}", "rock_confirm_ms": f"{args.rock_confirm * 1000:.0f}"}
                    rounds.append(row)
                    rw.writerow([row[c] for c in ROUND_COLS])
                    fr.flush()
                    ff.flush()
                    msg = (f"{target.upper()} -> read {locked.upper()}"
                           + (f" in {lock_ms} ms" if lock_ms else f" ({rec.reason})"))
                    print(f"{k + 1:3d}/{len(targets)}  {msg}  [{outcome}]")
                fps_list.append(r.fps)

                img = draw_curls(draw(r, [f"round {min(k + 1, len(targets))}/{len(targets)}  style {args.style}",
                                          f"state {game.state}  read: {gesture or '-'}"]), curls, "curl")
                hh = img.shape[0]
                if game.state in (READY, "IDLE"):
                    big_text(img, f"next: {target.upper()}", hh // 2 - 40, 2.0, (0, 255, 255))
                    p = game.hold_progress(t)
                    sub = ("open your hand once, then hold a fist" if not game.armed
                           else f"hold a fist to start  {'#' * int(p * 10):<10}")
                    big_text(img, sub, hh // 2 + 10, 0.7)
                elif game.state in (COUNTDOWN, THROW_WINDOW):
                    beat_k = int((t - game.current.t_countdown) // args.beat)
                    word = ("1", "2", "3", "SHOOT!")[max(0, min(3, beat_k))]
                    big_text(img, target.upper(), hh // 2 - 50, 2.4, (0, 255, 255))
                    big_text(img, word, hh // 2 + 40, 1.4,
                             (0, 0, 255) if word == "SHOOT!" else (255, 255, 255))
                elif game.state == RESULT:
                    ok = rounds and rounds[-1]["outcome"] == "correct"
                    big_text(img, msg, hh // 2, 1.0, (0, 220, 0) if ok else (0, 0, 255))
                cv2.imshow("RPS gesture test (q = stop)", img)
        except KeyboardInterrupt:
            print("\nCtrl+C: stopping, rounds so far are kept")
        finally:
            tr.close()
            cv2.destroyAllWindows()
    if fps_list:
        print(f"\nloop FPS: mean {statistics.mean(fps_list):.1f}")
    with open(fpath) as f:
        frames = list(csv.DictReader(f))
    print(summarize([{**r, "n": str(r["n"])} for r in rounds], frames, rock_confirm_ms=args.rock_confirm * 1000))
    print(f"\nlogs: {rpath}")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=60, help="number of throws (balanced over the 3 gestures)")
    ap.add_argument("--style", choices=("still", "pump"), default="still",
                    help="pump = pump your fist up and down on each beat (motion blur check)")
    ap.add_argument("--beat", type=float, default=Settings().beat)
    ap.add_argument("--filter", choices=("none", "avg", "euro"), default="euro")
    ap.add_argument("--rock-confirm", type=float, default=0.6,
                    help="rock counts only from SHOOT + this (s); measurement default 0.6 (game: set from this test)")
    ap.add_argument("--window-after", type=float, default=0.8, help="throw window ends at SHOOT + this (s)")
    ap.add_argument("--no-sound", action="store_true")
    ap.add_argument("--analyze", metavar="ROUNDS_CSV", help="only print the summary of an earlier run")
    args = ap.parse_args()
    if args.analyze:
        explicit = "--rock-confirm" in sys.argv
        analyze(args.analyze, args.rock_confirm if explicit else None, args.window_after)
        return 0
    if args.window_after <= args.rock_confirm:
        ap.error("--window-after must be later than --rock-confirm")
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
