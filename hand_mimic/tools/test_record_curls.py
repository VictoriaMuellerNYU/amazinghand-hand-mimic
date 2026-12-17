"""U2 unit tests for record_curls.score_phases and plot_curls.py. NO CAMERA: synthetic recordings.

Run:  hand_mimic/run.sh hand_mimic/tools/test_record_curls.py
"""
import csv
import os
import random
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
from record_curls import FINGERS, PHASE_S, PHASES, READY_S, phase_at, read_csv, score_phases  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append(bool(cond))
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")


def synth(path, fps=28.0, drag=None, lose=None, seed=1):
    """Write a recording: each prompt ramps over its first 0.6 s to the target (bent 0.96, else 0.03),
    plus noise. drag=(phase, finger, value): that finger sits at value in that phase (crosstalk).
    lose=(t0, t1): no hand in that window."""
    rnd = random.Random(seed)
    prev = {f: 0.03 for f in FINGERS}
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["t_rec", "phase", "prompt", "right_hand", "fps"] + [f"raw_{f}" for f in FINGERS]
                   + [f"filt_{f}" for f in FINGERS])
        t = -READY_S
        start = dict(prev)
        last_ph = None
        while t < len(PHASES) * PHASE_S:
            ph = phase_at(t)
            if ph != last_ph:
                start, last_ph = dict(prev), ph
            tgt = {f: 0.03 for f in FINGERS}
            if ph is not None:
                for f in PHASES[ph][2]:
                    tgt[f] = 0.96
                if drag and drag[0] == ph:
                    tgt[drag[1]] = drag[2]
                into = t - ph * PHASE_S
                a = min(1.0, into / 0.6)
                cur = {f: start[f] + (tgt[f] - start[f]) * a for f in FINGERS}
            else:
                cur = dict(prev)
            prev = cur
            hand = not (lose and lose[0] <= t < lose[1])
            raw = [f"{cur[f] + rnd.gauss(0, 0.01):.4f}" if hand else "" for f in FINGERS]
            flt = [f"{cur[f]:.4f}" if hand else "" for f in FINGERS]
            w.writerow([f"{t:.4f}", "" if ph is None else ph, PHASES[ph][0] if ph is not None else "ready",
                        int(hand), f"{fps:.1f}"] + raw + flt)
            t += 1.0 / fps


def main():
    tmp = tempfile.mkdtemp()
    p = os.path.join(tmp, "good.csv")
    synth(p)
    per, checks, summ = score_phases(read_csv(p))
    check("8 prompts scored", len(per) == 8)
    check("clean recording: every check passes", all(ok for _, ok, _ in checks),
          "(" + "; ".join(f"{n.split(':')[0]} {d}" for n, ok, d in checks if not ok) + ")")
    check("ramp (first second) is not scored", all(p_["frames"] < PHASE_S * 28 for p_ in per)
          and all(p_["frames"] >= 40 for p_ in per), f"(frames per prompt {per[1]['frames']})")
    check("fist means ~0.96", all(abs(per[1]["means"][f] - 0.96) < 0.02 for f in FINGERS))

    p = os.path.join(tmp, "drag.csv")
    synth(p, drag=(5, "middle", 0.35))                # bending the ring drags the middle to 0.35
    _, checks, _ = score_phases(read_csv(p))
    ring = [c for c in checks if c[0].startswith("ring only")][0]
    check("crosstalk 0.35 on middle -> ring check FAILS", not ring[1], f"({ring[2]})")
    check("... the other checks still pass", all(ok for n, ok, _ in checks if not n.startswith("ring only")))

    p = os.path.join(tmp, "slow.csv")
    synth(p, fps=20.0)
    _, checks, _ = score_phases(read_csv(p))
    fps = [c for c in checks if c[0].startswith("FPS")][0]
    check("20 FPS -> FPS check FAILS", not fps[1], f"({fps[2]})")

    p = os.path.join(tmp, "lost.csv")
    synth(p, lose=(9.0, 10.0))                        # hand lost during the index prompt (7.5-10 s)
    per, checks, summ = score_phases(read_csv(p))
    check("hand lost: frames without hand not averaged, counted", per[3]["hand_frames"] < per[3]["frames"]
          and per[3]["means"]["index"] is not None, f"({per[3]['hand_frames']}/{per[3]['frames']} with hand)")

    out = os.path.join(tmp, "curls.png")
    r = subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "plot_curls.py"),
                        os.path.join(tmp, "lost.csv"), "--out", out], capture_output=True, text=True)
    check("plot_curls.py writes PNG + scores", r.returncode == 0 and os.path.getsize(out) > 30_000
          and os.path.exists(out[:-4] + "_scores.md"), r.stderr[-300:])
    print(f"\nfigure for a look: {out}")
    print(f"{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
