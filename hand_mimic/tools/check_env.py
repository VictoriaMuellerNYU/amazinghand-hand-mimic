"""Checkpoint 0, test 1: import every package we need and print its version.

Run:  conda run --no-capture-output -n amazinghand python hand_mimic/tools/check_env.py
Exit code 0 = all packages imported, 1 = at least one failed.
"""
import importlib
import importlib.metadata as md
import platform
import sys

# (import name, pip distribution name)
PACKAGES = [
    ("numpy", "numpy"),
    ("rustypot", "rustypot"),
    ("cv2", "opencv-python"),
    ("mediapipe", "mediapipe"),
    ("matplotlib", "matplotlib"),
]


def dist_version(name):
    try:
        return md.version(name)
    except md.PackageNotFoundError:
        return "not installed"


def main():
    print(f"Python      {platform.python_version()}  ({sys.executable})")
    print(f"Machine     {platform.machine()}  macOS {platform.mac_ver()[0]}")
    failed = []
    for mod_name, dist in PACKAGES:
        try:
            mod = importlib.import_module(mod_name)
            ver = getattr(mod, "__version__", None) or dist_version(dist)
            print(f"{mod_name:<11} {ver}")
        except Exception as e:  # report every failure, don't stop at the first
            failed.append(mod_name)
            print(f"{mod_name:<11} IMPORT FAILED: {e!r}")

    # Which OpenCV wheels are installed? Both provide the cv2 module.
    print("\nOpenCV wheels:")
    for d in ("opencv-python", "opencv-contrib-python", "opencv-python-headless"):
        print(f"  {d:<24} {dist_version(d)}")

    # Which MediaPipe API is available? (decides how tracker.py is written)
    if "mediapipe" not in failed:
        import mediapipe as mp
        legacy = hasattr(mp, "solutions") and hasattr(mp.solutions, "hands")
        try:
            from mediapipe.tasks.python import vision  # noqa: F401
            tasks = hasattr(vision, "HandLandmarker")
        except Exception:
            tasks = False
        print("\nMediaPipe APIs:")
        print(f"  legacy mp.solutions.hands     {'yes' if legacy else 'NO'}")
        print(f"  Tasks vision.HandLandmarker   {'yes' if tasks else 'NO'}")

    # rustypot: just confirm the class we use exists (no serial port opened)
    if "rustypot" not in failed:
        from rustypot import Scs0009PyController  # noqa: F401
        print("\nrustypot    Scs0009PyController importable: yes")

    print("\nRESULT:", "OK" if not failed else f"FAILED {failed}")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
