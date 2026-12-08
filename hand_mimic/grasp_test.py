"""Compare two thumb curl settings in a fixed, tabletop grasp test."""

import argparse
import csv
from datetime import datetime
from pathlib import Path
import time

from hand_config import FINGERS

THUMB_SETTINGS = {"A": 0.45, "B": 0.70}
FINGER_CURL = 0.60
OBSERVE_SECONDS = 3
OUTCOMES = {"h": "held", "s": "slipped", "m": "missed", "x": "skipped"}
LOG_DIR = Path(__file__).with_name("logs")


def trial_order(pairs):
    for pair in range(1, pairs + 1):
        for condition in ("AB" if pair % 2 else "BA"):
            yield pair, condition


def grasp_curls(condition, finger_curl):
    return {finger: THUMB_SETTINGS[condition] if finger == "thumb" else finger_curl
            for finger in FINGERS}


def score_trial():
    while True:
        answer = input("Outcome [h held / s slipped / m missed / x skip / q quit]: ").strip().lower()
        if answer in OUTCOMES or answer == "q":
            return answer


def open_for_trial(hand):
    hand.open_hand()
    angles, _, _ = hand.wait_settled()
    errors = hand.errors(angles)
    if len(errors) != 2 * len(FINGERS) or max(abs(error) for error in errors.values()) > 5.0:
        raise RuntimeError("The hand did not reach the open pose. Check for an obstruction.")


def run_live(port, object_name, pairs, finger_curl):
    from hand_driver import HandDriver

    print(f"Object: {object_name}. Keep the hand fixed over a tray. Use a lightweight, soft object.")
    print(f"Index, middle and ring curl: {finger_curl:.2f} in both conditions.")
    print("Use the same placement every trial. Keep fingers clear and move the support by its handle.")
    tallies = {condition: dict.fromkeys(OUTCOMES.values(), 0) for condition in THUMB_SETTINGS}
    log_path = LOG_DIR / f"grasp_test_{datetime.now():%Y%m%d_%H%M%S_%f}.csv"
    with HandDriver(port=port) as hand:
        open_for_trial(hand)
        LOG_DIR.mkdir(exist_ok=True)
        with log_path.open("x", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(("pair", "condition", "object", "thumb_curl", "other_finger_curl",
                             "observation_seconds", "outcome"))
            for pair, condition in trial_order(pairs):
                print(f"\nPair {pair}/{pairs}, condition {condition}")
                answer = input("Position the supported object and clear the hand. Enter to close, Q to stop: ")
                if answer.strip().lower() == "q":
                    break
                if answer.strip():
                    print("Trial skipped before motion.")
                    outcome = "skipped"
                else:
                    hand.set_curls(grasp_curls(condition, finger_curl))
                    print(f"Withdraw the support by its handle and observe for {OBSERVE_SECONDS} seconds.", flush=True)
                    time.sleep(OBSERVE_SECONDS)
                    open_for_trial(hand)
                    answer = score_trial()
                    outcome = "skipped" if answer == "q" else OUTCOMES[answer]
                writer.writerow((pair, condition, object_name, THUMB_SETTINGS[condition], finger_curl,
                                 OBSERVE_SECONDS, outcome))
                stream.flush()
                tallies[condition][outcome] += 1
                if answer == "q":
                    break

    for condition, counts in tallies.items():
        scored = counts["held"] + counts["slipped"] + counts["missed"]
        print(f"{condition} (thumb {THUMB_SETTINGS[condition]:.2f}): "
              f"{counts['held']}/{scored} held, {counts['slipped']} slipped, "
              f"{counts['missed']} missed, {counts['skipped']} skipped")
    print(f"Results: {log_path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="move the robot and record operator scores")
    parser.add_argument("--port", help="robot serial port, e.g. COM4")
    parser.add_argument("--object", default="foam ball", dest="object_name", help="object label for the CSV")
    parser.add_argument("--pairs", default=3, type=int, help="trials per thumb setting (default: 3)")
    parser.add_argument("--finger-curl", default=FINGER_CURL, type=float,
                        help="index, middle and ring target on the 0–1 curl scale (default: 0.60)")
    args = parser.parse_args()
    if args.pairs < 1:
        parser.error("--pairs must be at least 1")
    if not 0.0 <= args.finger_curl <= 1.0:
        parser.error("--finger-curl must be between 0 and 1")
    if args.live:
        run_live(args.port, args.object_name, args.pairs, args.finger_curl)
    else:
        for pair, condition in trial_order(args.pairs):
            print(f"Pair {pair}, condition {condition}: {grasp_curls(condition, args.finger_curl)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
