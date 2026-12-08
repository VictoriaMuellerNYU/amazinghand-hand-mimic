# Task: Webcam Hand Mimic for the AmazingHand

**Goal:** A webcam tracks my right hand and the AmazingHand copies the bending of each finger (thumb, index, middle, ring) in real time, safely, with numbers that prove it works.

**Pipeline:** webcam → MediaPipe (21 landmarks) → curl per finger (0 = open, 1 = closed) → smoothing → servo angles (θ1, θ2) → rustypot → serial bus → servos

**How to use this file:** work through the checkpoints in order. A checkpoint is done only when every test in it passes on the real hardware and the measured numbers are written into the "Result" line. Do not start the next checkpoint before that. Log prompts and AI mistakes at the bottom as you go (they are needed for the paper).

---

## Ground rules (apply to every checkpoint)

**Hardware settings** (from `AmazingHand_Setting.pdf`, see also `PROJECT_NOTES.md`):
- Right hand. 8 Feetech SCS0009 servos, one serial bus, **1,000,000 baud**, library `rustypot` (`from rustypot import Scs0009PyController`)
- Servo IDs: index **1, 2** · middle **3, 4** · ring **5, 6** · thumb **7, 8**
- `MiddlePos = [-4, 4, -12, 12, 0, -6, -8, 4]` (degrees, ID 1→8). Goal sent to servo k = `np.deg2rad(MiddlePos[k-1] + angle)`
- Per finger: open **(θ1, θ2) = (−35, 35)**, closed **(90, −90)**. **Every angle must stay between −90 and 90**
- Speed: **3** for all new code until it works (demo max is 7)
- Serial port: find it on this Mac (`/dev/tty.usbmodem…` or `/dev/cu.usbmodem…`); never copy one from the demo
- Power: **5 V only**. If a servo buzzes or gets warm, unplug the 5 V supply

**Safety rules for the code:**
- The first time new code moves the hand: print the 8 target angles and **wait for Enter**
- On **Ctrl+C, `q`, or any error: open the hand slowly (speed 3), then exit**
- Clamp every angle to [−90, 90] in one place (the driver), never rely on callers
- One feature per step. Don't touch the files in `AmazingHand/` (the official repo); write our own code in `hand_mimic/`

**Software setup:**
- Use the conda env **`amazinghand`** (Python 3.12; already has `rustypot` and `numpy`). Run everything with `conda run -n amazinghand python …` or after `conda activate amazinghand`. Do **not** use the project's `.venv` (Python 3.15, MediaPipe has no wheels for it)
- Pollen's own tracking demo (`AmazingHand/Demo`) needs Rust, dora-rs, uv and a MuJoCo IK node; none are installed. We build a simpler **standalone Python** version, but may borrow ideas from `AmazingHand/Demo/HandTracking/HandTracking/main.py` (it uses MediaPipe *world* landmarks, which are in metres and don't depend on distance to the camera)
- MediaPipe API: newer versions may no longer ship the legacy `mp.solutions.hands` API. Check what the installed version supports; either pin a version that has it or use the Tasks `HandLandmarker` API

**Planned files:**
```
hand_mimic/
  hand_driver.py      # the ONLY code that talks to the servos (clamping, safe stop, read-back)
  tracker.py          # webcam + MediaPipe + curl computation + smoothing (no robot)
  camera_hand.py      # main program: tracker → driver
  calibration.json    # open-hand and fist distances per finger
  tools/              # small test scripts, one per checkpoint test
  logs/               # CSV logs from test runs
  README.md           # how to install and run
```

---

## Checkpoint 0: Environment

Build: install the missing packages into the conda env `amazinghand` (`mediapipe`, `opencv-python`, `matplotlib`; `rustypot` and `numpy` are already there) with `conda run -n amazinghand python -m pip install …`, and write `hand_mimic/requirements.txt` with the exact versions.

Tests:
- [x] `tools/check_env.py` imports all packages and prints their versions
- [x] Opens the webcam and shows one frame (camera permission granted to the terminal/app)

Result: Python 3.12.16 (arm64) · mediapipe 1.3.0 · rustypot 1.16.0 · camera works: yes (1280x720, mean brightness 139/255, open + 10 frames in 1.91 s, run from Terminal on 2026-12-06). Also numpy 2.5.5, OpenCV 5.1.0, matplotlib 3.11.2.
Notes: mediapipe 1.3.0 has **no** legacy `mp.solutions.hands`; only the Tasks `HandLandmarker` API exists, so checkpoint 3 uses it (needs the `hand_landmarker.task` model file). mediapipe pulls in `opencv-contrib-python`; it and `opencv-python` both ship `cv2`, so both are pinned to the same version in `requirements.txt`. The camera only works from an app with macOS camera permission (Terminal yes; the Claude app's shell no: "not authorized to capture video").

---

## Checkpoint 1: Talk to the hand without moving it

Build: `tools/find_port.py` lists serial ports; `tools/read_positions.py` connects and reads the **present position** of all 8 servos (read only, no goal positions written).

Tests:
- [x] The port is found automatically (or listed) and is not hard-coded from the demo
- [x] All 8 servos answer; positions are printed in degrees **relative to MiddlePos** (so an open hand reads about −35/35 per finger) — 8/8 answer; index/middle/ring were open and read ≈ −35/35; thumb was physically folded and read ≈ 90/−90 (= closed), so the sign convention matches for all 4 fingers
- [x] With the 5 V supply unplugged, the script prints a clear error instead of crashing or hanging

Result: port `/dev/cu.usbmodem5AB01810441` (auto-found, the only `usbmodem` port) · 8/8 servos answered: yes (3 rounds) · open-hand readings (rel. to MiddlePos, θ1/θ2): index −34.4/35.0 · middle −35.5/34.3 · ring −34.6/35.3 · thumb **90.6/−90.7** · repeat spread over 3 rounds ≤ 0.3° · supply 5.0–5.1 V on every servo · 16 reads (position + voltage) per round in 7–9 ms (≈ 0.4 ms per read) · 5 V unplugged: 8× `NO ANSWER (RuntimeError: Parsing error)`, `0/8 servos answered`, exit 1, round 28 ms, no traceback, no hang.
Thumb check: the thumb was physically folded into the palm during the read (confirmed by me), and it read 90.6/−90.7 ≈ closed (90, −90). So all 4 fingers follow the same convention (open −35/35, closed 90/−90) and the readings match the real pose within 0.7° (index/middle/ring) and 0.7° (thumb).

---

## Checkpoint 2: Hand driver, robot only (no camera)

Build: `hand_driver.py` with
- `set_finger(finger, theta1, theta2, speed)`: clamps to [−90, 90], adds MiddlePos, writes speed and goal position
- `set_curl(finger, curl, speed)`: `bend = −35 + 125 × curl`, `θ1 = bend`, `θ2 = −bend` (curl clamped to [0, 1])
- `open_hand(speed=3)`, `read_angles()` (read-back, relative to MiddlePos), `safe_stop()` (open slowly, then disable/hold)
- A context manager / signal handler so Ctrl+C and exceptions always call `safe_stop()`
- First move of a session: print the 8 target angles and wait for Enter

`tools/test_driver.py` runs: open → close → open, then each finger alone (close, open) at speed 3.

Tests:
- [x] Open, closed, and half (curl 0.5 → θ = 27.5, −27.5) look right; no buzzing — confirmed by eye (user: "looked right", no buzzing or heat reported); read-back half pose 26.6–27.5° / −26.6 to −28.0° (target ±27.5)
- [x] Each finger moves **alone**; no other finger moves — non-commanded servos moved max **0.3°** over all 8 single-finger steps (limit 2°)
- [x] Read-back angle is within **±5°** of the target for every servo after the move settles (tune the tolerance if needed and write down why) — max |error| **2.8°** over 12 steps (servo 1, index θ1, at closed: 87.2 vs 90); all others ≤ 1.2°; settle 0.42–0.82 s at speed 3. Tolerance kept at 5°
- [x] Asking for θ = 120 is clamped to 90 (unit test, no hardware needed) — `tools/test_clamp.py` with a fake controller: 17/17 pass (θ 120 → 90 sent as raw 86° = MiddlePos −4 + 90; curl 0.5 → 27.5/−27.5; curl 1.5 → 90/−90; speed 0 → 1, 10 → 7; NaN refused; Enter asked once; torque on without jump; error and Ctrl+C → open at speed 3 then torque off)
- [x] Ctrl+C in the middle of closing → the hand opens slowly and the script exits — hand part OK: Ctrl+C at 0.47 s into the close (angles ≈ +35/−37, i.e. about halfway from −35 to 90) → open in 0.52 s, torque 0 on all 8, 1.8° from open. But with `conda run` the shell prompt came back before the stop finished (`CondaError: KeyboardInterrupt`); fixed with `hand_mimic/run.sh`. Re-run with run.sh: Ctrl+C at **0.25 s** into the close (angles ≈ −4/+4, about 25 % of the way) → open in 0.29 s, torque 0 on 8/8, 2.8° from open, no CondaError, prompt only after the stop finished

Result: max read-back error 2.8° (12 steps, speed 3; single-finger crosstalk ≤ 0.3°) · Ctrl+C safe stop works: hand yes (0.47 s into close → open in 0.52 s, torque off); clean exit with run.sh: yes (Ctrl+C 0.25 s into close → open in 0.29 s). Torque-off value 0 verified by read-back (8/8 = 0).

---

## Checkpoint 3: Camera tracking only (no robot)

Build: `tracker.py`, which opens the webcam, runs MediaPipe Hands, keeps **only my right hand**, draws the 21 landmarks, and shows FPS.

Watch out: if the image is mirrored for a selfie view, MediaPipe's Left/Right label may flip. Check that the label is correct **with my real right hand**.

Tests:
- [x] Right hand detected and drawn; left hand ignored — `tools/test_tracker.py`, 10 s per phase: right hand picked in **100 %** of 277 frames; left hand alone → right picked in **0 %** of 278 frames (seen as Left in 100 %, grey box only)
- [x] FPS shown on screen; **≥ 20 FPS** on this Mac — **27.7 FPS** mean over 10 s with the right hand in view (frame gap SD 1.0 ms, max 43.5 ms); 30.0 FPS with no hand
- [x] No hand in view → no crash; the state says "no hand" — "no hand" in **100 %** of 300 frames

Result: FPS 27.7 (mean over 10 s, right hand in view, 640x480, MediaPipe 23.3 ms/frame) · right/left correct: yes, with labels swapped (see below).
Notes:
- **Handedness:** mediapipe 1.3.0 Tasks API on the mirrored (selfie) frame labels hands the wrong way round on this Mac (user's left hand, palm to camera, labelled "Right 0.96"), so `tracker.py` swaps labels by default. Labels come from how the hand looks, so the **palm must face the camera** (the back of the hand will probably flip the label again).
- **FPS fix:** first runs gave 15.0 FPS with a hand (30.0 without): MediaPipe 26.5 ms + drawing/imshow 15.4 ms > 33 ms camera period, so every 2nd frame was missed. `tools/diag_fps.py` (hand in view): 1280x720 unthreaded 15.0 · 1280x720 + capture thread 25.6 · **640x480 + capture thread 27.7 (chosen)**. A background thread grabs frames and the loop always takes the newest one (read wait 24 ms → 0 ms).

---

## Checkpoint 4: Finger curl and calibration (no robot)

Build: in `tracker.py`, a curl per finger from 0 to 1.
- Distance base→tip: index 5→8, middle 9→12, ring 13→16, thumb **2→4**
- **Normalize so that distance to the camera doesn't matter**: divide by a palm size (e.g. wrist 0 → middle MCP 9), or use world landmarks
- Calibration keys: `o` = record open hand, `f` = record fist (average over ~1 s), saved to `calibration.json` and loaded on start. The thumb gets its own two ends
- Show a bar per finger with the curl value on the window

Tests:
- [x] Open hand → every curl **< 0.1**; fist → every curl **> 0.9** — confirmation run: open max **0.01** (thumb), fist min **1.00**
- [x] Bend only the index → index **> 0.7**, the others **< 0.2** (repeat for each finger) — bent finger 1.00 / 1.00 / 1.00 / 1.00 (index / middle / ring / thumb); worst other finger 0.03 / 0.00 / 0.00 / **0.16** (ring while folding the thumb)
- [x] Step back 50 cm → open-hand curls change by **< 0.1** — max change **0.08** (thumb)
- [x] Hand held still for 5 s → raw jitter σ per finger written down (this is the "before" number for checkpoint 5) — σ (curl units, unclipped) index **0.006**, middle **0.007**, ring **0.011**, thumb **0.007** (× 125°/curl ≈ 0.8°, 0.9°, 1.4°, 0.9° of robot angle)

Result: open ≤ 0.01 · fist ≥ 1.00 · single-finger crosstalk ≤ 0.16 · distance change ≤ 0.08 · raw jitter σ 0.006–0.011 (confirmation run `logs/test_curl_*` with `--skip-calib`, 2026-12-06; 81–137 frames per phase, right hand in 100 % of frames).
Method (chosen from run 1, confirmed on a fresh run 2): index/middle/ring = 2D image distance base→tip divided by palm size (wrist 0 → middle base 9); thumb = **thumb tip 4 → little-finger base 17** in MediaPipe world landmarks (metres). Calibration (open → fist): index 0.857→0.405, middle 0.961→0.455, ring 0.912→0.476 (× palm); thumb 0.115→0.065 m.
Why not the spec's options alone:
- thumb 2→4 barely changes (0.063 m open vs 0.065 m fist): its curl read 0.93–0.99 with an open hand, so it is unusable; 4→17 (thumb tip to little-finger base) measures the thumb folding into the palm, like the robot's thumb.
- world landmarks under-read a single bent finger (index 0.37/0.42, middle 0.44/0.47, ring 0.62/0.46 in runs 1/2, vs 1.00 with the image method) while a full fist read 0.97–1.00.
- img thumb_alt failed the step-back test in run 1 (0.12) and only just passed in run 2 (0.09); world thumb_alt gave 0.08 in both runs.
- Limitation: the palm must face the camera (also needed for left/right labels).

---

## Checkpoint 5: Smoothing (no robot)

Build: a filter on the curl. Start with a **3-frame moving average**; add a **One-Euro filter** as an option (`--filter avg|euro|none`).

Note: an N-frame average delays the robot by about (N − 1)/2 frames.

Tests:
- [x] Hand still for 5 s: jitter σ per finger for `none`, `avg`, `euro` written down — `tools/test_smoothing.py`, all 3 filters on the same 138 frames. σ (curl; robot °) index / middle / ring / thumb: none 0.0091 / 0.0098 / 0.0076 / 0.0076 (1.13 / 1.23 / 0.95 / 0.95°) · avg 0.0078 / 0.0086 / 0.0062 / 0.0066 (0.98 / 1.08 / 0.78 / 0.82°) · euro 0.0067 / 0.0074 / 0.0049 / 0.0055 (0.83 / 0.93 / 0.61 / 0.69°)
- [x] Quick fist-open: the smoothed curl still reaches < 0.1 and > 0.9 (no flattening) — 10 s at ~2 moves/s (276 frames): every filter and finger reached 0.00 and 1.00. Extra delay at the 0.5 crossing vs raw: avg 33–37 ms (≈ 1 frame, as (N − 1)/2 predicts), euro 10–12 ms

Result: mean σ none 0.0085 · avg 0.0073 (−14 %) · euro 0.0061 (−28 %) · chosen filter **euro** (One-Euro, min_cutoff 1.0 Hz, beta 3.0; now the default in `tracker.py`): lowest jitter and only ≈ 10 ms extra delay, vs ≈ 36 ms for avg.
Notes: the real reduction is much smaller than on the synthetic signal (`tools/test_filters.py`: euro 0.0074 → 0.0024, 3×), most likely because a "still" hand drifts slowly and the filters only remove fast noise. Raw jitter is already ≈ 1° of robot angle, below the 2° change threshold planned for checkpoint 6, so smoothing is a small improvement, not a necessity. Parameters were picked by a sweep on synthetic data (`test_filters.py --sweep`), not tuned on the camera data.

---

## Checkpoint 6: Camera drives the robot

Build: `camera_hand.py`, which connects the tracker to the driver.
- `--dry-run` first: prints the 8 target angles per frame, sends nothing
- Live: speed 3, sends commands at most at camera rate; skips a finger if its angle changed by < 2° (fewer bus writes)
- **Hand lost for > 0.5 s → hold the last pose** (or open slowly; pick one and write it down)
- `q` or Ctrl+C → open hand slowly, then exit
- Window shows: video, landmarks, FPS, curl bars, target angles, "robot connected / dry run"

Tests:
- [ ] Dry run: angles stay within [−90, 90] and match the table (open −35/35, half 27.5/−27.5, closed 90/−90)
- [ ] Open hand → robot open; fist → robot closed
- [ ] One finger bent → only that robot finger bends (each of the 4 fingers)
- [ ] Hand leaves the view → the chosen behaviour happens, no jerk
- [ ] `q` and Ctrl+C → hand opens, program exits
- [ ] Runs 5 minutes without errors; no servo gets warm

Result: all poses copied: yes/no · loop FPS with robot ___

---

## Checkpoint 7: Measure it (numbers for the paper)

Build: CSV logging in `camera_hand.py` (`--log logs/run_X.csv`): timestamp, raw curl, smoothed curl, target angles, read-back angles (at a rate that doesn't slow the loop), FPS. Plus `tools/plot_run.py` that makes a plot.

Measurements, **3+ trials each, report mean ± SD**:
- [ ] **FPS** of the full loop
- [ ] **Delay hand → robot**: film my hand and the robot in the same shot (phone slow-motion if possible), count frames from my finger starting to move to the robot finger starting to move. Also log the software part (frame capture → command sent)
- [ ] **Tracking accuracy**: for open / half / fist, the commanded vs read-back angle (error in degrees)
- [ ] **Jitter** σ of the robot targets while my hand is still
- [ ] One plot: my curl vs. robot angle over time for one finger

| Measure | Trial 1 | Trial 2 | Trial 3 | Mean ± SD |
|---|---|---|---|---|
| Loop FPS | | | | |
| Delay hand → robot (ms) | | | | |
| Software delay (ms) | | | | |
| Angle error, open (°) | | | | |
| Angle error, fist (°) | | | | |
| Jitter σ, still (°) | | | | |

---

## Stretch goals (only after checkpoint 7)

- Sideways tilt (abduction): spread between fingers → shift θ1 and θ2 the same way (demo extremes (−10, 80) and (−80, 10))
- Record and replay a gesture sequence
- Required by the course anyway: each finger alone at **slow (speed 3)** and **fast (speed 7)**, closing time measured from video
- Then: the clinical feature (mirror mode, counting, rock paper scissors, grasp and hold, or grip macros)

---

## Prompt log

| # | Prompt (short) | What the AI produced | What I changed / kept |
|---|---|---|---|
| 1 | Checkpoint 0: read spec/settings/notes/demo; install mediapipe, opencv-python, matplotlib into conda env `amazinghand`; write `requirements.txt`, `tools/check_env.py`, `tools/check_camera.py` | Installed packages; env check prints versions and which MediaPipe API exists (legacy: no, Tasks: yes); camera test grabs 10 frames, saves `logs/camera_check.jpg`, shows it 3 s | Kept all. I ran the camera test in Terminal because the AI's shell has no camera permission |
| 2 | Checkpoint 1: `tools/find_port.py` + `tools/read_positions.py`, read only, port not copied from the demo | `hand_config.py` (IDs, MiddlePos, port search), port finder, 8-servo position + voltage reader with 0.1 s timeout and per-servo error handling | Kept all. AI flagged that the thumb read closed (90.6/−90.7) while the other fingers read open; I confirmed the thumb was really folded, so no sign problem |
| 3 | Checkpoint 2: `hand_driver.py` (clamp, set_finger/set_curl, read-back, safe stop with torque off, Enter before first move) + `tools/test_clamp.py` + `tools/test_driver.py` | Driver, 17 fake-servo unit tests, hardware test with read-back per step and Ctrl+C mode; later `hand_mimic/run.sh` launcher | Chose torque OFF after safe stop. Caught two launcher problems (no stdin with `conda run`; conda exits before the safe stop finishes) and switched to `run.sh` |
| 4 | Checkpoint 3: `tracker.py` with MediaPipe Tasks HandLandmarker (model downloaded with OK, md5 checked), right hand only, FPS on screen; `tools/test_tracker.py` | Tracker, 3-phase test (right / left / none), then `tools/diag_fps.py` and a threaded 640x480 capture to fix 15 FPS | I caught the swapped Left/Right labels from the live view (screenshot); AI had trusted its first test table. Kept the FPS fix chosen from the diagnostic numbers |
| 5 | Checkpoint 4: curl per finger (5→8, 9→12, 13→16, thumb 2→4) normalized for distance, calibration keys o/f to `calibration.json`, bars; `tools/test_curl.py` | Curl + calibration in `tracker.py` with two methods (world, image/palm) and an extra thumb measure 4→17; 12 synthetic unit tests (`test_curl_math.py`); guided 10-phase camera test scoring every combination | Kept the data-driven choice (image method for fingers, world 4→17 for the thumb); insisted on a second fresh run to confirm instead of trusting the run it was chosen on |
| 6 | Checkpoint 5: 3-frame moving average + One-Euro filter (`--filter avg|euro|none`), jitter σ and fast fist-open test | `CurlFilter` in `tracker.py` (filter before clipping, reset when the hand is lost), synthetic test + parameter sweep (`test_filters.py`, 7/7), camera test running all 3 filters on the same frames (`test_smoothing.py`) | Kept One-Euro (min_cutoff 1.0, beta 3.0) as default; noted that real jitter dropped only 28 %, not the 3× of the synthetic test |

## AI mistakes log (for the paper's Discussion)

| Checkpoint | What the AI claimed or did | How we caught it (which number) | Fix |
|---|---|---|---|
| 1 | Predicted that with the 5 V supply unplugged each read would time out (0.1 s each, "round time around 1 s") | Real run: round time 28 ms; the board answered at once with garbage, so rustypot raised `Parsing error`, not a timeout | No code change needed (each read is still caught and reported as NO ANSWER); lesson: don't predict the failure mode, measure it |
| 2 | Told the user to run the interactive hardware test with plain `conda run -n amazinghand python …`; the AI's own smoke test fed input through a fake `input_fn`, so it never exercised real stdin | First real run: `EOFError: EOF when reading a line` at "Press Enter". Diagnostic: `echo hello \| conda run … input()` → no input; with `--no-capture-output` → `got: 'hello'`. Safety held: torque never turned on, 0 goal writes, hand did not move | All commands now use `conda run --no-capture-output` (also shows output live, needed for "PRESS Ctrl+C NOW"); the driver turns EOF into a clear "hand was NOT moved" error |
| 2 | Kept `conda run` (from the spec) as the launcher for scripts that move the robot | User's Ctrl+C test printed `CondaError: KeyboardInterrupt` and the shell prompt appeared *before* "safe stop: hand open". Diagnostic (SIGINT to the process group, 1.5 s fake stop): `conda run` exits 0.31 s after Ctrl+C and orphans Python; direct python exits after 1.51 s, when the stop is done | `hand_mimic/run.sh` execs the env's python (no conda process in between): exits after 1.51 s, stdin works; all docs switched to it |
| 3 | Assumed (from the legacy `mp.solutions.hands` docs) that MediaPipe labels Left/Right correctly on a mirrored selfie image, and at first pushed back on the user's report using the first test_tracker table | User's screenshot of the live tracker: left hand, palm to camera, thumb on the right of the mirrored view, labelled `Right 0.96`. The user's direct observation beat the AI's table | Labels swapped by default in `tracker.py` (`--no-swap` to test); confirmed by re-run: right hand 100 %, left hand 0 % picked |
| 3 | Wrote the FPS diagnostic (`diag_fps.py`) with only a right% column | Run showed right% = 0 in 4 of 5 settings; without Left%/none% it could not tell "no hand" from "hand seen as Left" (only the MediaPipe time hinted at it) | Added Left% and none% columns; the labelled `test_tracker.py` run decided it (right 100 %, left 0 %) |
| 4 | Made MediaPipe *world* landmarks the default curl method, claiming they are best because they "don't depend on distance to the camera" (true: step-back change ≤ 0.09) | test_curl run 1: world read a single bent finger as only 0.37 (index), 0.44 (middle), 0.62 (ring) while the image method read 1.00; spec's thumb 2→4 open 0.063 m vs fist 0.065 m | Per-finger choice: image method for index/middle/ring, world 4→17 for the thumb; chosen on run 1, confirmed on a fresh run 2 |
