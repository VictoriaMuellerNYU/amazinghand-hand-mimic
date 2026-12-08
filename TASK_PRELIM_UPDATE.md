# Task: Preliminary update (due Thursday 2026-12-10)

**Goal:** a ~2-page preliminary update for the class with text, figures and numbers that show:
1. **Robot control works:** one finger moving at different speeds (required by the professor, with a plot), plus a small control UI where we pick a hand pose or move single fingers and see the live angle plot next to it.
2. **Camera tracking works:** MediaPipe finds the hand and turns it into 4 finger-curl values over time.

**Deliverables** (all in the repo):
- `hand_mimic/logs/figures/speed_<finger>.png`: read-back angle vs. time at speeds 1, 3, 5, 7 (required plot)
- `hand_mimic/logs/figures/ui_<...>.png`: screenshot of the control UI (pose buttons + live plot)
- `hand_mimic/logs/figures/curls_over_time.png` (+ one camera frame with landmarks drawn, for context)
- `UPDATE_PRELIMINARY.md`: the drafted 2-page update with these figures and the measured numbers

**How to use this file:** same rules as `TASK_HAND_MIMIC.md` and `TASK_RPS.md`. Checkpoints in order, one at a time. A checkpoint is done only when its tests pass on the real hardware and the numbers are in its "Result" line. Log prompts and AI mistakes at the bottom.

**If time runs out before Thursday:** U0 (the required plot), U2 (tracking) and U3 (report) are enough. The UI (U1) is the nice-to-have.

---

## Ground rules (apply to every checkpoint)

Everything from `TASK_HAND_MIMIC.md` → "Ground rules" still applies. In short:
- Conda env `amazinghand`, **always launch with `hand_mimic/run.sh <script>`**, never `conda run`
- **`hand_driver.py` stays the ONLY code that writes to the servos.** Everything else goes through `HandDriver`
- First move of a session: print the 8 target angles, wait for Enter (the driver does this)
- `q`, Esc, closing the window, Ctrl+C or any error → open the hand slowly (speed 3), torque off, exit (the driver's `safe_stop`)
- Angles clamped to [−90, 90]; speed clamped to [1, 7] (0 = full speed on SCS servos, never sent)
- 5 V only. Buzzing or heat → unplug 5 V
- Reuse, don't copy: `HandDriver`, `curl_to_angles` (`hand_driver.py`), `OPEN`/`CLOSED`/`FINGERS` (`hand_config.py`), `POSES`/`PoseMover` (`rps_poses.py`), `HandTracker`/`Calibration`/`CurlFilter`/`draw`/`draw_curls` (`tracker.py`), `FakeController` (`tools/test_clamp.py`) for anything that must run without hardware. Use the existing `calibration.json`
- Don't change the behaviour of `camera_hand.py` or the RPS game
- Camera scripts must be run by me in Terminal (the AI's shell has no camera permission)

**Speeds:** speeds 1, 3, 5, 7 are compared. Speed 7 was cleared in RPS checkpoint 2 for the RPS poses (no buzzing, no heat). For a **single** finger it is new, so the first speed-7 move of each finger is watched by me before the full test runs. Multi-finger poses at speed > 3 must go through `PoseMover` (it staggers index/middle/ring by 100 ms, otherwise the thumb hits the index on paper→rock).

**New hand poses** (anything not in `rps_poses.POSES`): the first move goes at speed 3, and I check for finger collisions by eye before it may run faster.

**Planned files:**
```
hand_mimic/
  motion_log.py               # PURE-ish: record read-back of one finger after a command -> samples; move metrics
  control_ui.py               # matplotlib window: pose / finger / speed buttons + live angle plot
  tools/test_motion_log.py    # unit tests with FakeController (no hardware)
  tools/speed_test.py         # U0: scripted speed comparison, CSV log
  tools/plot_speed.py         # U0: CSV -> speed figure + metrics table
  tools/record_curls.py       # U2: camera + landmarks, record curls to CSV
  tools/plot_curls.py         # U2: CSV -> curls-over-time figure
  logs/figures/               # every PNG used in the update
UPDATE_PRELIMINARY.md         # U3
```

---

## Checkpoint U0: One finger at different speeds (the required plot)

**Build:**
- `motion_log.py`: `record_move(hand, finger, target_curl, speed, duration_s)` sends one command through `HandDriver.set_finger`/`set_curl`, then reads back **only that finger's 2 servos** as fast as possible (≈ 0.5 ms per read, see TASK_HAND_MIMIC checkpoint 1) until settled or `duration_s`. Returns samples `(t_ms since command, θ1, θ2)`. Plus `metrics(samples, start, target)`: move time 10 %→90 %, time to settle within 5°, peak angular speed (°/s), final error (°). No plotting in here
- `tools/test_motion_log.py`: FakeController-based tests (metrics on a synthetic ramp, nothing written to servos other than the commanded finger, angles clamped)
- `tools/speed_test.py --finger index` (default index, any of the 4 allowed): for speed in 1, 3, 5, 7, **3 trials each**: open → closed (logged), pause, closed → open (logged). Start every trial from a settled open pose. CSV in `logs/speed_test_<finger>_<time>.csv`: speed, trial, direction, t_ms, θ1, θ2, target θ1, θ2. Before the first speed-7 move: print "speed 7 next, watch the finger", wait for Enter
- `tools/plot_speed.py <csv>`: one figure, θ1 vs. time, one colour per speed (mean of 3 trials as line, individual trials faint), closing and opening as two panels; dashed line for the target. Prints the metrics table (mean ± SD per speed) and saves `logs/figures/speed_<finger>.png` (300 dpi, readable at half-page width)

**Tests:**
- [ ] `test_motion_log.py` all pass (no hardware)
- [ ] Hardware run on the index finger: 4 speeds × 3 trials × 2 directions logged, no buzzing / heat, other fingers moved < 2°
- [ ] Move time decreases monotonically with speed (1 slowest, 7 fastest); SD per speed small vs. the differences
- [ ] Final error ≤ 5° at every speed
- [ ] Figure readable when printed at half-page width

| Speed | Close 10→90 % (ms) | Open 10→90 % (ms) | Peak speed (°/s) | Final error (°) |
|---|---|---|---|---|
| 1 | | | | |
| 3 | | | | |
| 5 | | | | |
| 7 | | | | |

Result: ___

---

## Checkpoint U1: Control UI with live plot

**Build:** `control_ui.py`, one matplotlib window (no new dependency):
- Left: buttons for poses: **open, half (curl 0.5), fist, rock, paper, scissors** (from `rps_poses.POSES`), plus a radio for **finger** (index / middle / ring / thumb) with **close / open** buttons for that finger alone, and a radio for **speed** (1 / 3 / 5 / 7)
- Right: live plot of the selected finger's read-back θ1 and θ2 vs. time (last ~5 s, scrolling), the target as a dashed line, and the current pose name, speed and max read-back error as text
- A **"Speed comparison"** button: runs the U0 sequence for the selected finger (via `motion_log.py`) and overlays the 4 speeds in the plot
- A **"Save figure"** button → `logs/figures/ui_<time>.png`
- `--dry-run`: uses `FakeController` (simple first-order motion model so the plot moves), so the UI can be developed and screenshotted without the hand
- Servo reads happen in a matplotlib timer callback (≈ 50 Hz), not in a second thread (the serial controller is not shared between threads). While a command runs, the buttons are disabled
- Startup: the driver's Enter prompt in the terminal before the window opens (first move = open, speed 3). Closing the window, `q` or Ctrl+C → `safe_stop`

**Tests:**
- [ ] `--dry-run` opens, every button works, Save figure writes a PNG (AI can check this itself, headless with the Agg backend)
- [ ] On the hand: every pose and every single-finger move reached with read-back error ≤ 5°
- [ ] Rock ↔ paper ↔ scissors at speed 7 through `PoseMover`: no collision
- [ ] Live plot keeps ≥ 30 updates/s while the hand moves
- [ ] Closing the window mid-move → hand opens slowly, torque off (read back)

Result: ___

---

## Checkpoint U2: Camera tracking with landmarks and curls over time

**Build:** `tools/record_curls.py` (no robot):
- Camera window with the 21 landmarks drawn (`tracker.draw`) and the finger curl bars (`draw_curls`), FPS on screen
- `s` saves the current frame to `logs/figures/landmarks_<time>.png`
- `r` starts a guided 20 s recording with on-screen prompts: open hand → fist → open → index only → middle only → ring only → thumb only → open. Logs t, raw curl and filtered curl (One-Euro, the default) for index, middle, ring, thumb to `logs/record_curls_<time>.csv`, with the current prompt as a column
- `tools/plot_curls.py <csv>`: 4 stacked subplots (one per finger), filtered curl as line, raw faint, prompt phases shaded and labelled. Saves `logs/figures/curls_over_time.png`

**Tests (I run them in Terminal, the AI tells me exactly what to do):**
- [ ] FPS ≥ 25 with landmarks drawn
- [ ] Open phases: curl ≤ 0.1 · fist: curl ≥ 0.9 for every finger
- [ ] Single-finger phases: the moving finger reaches ≥ 0.8, the others stay ≤ 0.2 (crosstalk)
- [ ] Figure readable at half-page width; one landmark screenshot saved

Result: ___

---

## Checkpoint U3: Draft the 2-page update

**Build:** `UPDATE_PRELIMINARY.md`, at most ~2 pages when exported:
1. **Goal and setup** (3–4 sentences): webcam → MediaPipe → finger curls → One-Euro filter → AmazingHand (8 SCS0009 servos, 4 fingers); photo of the setup if I provide one
2. **Robot control:** speed figure (U0) + metrics table; UI screenshot (U1) with one sentence on what it does
3. **Hand tracking:** landmark screenshot + curls-over-time figure (U2); numbers: FPS, open/fist values, crosstalk
4. **Status:** what already works (mimic loop, RPS checkpoints 0–3 with their numbers from `TASK_RPS.md`), what is open (TASK_HAND_MIMIC checkpoint 7, RPS checkpoints 4–6)
5. **Next steps / problems** (short list)
- Every number must come from a log or a Result line in the task files. Cite the log file in a comment if unsure. No invented numbers
- Figures referenced with relative paths so it renders on GitHub; mention which video I should show (see below)

**Video (I record, the AI only reminds me):** a phone video of the hand next to the laptop screen showing the UI while I press poses and run the speed comparison, and a short clip of the camera window with landmarks. Note the file names in `UPDATE_PRELIMINARY.md`.

**Tests:**
- [ ] Every number in the update matches its source (AI lists the source for each)
- [ ] All figure links render
- [ ] Length ≤ 2 pages (export check)

Result: ___

---

## Prompt log

| # | Prompt (short) | What the AI produced | What I kept / changed |
|---|---|---|---|

## AI mistakes log (for the paper's Discussion)

| Checkpoint | What the AI claimed or did | How we caught it (which number) | Fix |
|---|---|---|---|

---

## Prompt for a new session

Paste this into a new Claude Code session opened in this project folder, on branch `preliminary-update`:

```text
You are helping me prepare a preliminary update (~2 pages, due Thursday 2026-12-10) for my university robotics project: a webcam hand-mimic and rock-paper-scissors demo on a Pollen Robotics AmazingHand. The professor wants text, images, video or plots, and specifically a plot of one finger moving at different speeds.

Read these files first, in this order, before writing any code:
1. TASK_PRELIM_UPDATE.md: the plan for this update, split into checkpoints U0-U3 with tests. This is the spec.
2. TASK_HAND_MIMIC.md and TASK_RPS.md: ground rules, earlier results and numbers (do not change those files except to read them).
3. README.md: how to run scripts.
4. hand_mimic/hand_driver.py, hand_config.py, rps_poses.py, tracker.py, tools/test_clamp.py: the code to reuse.

How we work:
- Work on the git branch preliminary-update. Always launch scripts with hand_mimic/run.sh <script>, never conda run.
- hand_driver.py stays the only code that writes to the servos. Reuse existing modules instead of copying code.
- Do ONE checkpoint at a time, starting with U0. Before coding a checkpoint, tell me in a few lines what you will build and which tests you will run.
- Tests that need no hardware you run yourself (FakeController, matplotlib Agg backend). For tests that move the hand or need the camera, tell me exactly what to run and what number to look for, then wait for my result. The camera only works when I run the script in Terminal.
- Before the first speed-7 move of a single finger, and before the first move of any new pose, stop and let me watch at speed 3 first.
- A checkpoint is done only when its tests pass with real numbers. Then tick the boxes in TASK_PRELIM_UPDATE.md, fill in the "Result" line, add a row to the prompt log, and stop and ask me before the next checkpoint.
- Never say "it works" without the number that proves it. If something fails, first write a diagnostic, then a fix. Log your mistakes we catch in the AI mistakes log.
- In the update text (U3), every number must come from a log file or a Result line. Never invent numbers.
- If something in the spec is unclear or seems wrong for this hardware, ask me instead of guessing.
- If time gets short, tell me: U0, U2 and U3 are the must-haves; U1 (the UI) is the nice-to-have.

Start with Checkpoint U0.
```
