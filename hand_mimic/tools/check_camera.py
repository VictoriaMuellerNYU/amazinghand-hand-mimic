"""Checkpoint 0, test 2: open the webcam, grab one frame, save it and show it.

Run:  conda run --no-capture-output -n amazinghand python hand_mimic/tools/check_camera.py [--index 0] [--no-window]
No robot involved. Exit code 0 = got a frame, 1 = camera failed.

On macOS the app that runs Python (Terminal, iTerm, VS Code, Claude) needs camera
permission: System Settings > Privacy & Security > Camera.
"""
import argparse
import os
import sys
import time

import cv2

LOG_DIR = os.path.join(os.path.dirname(__file__), "..", "logs")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", type=int, default=0, help="camera index")
    ap.add_argument("--no-window", action="store_true", help="don't open a window")
    args = ap.parse_args()

    t0 = time.perf_counter()
    cap = cv2.VideoCapture(args.index, cv2.CAP_AVFOUNDATION)
    if not cap.isOpened():
        print(f"FAIL: could not open camera {args.index} "
              "(no camera, or camera permission not granted to this app)")
        return 1

    # The first frames can be black while the sensor adjusts: read a few.
    frame, ok = None, False
    for _ in range(10):
        ok, frame = cap.read()
    t_open = time.perf_counter() - t0
    cap.release()

    if not ok or frame is None:
        print("FAIL: camera opened but returned no frame (permission denied?)")
        return 1

    h, w = frame.shape[:2]
    mean = float(frame.mean())
    print(f"camera {args.index}: frame {w}x{h}, mean brightness {mean:.1f}/255, "
          f"open+10 frames in {t_open:.2f} s")
    if mean < 5:
        print("WARNING: frame is almost black (lens covered or permission issue)")

    os.makedirs(LOG_DIR, exist_ok=True)
    path = os.path.abspath(os.path.join(LOG_DIR, "camera_check.jpg"))
    cv2.imwrite(path, frame)
    print(f"saved {path}")

    if not args.no_window:
        cv2.imshow("check_camera (press any key)", frame)
        cv2.waitKey(3000)
        cv2.destroyAllWindows()

    print("RESULT: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
