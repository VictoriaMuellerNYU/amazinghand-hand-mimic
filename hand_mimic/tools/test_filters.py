"""Checkpoint 5 unit test for the curl filters (no camera, synthetic signal).

Run:  hand_mimic/run.sh hand_mimic/tools/test_filters.py [--sweep]

Signal at 27.7 FPS (measured camera rate): 5 s still (curl 0.03 + noise SD 0.008, like the
measured raw jitter), then fast fist <-> open: 0.15 s ramps, 0.35 s holds (1 cycle/s), and a
faster block (0.1 s ramps, 0.15 s holds, 2 cycles/s), same noise.
Per filter: SD while still, min/max reached in the fast blocks (pass: < 0.1 and > 0.9 after
clipping), and lag = how much later the filtered curl crosses 0.5 than the clean signal.
"""
import argparse
import os
import random
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tracker import EURO_BETA, EURO_MIN_CUTOFF, CurlFilter, clip01  # noqa: E402

FPS = 27.7
NOISE = 0.008


def make_signal(seed=1):
    rnd = random.Random(seed)
    dt = 1 / FPS
    t, clean = [], []

    def add(duration, f):
        t0 = t[-1] + dt if t else 0.0
        n = int(round(duration * FPS))
        for i in range(n):
            t.append(t0 + i * dt)
            clean.append(f(i * dt))

    add(5.0, lambda x: 0.03)
    blocks = []
    for ramp, hold, cycles in ((0.15, 0.35, 5), (0.10, 0.15, 5)):
        start = len(t)
        for _ in range(cycles):
            add(ramp, lambda x, r=ramp: 0.03 + 0.97 * x / r)
            add(hold, lambda x: 1.0)
            add(ramp, lambda x, r=ramp: 1.0 - 0.97 * x / r)
            add(hold, lambda x: 0.03)
        blocks.append((start, len(t)))
    noisy = [c + rnd.gauss(0, NOISE) for c in clean]
    n_still = int(5.0 * FPS)
    return t, clean, noisy, n_still, blocks


def crossings(t, x, level=0.5):
    out = []
    for i in range(1, len(x)):
        if (x[i - 1] < level) != (x[i] < level):
            frac = (level - x[i - 1]) / (x[i] - x[i - 1])
            out.append((t[i - 1] + frac * (t[i] - t[i - 1]), x[i] > x[i - 1]))
    return out


def evaluate(kind, **kw):
    t, clean, noisy, n_still, blocks = make_signal()
    f = CurlFilter(kind, **kw)
    y = [f({"index": v}, ti)["index"] for v, ti in zip(noisy, t)]
    yc = [clip01({"i": v})["i"] for v in y]
    sd = statistics.pstdev(y[int(FPS):n_still])          # skip the first second (start-up)
    res = {"sd": sd}
    for name, (a, b) in zip(("1/s", "2/s"), blocks):
        res[f"min {name}"] = min(yc[a + 3:b])
        res[f"max {name}"] = max(yc[a:b])
    cc = crossings(t[n_still:], clean[n_still:])
    fc = crossings(t[n_still:], y[n_still:])
    lags = []
    for tc, up in cc:  # first filtered crossing in the same direction after the clean one
        later = [tf for tf, u in fc if u == up and tf >= tc - 0.02]
        if later:
            lags.append(later[0] - tc)
    res["lag_ms"] = 1000 * statistics.mean(lags)
    res["lag_max_ms"] = 1000 * max(lags)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sweep", action="store_true", help="try several One-Euro settings")
    args = ap.parse_args()

    if args.sweep:
        print(f"{'min_cutoff':>10} {'beta':>5} {'SD still':>9} {'lag ms':>7} {'min':>5} {'max':>5}")
        for mc in (0.5, 1.0, 1.5, 2.0):
            for beta in (0.3, 1.0, 3.0, 10.0):
                r = evaluate("euro", min_cutoff=mc, beta=beta)
                print(f"{mc:10.1f} {beta:5.1f} {r['sd']:9.4f} {r['lag_ms']:7.1f} "
                      f"{min(r['min 1/s'], r['min 2/s']):5.2f} {max(r['max 1/s'], r['max 2/s']):5.2f}")
        return 0

    rows = {k: evaluate(k) for k in ("none", "avg", "euro")}
    print(f"synthetic: {FPS} FPS, noise SD {NOISE}; euro min_cutoff {EURO_MIN_CUTOFF}, beta {EURO_BETA}")
    print(f"{'filter':<6} {'SD still':>9} {'lag ms':>7} {'lag max':>8} {'min 1/s':>8} {'max 1/s':>8} "
          f"{'min 2/s':>8} {'max 2/s':>8}")
    for k, r in rows.items():
        print(f"{k:<6} {r['sd']:9.4f} {r['lag_ms']:7.1f} {r['lag_max_ms']:8.1f} {r['min 1/s']:8.2f} "
              f"{r['max 1/s']:8.2f} {r['min 2/s']:8.2f} {r['max 2/s']:8.2f}")
    ok = []
    for k in ("avg", "euro"):
        r = rows[k]
        checks = [
            (f"{k}: SD lower than none", r["sd"] < rows["none"]["sd"]),
            (f"{k}: reaches < 0.1 and > 0.9 at 1 and 2 cycles/s",
             r["min 1/s"] < 0.1 and r["min 2/s"] < 0.1 and r["max 1/s"] > 0.9 and r["max 2/s"] > 0.9),
            (f"{k}: mean lag < 2 frames ({2000 / FPS:.0f} ms)", r["lag_ms"] < 2000 / FPS),
        ]
        for name, c in checks:
            ok.append(c)
            print(f"[{'PASS' if c else 'FAIL'}] {name}")
    f = CurlFilter("euro")
    f({"i": 0.5}, 0.0)
    f.reset()
    ok.append(f({"i": 0.9}, 0.04)["i"] == 0.9)
    print(f"[{'PASS' if ok[-1] else 'FAIL'}] reset(): first value after reset passes through unchanged")
    print(f"\n{sum(ok)}/{len(ok)} passed")
    return 0 if all(ok) else 1


if __name__ == "__main__":
    sys.exit(main())
