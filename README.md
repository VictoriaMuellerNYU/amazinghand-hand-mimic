# AmazingHand webcam hand mimic

University project (BE-GY 6353): a webcam tracks a right hand with MediaPipe and the
Pollen Robotics AmazingHand copies the bending of each finger in real time.

- Plan, checkpoints, results, prompt log, AI mistakes log: [TASK_HAND_MIMIC.md](TASK_HAND_MIMIC.md)
- Hand settings (servo IDs, MiddlePos, safe angles): [AmazingHand_Setting.pdf](AmazingHand_Setting.pdf)
- Lecture notes: [PROJECT_NOTES.md](PROJECT_NOTES.md)
- Our code: [hand_mimic/](hand_mimic/) (`hand_driver.py` is the only code that writes to the servos)

## Setup

```bash
# 1. Pollen's official repo goes next to hand_mimic/ (not part of this repo)
git clone https://github.com/pollen-robotics/AmazingHand.git

# 2. Python 3.12 conda env
conda create -n amazinghand python=3.12
hand_mimic/run.sh -m pip install -r hand_mimic/requirements.txt
```

Always run scripts with `hand_mimic/run.sh <script>`: it starts the env's python with no conda
process in between. Do **not** use `conda run`: it gives Python no keyboard input (the "press Enter
before the first move" prompt fails), and on Ctrl+C conda exits first (`CondaError: KeyboardInterrupt`)
while the safe stop is still running.

## Tests (in order)

| Script | Hardware | What it checks |
|---|---|---|
| `hand_mimic/tools/check_env.py` | none | package versions, MediaPipe API |
| `hand_mimic/tools/check_camera.py` | webcam | one frame (needs camera permission for the terminal) |
| `hand_mimic/tools/find_port.py` | USB | finds the hand's serial port |
| `hand_mimic/tools/read_positions.py` | hand, read only | 8 servo positions relative to MiddlePos, voltage |
| `hand_mimic/tools/test_clamp.py` | none | driver clamping and safe stop with a fake controller |
| `hand_mimic/tools/test_driver.py` | hand **moves** | poses, read-back error, single fingers, `--ctrlc` safe stop |

Power: **5 V only**. If a servo buzzes or gets warm, unplug the 5 V supply.

## Live Hand Mimic

Run `python hand_mimic/camera_hand.py --port COM4` with the existing open-hand and fist calibration.
Hold your right hand open and still until sideways tracking is ready. Bend your fingers or move
them sideways at the knuckle. Each robot finger follows its matching finger. The camera view shows
the sideways change in degrees. Press N to set a new neutral pose, or Q or Esc to exit.
Use `--dry-run` to view the targets without moving the hand or `--curl-only` for curl tracking alone.

## Angle Control UI

Run `python hand_mimic/control_ui_angles.py --port COM4` in the project’s Python environment.
Enter a speed from 1 to 4, check the fingers you want to move, and enter a curl angle from
−35° (open) to 90° (closed). Click Go or press Enter to move the checked fingers.
The pose buttons and live angle plots are also available. Use `--dry-run` to practice with
simulated servos. Press Q or Esc or close the window to open the hand and release torque.
Speed comparison opens the hand, then runs a close/open trial at each speed from 1 to 4 for all
checked fingers together. The plots and CSV identify each finger separately.
Click **Save PNG + CSV** to export the current plots and session data to a folder you choose.

Click **Index / middle angle test** to run all 24 trials and **Save PNG + CSV** to export the plots and data.
[COM4 hardware results](hand_mimic/results/angle_test_com4/) include both December 11 runs.
