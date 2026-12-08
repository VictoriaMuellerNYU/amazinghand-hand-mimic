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

## Simon Says

Use the existing webcam calibration, or record your open hand and fist with `tracker.py` first.
Run `python hand_mimic/simon_says.py` with the project’s Python environment for screen-only play.
Add `--live --port COM4` to show the sequence with the robot on Windows, using your hand’s actual port.

Press Space, watch the rock, paper, and scissors cues, then lower your hand briefly when prompted.
Repeat the sequence with your right hand and hold each gesture until it registers. After a correct
round, Space starts the next round with one added cue. Press Q or Esc to exit.

## Hand Exercise Coach

With the same open-hand and fist webcam calibration, run
`python hand_mimic/exercise_coach.py` for five guided open–curl–reopen repetitions.
Hold each pose until the prompt changes. The webcam view shows live curl bars and the previous
repetition’s curl change for each finger on the calibrated 0–1 scale.
Use `--reps` to change the set size or `--live --port COM4` for robot demonstrations.
Press E to cycle between full-hand curls, isolated index curls, isolated thumb curls, and scissors.
Switching exercises starts a new set. Use `--exercise index`, `--exercise thumb`, or
`--exercise scissors` to start with a specific movement. Press Space after completing a set to
repeat it. Press Q or Esc to quit.

## Prosthetic Grasp Bench Test

Run `python hand_mimic/grasp_test.py --live --port COM4 --object "foam ball"` to compare two
thumb curl settings while keeping the other finger targets fixed. Keep the hand fixed over a tray,
start each trial from the same supported object placement, and record held, slipped, or missed
after the hand releases. The CSV in `hand_mimic/logs/` contains operator scores and commanded
curl settings. Run without `--live` to preview the trial order without moving the hand.
