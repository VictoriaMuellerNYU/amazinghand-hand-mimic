"""U2: camera tracking with landmarks + guided curl recording. NO ROBOT.

Run in Terminal (the camera needs Terminal's camera permission):
  hand_mimic/run.sh hand_mimic/tools/record_curls.py
Keys:
  s      save the current frame (landmarks + curl bars) to logs/figures/landmarks_<time>.png
         (camera images are kept out of git, see .gitignore)
  r      guided recording: 3 s get ready, then 8 prompts x 2.5 s = 20 s:
         open hand -> fist -> open -> index only -> middle only -> ring only -> thumb only -> open
         palm to the camera, as in calibration. Logged to logs/record_curls_<time>.csv
  q/Esc  quit

Uses tracker.py as it is: HandTracker (right hand only, 640x480, capture thread), the existing
calibration.json, CURL_SOURCE (image method for index/middle/ring, world 4->17 for the thumb) and
the One-Euro CurlFilter (the default). Each frame logs raw and filtered curl (both UNclipped, like
the filter input) per finger, the current prompt and the FPS.

When a recording ends it prints the U2 scores (score_phases): each prompt is judged on its last
SCORE_S seconds (the first second is the change between poses), using the filtered curl clipped to
[0, 1]. Then: hand_mimic/run.sh hand_mimic/tools/plot_curls.py <the csv>
"""
import csv
import os
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

FINGERS = ("index", "middle", "ring", "thumb")
# (label, short label for the plot, which fingers should be bent)
PHASES = [
    ("open hand", "open", ()),
    ("FIST", "fist", FINGERS),
    ("open hand", "open", ()),
    ("bend INDEX only", "index", ("index",)),
    ("bend MIDDLE only", "middle", ("middle",)),
    ("bend RING only", "ring", ("ring",)),
    ("fold THUMB only", "thumb", ("thumb",)),
    ("open hand", "open", ()),
]
PHASE_S = 2.5
READY_S = 3.0
SCORE_S = 1.5          # judge each prompt on its last 1.5 s
OPEN_MAX, FIST_MIN = 0.1, 0.9
BENT_MIN, OTHER_MAX = 0.8, 0.2
FPS_MIN = 25.0
LOG_DIR = os.path.join(HERE, "..", "logs")
FIG_DIR = os.path.join(LOG_DIR, "figures")


def clip(v):
    return None if v is None else min(1.0, max(0.0, v))


def phase_at(t_rec):
    """Prompt index for seconds since the recording started (after the get-ready time), or None."""
    if t_rec < 0:
        return None
    i = int(t_rec // PHASE_S)
    return i if i < len(PHASES) else None


def score_phases(rows):
    """rows: dicts with t_rec (s), phase (index), filt_<finger> (unclipped or ''), fps.
    Returns (per_phase list, checks list of (name, passed, detail), summary dict). Pure, no camera."""
    per_phase = []
    for i, (label, short, bent) in enumerate(PHASES):
        t_end = (i + 1) * PHASE_S
        sel = [r for r in rows if r["phase"] == i and r["t_rec"] >= t_end - SCORE_S]
        means = {}
        for f in FINGERS:
            vals = [clip(r[f"filt_{f}"]) for r in sel if r[f"filt_{f}"] is not None]
            means[f] = statistics.mean(vals) if vals else None
        n_hand = sum(1 for r in sel if r["filt_index"] is not None)
        per_phase.append({"i": i, "label": label, "short": short, "bent": bent, "means": means,
                          "frames": len(sel), "hand_frames": n_hand})

    checks = []

    def fmt(v):
        return "--" if v is None else f"{v:.2f}"

    opens = [p for p in per_phase if not p["bent"]]
    vals = [p["means"][f] for p in opens for f in FINGERS]
    ok = all(v is not None and v <= OPEN_MAX for v in vals)
    worst = max((v for v in vals if v is not None), default=None)
    checks.append((f"open phases: every curl <= {OPEN_MAX}", ok, f"worst {fmt(worst)}"))
    fist = [p for p in per_phase if set(p["bent"]) == set(FINGERS)]
    vals = [p["means"][f] for p in fist for f in FINGERS]
    ok = all(v is not None and v >= FIST_MIN for v in vals)
    low = min((v for v in vals if v is not None), default=None)
    checks.append((f"fist: every curl >= {FIST_MIN}", ok, f"lowest {fmt(low)}"))
    for p in per_phase:
        if len(p["bent"]) != 1:
            continue
        f = p["bent"][0]
        others = {g: p["means"][g] for g in FINGERS if g != f}
        worst_o = max(others.items(), key=lambda kv: -1 if kv[1] is None else kv[1])
        ok = (p["means"][f] is not None and p["means"][f] >= BENT_MIN
              and all(v is not None and v <= OTHER_MAX for v in others.values()))
        checks.append((f"{f} only: {f} >= {BENT_MIN}, others <= {OTHER_MAX}", ok,
                       f"{f} {fmt(p['means'][f])}, worst other {worst_o[0]} {fmt(worst_o[1])}"))
    fps = [r["fps"] for r in rows if r["fps"] and r["phase"] is not None]
    fps_mean = statistics.mean(fps) if fps else 0.0
    checks.append((f"FPS >= {FPS_MIN:.0f} with landmarks drawn", fps_mean >= FPS_MIN,
                   f"mean {fps_mean:.1f}, min {min(fps) if fps else 0:.1f}"))
    hand = sum(1 for r in rows if r["phase"] is not None and r["filt_index"] is not None)
    total = sum(1 for r in rows if r["phase"] is not None)
    summary = {"fps_mean": fps_mean, "frames": total, "hand_frames": hand}
    return per_phase, checks, summary


def read_csv(path):
    rows = []
    with open(path) as f:
        for r in csv.DictReader(f):
            row = {"t_rec": float(r["t_rec"]), "phase": int(r["phase"]) if r["phase"] != "" else None,
                   "prompt": r["prompt"], "fps": float(r["fps"]) if r["fps"] else 0.0}
            for f_ in FINGERS:
                for kind in ("raw", "filt"):
                    v = r[f"{kind}_{f_}"]
                    row[f"{kind}_{f_}"] = float(v) if v != "" else None
            rows.append(row)
    return rows


def print_scores(rows, path=None):
    per_phase, checks, summary = score_phases(rows)
    print(("\n" + path if path else "") + f"\nmean filtered curl over the last {SCORE_S} s of each prompt:")
    print(f"  {'prompt':<18}" + "".join(f"{f:>8}" for f in FINGERS) + "   frames (hand)")
    for p in per_phase:
        print(f"  {p['label']:<18}" + "".join(f"{p['means'][f]:8.2f}" if p['means'][f] is not None else "      --"
                                            for f in FINGERS) + f"   {p['frames']} ({p['hand_frames']})")
    print(f"right hand in {summary['hand_frames']}/{summary['frames']} frames")
    for name, ok, detail in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}  ({detail})")
    return per_phase, checks, summary


def main():
    import cv2
    from tracker import Calibration, CurlFilter, HandTracker, draw, draw_curls, finger_distances

    tr = HandTracker()
    calib = Calibration()
    if not calib.ready_robot():
        tr.close()
        raise SystemExit("calibration.json is not complete: run hand_mimic/tracker.py and press o / f first")
    filt = CurlFilter("euro")
    os.makedirs(FIG_DIR, exist_ok=True)
    rec = None            # {"t0", "path", "file", "writer", "rows"}
    last_seen = 0.0
    msg, msg_until = "", 0.0
    print("keys: s = save frame, r = guided 20 s recording, q / Esc = quit")
    try:
        while True:
            r = tr.read()
            if r is None:
                print("camera returned no frame")
                break
            raw = curls = None
            if r.right is not None:
                h, w = r.frame.shape[:2]
                raw = calib.robot_curls(finger_distances(r.right, w, h), clip=False)
                if r.t_capture - last_seen > 0.5:
                    filt.reset()
                last_seen = r.t_capture
                curls = filt(raw, r.t_capture)
            lines = [msg] if time.perf_counter() < msg_until else []
            if rec is not None:
                t_rec = r.t_capture - rec["t0"] - READY_S
                ph = phase_at(t_rec)
                if t_rec < 0:
                    lines.append(f"get ready: {PHASES[0][0]} in {-t_rec:.1f} s")
                elif ph is not None:
                    left = (ph + 1) * PHASE_S - t_rec
                    nxt = PHASES[ph + 1][0] if ph + 1 < len(PHASES) else "done"
                    lines.append(f">>> {PHASES[ph][0]}   ({left:.1f} s, next: {nxt})")
                row = {"t_rec": t_rec, "phase": ph, "fps": r.fps}
                for f in FINGERS:
                    row[f"raw_{f}"] = raw[f] if raw else None
                    row[f"filt_{f}"] = curls[f] if curls else None
                rec["writer"].writerow([f"{t_rec:.4f}", "" if ph is None else ph,
                                        PHASES[ph][0] if ph is not None else ("ready" if t_rec < 0 else "end"),
                                        int(r.right is not None), f"{r.fps:.1f}"]
                                       + ["" if row[f"raw_{f}"] is None else f"{row[f'raw_{f}']:.4f}" for f in FINGERS]
                                       + ["" if row[f"filt_{f}"] is None else f"{row[f'filt_{f}']:.4f}" for f in FINGERS])
                rec["rows"].append(row)
                if t_rec >= len(PHASES) * PHASE_S:
                    rec["file"].close()
                    print_scores(rec["rows"], rec["path"])
                    print(f"plot: hand_mimic/run.sh hand_mimic/tools/plot_curls.py {os.path.relpath(rec['path'])}")
                    msg, msg_until = "recording saved (scores in Terminal)", time.perf_counter() + 3
                    rec = None
            img = draw(r, lines)
            img = draw_curls(img, {f: clip(v) for f, v in curls.items()} if curls else None,
                             "curl (One-Euro)")
            if rec is not None and rec["rows"] and rec["rows"][-1]["phase"] is not None:
                # big prompt in the middle so it can be read from a distance
                txt = PHASES[rec["rows"][-1]["phase"]][0]
                (tw, th), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, 1.4, 4)
                x, y = (img.shape[1] - tw) // 2, 120
                cv2.putText(img, txt, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 8)
                cv2.putText(img, txt, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 255, 255), 4)
            cv2.imshow("record curls (s save, r record, q quit)", img)
            k = cv2.waitKey(1) & 0xFF
            if k in (ord("q"), 27):
                break
            if k == ord("s"):
                p = os.path.join(FIG_DIR, f"landmarks_{time.strftime('%Y%m%d_%H%M%S')}.png")
                cv2.imwrite(p, img)
                print(f"saved {os.path.abspath(p)}")
                msg, msg_until = f"saved {os.path.basename(p)}", time.perf_counter() + 2
            if k == ord("r") and rec is None:
                path = os.path.abspath(os.path.join(LOG_DIR, f"record_curls_{time.strftime('%Y%m%d_%H%M%S')}.csv"))
                fobj = open(path, "w", newline="")
                w = csv.writer(fobj)
                w.writerow(["t_rec", "phase", "prompt", "right_hand", "fps"] + [f"raw_{f}" for f in FINGERS]
                           + [f"filt_{f}" for f in FINGERS])
                rec = {"t0": time.perf_counter(), "path": path, "file": fobj, "writer": w, "rows": []}
                print(f"recording -> {path}")
    finally:
        if rec is not None:
            rec["file"].close()
            print(f"recording stopped early: {rec['path']}")
        tr.close()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
