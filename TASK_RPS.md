# Task: Rock Paper Scissors against the AmazingHand

**Goal:** I play rock paper scissors against the AmazingHand through the webcam. The robot leads a countdown, both of us throw on "SHOOT", the program decides who won and keeps score. Two modes:
- **fair**: the robot picks its throw at random **before** it can see mine (provably, see checkpoint 5)
- **rigged**: the robot reads my throw from the camera and answers with the winning move, fast enough that it looks simultaneous

**Pipeline:** webcam → `tracker.py` (curls, already calibrated) → gesture classifier (rock / paper / scissors / unclear) → game state machine (countdown, throw window, score) → strategy (fair or rigged) → robot pose → `hand_driver.py` → servos

**How to use this file:** same rules as `TASK_HAND_MIMIC.md`. Work through the checkpoints in order. A checkpoint is done only when every test passes on the real hardware and the measured numbers are written into the "Result" line. Log prompts and AI mistakes at the bottom as you go (needed for the paper).

---

## Ground rules (apply to every checkpoint)

Everything from `TASK_HAND_MIMIC.md` → "Ground rules" still applies (hardware settings, servo IDs, MiddlePos, angle limits [−90, 90], 5 V only, safety rules, conda env `amazinghand`, **always launch with `hand_mimic/run.sh`**, never `conda run`). In short:
- **`hand_driver.py` stays the ONLY code that writes to the servos.** The game never talks to rustypot directly
- First move of a session: print the 8 target angles, wait for Enter (the driver already does this)
- `q`, Esc, Ctrl+C or any error → open the hand slowly (speed 3), then exit (the driver already does this)
- Reuse, don't copy: import `HandTracker`, `Calibration`, `CurlFilter`, `finger_distances` from `tracker.py` and `HandDriver` from `hand_driver.py`. Use the existing `calibration.json`. Don't change the behaviour of `camera_hand.py`
- One feature per step. Pure logic (no camera, no robot) goes in its own module so it can be unit-tested with a fake clock

**New for this task:**
- **Speed 7 is allowed** for the throw poses (needed so the robot can answer in time), but only after checkpoint 2 shows it is safe (no buzzing, no heat, no finger collision). Countdown and the first test of every new pose: speed 3. Opening on stop: always speed 3
- The robot has **4 fingers** (index, middle, ring, thumb; no little finger). The classifier for MY hand may use the little finger too if it helps (MediaPipe landmarks 17→20), but must work without new calibration if possible

**Robot poses** (curl 0 = open, 1 = closed; angles via `curl_to_angles`):

| Pose | index | middle | ring | thumb |
|---|---|---|---|---|
| rock | 1 | 1 | 1 | 1 |
| paper | 0 | 0 | 0 | 0 |
| scissors | 0 | 0 | 1 | 1 |

(Thumb folded over the ring finger in scissors, like a human. Check for collisions in checkpoint 2.)

**Planned files** (in `hand_mimic/`, so `run.sh` and the existing imports work):
```
hand_mimic/
  rps_logic.py        # PURE logic: gesture classifier, winner, strategies, round state machine (no cv2, no servos)
  rps_poses.py        # robot poses + countdown "pump" animation, all through HandDriver
  rps_game.py         # main program: tracker -> classifier -> state machine -> strategy -> driver
  tools/test_rps_logic.py     # unit tests with a fake clock (no hardware)
  tools/test_rps_poses.py     # robot shows each pose, read-back error, transition times
  tools/test_rps_gesture.py   # camera only: confusion matrix of my throws
  tools/plot_rps.py           # plots for the paper
  logs/rps_*.csv              # one row per round
```

---

## Design decisions (confirmed 2026-12-07, checkpoint 0)

Each decision keeps the proposal below; the **Final** line under it is what we build.

### D1. How does a round start? (the "fist pump")
With people, both players pump a fist 3 times and throw on the 4th beat. The robot has no wrist, so it can't pump its arm. Proposal:

- **The robot leads the beat.** Fixed tempo (default 0.5 s per beat, `--beat`). The screen shows big text **ROCK … PAPER … SCISSORS … SHOOT!** and the robot "pumps" by squeezing its fist on every beat (rock pose, curl 1.0 → ~0.75 → 1.0; the amplitude is chosen in checkpoint 2 so it is clearly visible). Optional: macOS `say` speaks the words (`--voice`)
- **I start the round by holding a fist still in view for ~1 s** (the natural "ready" pose). A progress ring on screen fills up while I hold it. `Space` also starts a round (fallback, and for tests)
- I may pump my own fist along; that's only for feel. My throw is read **only from finger curls**, so moving my arm does not matter (but see the risk in checkpoint 3: motion blur)
- Stretch goal: **I lead the beat** instead, by detecting my fist pumps (vertical wrist oscillation, landmark 0) and throwing on the 4th

Why robot-led: a fixed, known SHOOT time makes the throw window, the timing measurements and the fair/rigged comparison clean. A human-led tempo adds a pump detector whose errors would mix into the results.

**Final D1:** robot-led beat as proposed (0.5 s per beat, fist squeeze on each beat, hold fist ~1 s or `Space` to start). **Starting the next round:** the 1 s fist hold only arms after the result has been on screen ≥ 1.5 s **and** my hand has left rock at least once since the throw (or I press `Space`). Reason: after I throw rock I am already holding a fist, and the next round must not start by accident.

### D2. When is my throw read?
- **Throw window**: from SHOOT − 0.1 s to SHOOT + 0.6 s (tunable)
- My throw = the first gesture that is the **same for 3 frames in a row** (≈ 100 ms at 28 FPS) inside the window
- Problem: my countdown pose already IS rock, so "rock" would lock at once. Rule: paper and scissors count as soon as they are stable; rock counts only if it is still rock at SHOOT + 0.35 s (I had time to change and didn't)
- Nothing stable in the window → **"no throw, again"**: the round is replayed and not scored (same rule in both modes)
- After my throw is locked, changing my hand does not change the result (no late switching)

**Final D2:** as proposed. The rock-confirm time (SHOOT + 0.35 s) is a **placeholder**: checkpoint 3 sets it from data (95th percentile of my paper/scissors lock times + margin) and writes the chosen value here. Known risk to measure in checkpoint 3: going from fist to paper may pass through a scissors-like shape for a few frames (index/middle open before the ring), which a 3-frame lock could catch.

### D3. Fair mode: how to prove the robot doesn't peek
- The robot chooses with `secrets.choice(["rock", "paper", "scissors"])` **at the start of the countdown**, before any throw-window frame exists
- Commitment: at that moment the screen and the log show `sha256(choice + random nonce)[:8]`; after the round the choice and the nonce are shown, so anyone can check it wasn't changed
- In the code, `FairStrategy.choose()` takes **no argument about my hand**. A unit test checks that it is called before the first throw-window frame
- The robot moves to its choice exactly at SHOOT (minus the measured servo delay, so it lands on time)

**Final D3:** as proposed: robot **starts moving early so its pose lands at SHOOT**. Because that shows its choice slightly before SHOOT, the log also records **when the robot started moving**, so the paper can show that my throw locked too soon after that for me to have reacted (human reaction time ≈ 200 ms). Commitment details (my addition, to make "provably" hold): nonce = `secrets.token_hex(16)` (128 bit); the **full** 64-hex SHA-256 of `choice + ":" + nonce` goes in the log and is what `--verify` checks; the screen shows only the first 8 hex characters (8 hex = 32 bit alone could be brute-forced on a laptop, so it is a display aid, not the proof).

### D4. Rigged mode: how to always win in time
- The robot holds **rock** through the countdown (it is pumping a fist anyway)
- As soon as my throw is locked: answer with the counter (rock → paper, paper → scissors, scissors → rock) at **speed 7**
- Nice trick: if I throw scissors, the robot is already in rock and does **not move at all** (0 ms)
- Latency budget (to be measured, checkpoint 6): camera + MediaPipe (≈ 36 ms) + 3 stable frames (≈ 100 ms) + bus write (< 5 ms) + servo travel at speed 7 (checkpoint 2) ⇒ target **< 300 ms from SHOOT to robot pose reached**
- Optional `--reveal-delay` for fair mode, so both modes reveal at the same moment and an observer can't tell them apart by timing (useful for a blinded test, stretch)
- If my throw is unclear: robot stays in rock and the round is replayed (same as fair mode), so "always wins" means: **wins every round that is scored**

**Final D4:** as proposed. Because of the D2 rock rule, I can't lock rock before the rock-confirm time (≥ 0.35 s for now), so the **< 300 ms target applies to paper and scissors only**; latency when I throw rock is reported on its own line.

### D5. How does the game end?
- Match: **first to 3 wins** (`--first-to N`); ties replay. Then a "YOU WIN / ROBOT WINS" screen with the score, the robot does a short closing move (e.g. opens slowly), and the game waits for a new match (hold fist 1 s or `Space`)
- **No hand in view for 5 s** → back to idle (robot opens slowly at speed 3, holds)
- `q` / Esc / Ctrl+C → open slowly, exit (always works, in every state)
- Mode chosen at start: `--mode fair|rigged` (and `m` key in idle to switch, shown on screen; stretch: hide the mode for a blinded test)

**Final D5:** as proposed. Addition: if my hand is lost **during the countdown or throw window**, the round is aborted and replayed, not scored (same rule as "no throw"); the 5 s rule to go back to idle still applies.

---

## Checkpoint 0: Decisions + pure game logic (no hardware)

Build: confirm D1–D5 with me and write the final choices above. Then `rps_logic.py`:
- `classify(curls) -> "rock" | "paper" | "scissors" | "unclear"` with thresholds as named constants (start: closed > 0.6, open < 0.35; thumb ignored at first because it is unreliable in scissors)
- `winner(user, robot) -> "user" | "robot" | "tie"`, `COUNTER = {...}`
- `FairStrategy` (secrets + commit/reveal) and `RiggedStrategy` with one interface
- `Round` state machine: `IDLE → READY → COUNTDOWN → THROW_WINDOW → RESULT → (READY | MATCH_OVER)` driven by `update(t, gesture)` with an injected clock, returning what the robot should do (`pump`, `pose X`, `open`, `nothing`). No cv2, no servos

`tools/test_rps_logic.py` (fake clock, synthetic gesture streams).

Tests:
- [x] `winner` correct for all 9 combinations; `COUNTER[x]` beats x for all 3
- [x] Classifier on synthetic curls: the 3 clean poses correct; half-bent values → "unclear" — clean and noisy (0.05–0.2 off) poses correct; 10/10 half-bent or mixed cases → unclear; thumb ignored; missing finger → unclear
- [x] Fair: `choose()` is called before the first throw-window frame; commitment hash checks out after the reveal; 30 000 simulated choices → each 33.3 % ± 1 % (χ² p > 0.01) — 50/50 rounds chosen at countdown start (1.4 s before the first window frame); 50/50 reveals verify, a changed choice fails; 6 runs of 30 000: every share within 32.70–33.95 %, χ² p = 0.198, 0.934, 0.058, 0.068, 0.275, 0.422 (p for 2 df computed exactly as exp(−χ²/2), no scipy); fair throw sent 21 ms after SHOOT − lead (one 36 ms frame step)
- [x] Rigged: wins 100 % of 3 000 simulated rounds with a clear throw — 3000/3000 scored, 3000/3000 won
- [x] State machine: no throw in window → replay, not scored; rock-from-countdown only counts after SHOOT + 0.35 s; changing the throw after lock-in changes nothing; first-to-3 ends the match; 5 s without hand → IDLE — all pass; held rock locked at SHOOT + 357 ms (first frame after 350 ms at 28 FPS); paper at SHOOT locked at + 71 ms (3 frames); also tested: 2-frame blip not locked, pumps at 0 / 0.5 / 1.0 s, hand lost 0.5 s in countdown → again, D1 arming (fist after a rock throw does not restart; leave rock, then fist 1 s does), Space starts

Result: decisions D1–D5 confirmed: **yes** (2026-12-07) · unit tests **32 / 32** pass (`tools/test_rps_logic.py`, 6 runs, fake clock at 28 FPS, 2026-12-07)
Notes: `Round` returns a **list** of actions per frame (`ready`, `pump`, `throw`, `open`), because one frame can trigger two (e.g. the last pump and the fair throw). Actions only fire on camera frames, so they can be up to one frame (≈ 36 ms) late; checkpoint 5 measures whether that matters. Not covered by a decision, chosen by the AI (tell me if you want it changed): going to IDLE after 5 s without a hand **keeps the match score**.

---

## Checkpoint 1: Robot poses at speed 3 (no camera)

Build: `rps_poses.py` with `show(driver, "rock"|"paper"|"scissors", speed)` and `pump(driver, amplitude, speed)`, all through `HandDriver.set_curls`. `tools/test_rps_poses.py` shows each pose at speed 3 with read-back.

Tests:
- [x] Rock, paper, scissors look right to me; **scissors: thumb doesn't hit the ring/index finger**; no buzzing — 7/7 poses "looks right" (no note typed, incl. both scissors poses, from rock and from paper); no blocked finger in read-back; no buzzing, no servo warm (confirmed by me after both runs)
- [x] Read-back within ±5° of target for every servo in every pose (same tolerance as checkpoint 2 of the mimic) — max **2.8°** (servo 1, index θ1, in rock: 87.2 vs 90, the same value as mimic checkpoint 2, so a repeatable offset, not noise); all other servos ≤ 1.1°. Settle time at speed 3 (command → all within 5°): 0.76–0.82 s for all 6 transitions (`logs/test_rps_poses_20261207_201725.csv`)
- [x] Ctrl+C during a pose change → opens slowly, exits — Ctrl+C at 2.36 s, 0.56 s into paper → rock (index/middle at ≈ 40/−41, ring/thumb at ≈ 58/−59, i.e. mid-move) → open in **0.70 s** at speed 3, torque 0 on 8/8 (read back), 0.9° from open, clean exit with run.sh (`logs/test_rps_poses_ctrlc_20261207_201843.csv`). Ring/thumb were further along than index/middle because the test changes pose every 0.6 s, shorter than the 0.76 s settle time, so they had not fully opened from scissors before rock was sent

Result: max read-back error **2.8°** (servo 1 in rock; all others ≤ 1.1°) · scissors collision-free: **yes** (by eye at both scissors poses, no blocked finger in read-back) · settle at speed 3: 0.76–0.82 s · Ctrl+C mid-move → open in 0.70 s, torque off · buzzing/heat: **none**

---

## Checkpoint 2: Speed 7 and the countdown pump (no camera)

Build: same test script, `--speed 7`, plus the pump animation.

Tests:
- [ ] All 6 transitions (rock→paper, rock→scissors, paper→rock, …) at speed 7: time from command to read-back within ±5°, **3 trials each**, mean ± SD. The rock→paper and rock→scissors times are the ones that matter for rigged mode
- [ ] 50 fast pose changes in a row at speed 7: no buzzing, no servo warm to the touch, no collision
- [ ] Pump: pick the amplitude (e.g. curl 1.0 ↔ 0.7) and speed so 3 pumps at 0.5 s per beat are clearly visible and the hand is back in full rock at SHOOT. Write down the chosen values
- [ ] Safe stop still opens at speed 3 even when the last move was at speed 7

Result: rock→paper ___ ± ___ ms · rock→scissors ___ ± ___ ms · slowest transition ___ ms · pump amplitude ___, speed ___

---

## Checkpoint 3: Reading my throw (camera only, no robot)

Build: `tools/test_rps_gesture.py`: guided test, the screen says which gesture to throw (random order), I throw it from a fist on a countdown (the real game timing, `--beat 0.5`), it records the classifier output in the throw window.

Tests:
- [ ] **Confusion matrix**, 20 throws per gesture (60 total): accuracy **≥ 95 %**; write the matrix here. Wrong class (e.g. scissors read as paper) is worse than "unclear"; count them separately
- [ ] Time from SHOOT to my throw being locked (3 stable frames): mean ± SD per gesture
- [ ] Set the rock-confirm time (D2) from the 95th percentile of the paper/scissors lock times + margin; write the value into D2
- [ ] Count how often fist → paper is wrongly locked as scissors on the way (D2 risk)
- [ ] Pumping my fist up and down during the countdown does not cause wrong locks (motion blur check): 10 rounds pumping vs 10 still
- [ ] If the thumb or little finger make scissors/paper unreliable, try them as an extra signal and write down which version was kept and why (with numbers, like checkpoint 4 of the mimic)

Result: accuracy ___ % · wrong class ___ / 60 · unclear ___ / 60 · lock time rock ___ / paper ___ / scissors ___ ms

---

## Checkpoint 4: Full game, dry run (camera, no robot)

Build: `rps_game.py --dry-run`: the whole state machine with the real camera; the robot's moves are only shown on screen (a small drawing or text of the robot pose).

Window shows: video, my landmarks, my classified gesture, state + big countdown text, robot's (virtual) throw, score, mode, FPS, the commit hash in fair mode, "DRY RUN".

Tests:
- [ ] Hold fist 1 s → countdown starts; `Space` also starts it
- [ ] 10 rounds per mode play through; winner and score always correct (check by eye, write down any wrong one)
- [ ] No throw → "again", not scored; hand out of view 5 s → idle; `q` exits at any state
- [ ] Loop FPS ≥ 20 during the countdown

Result: rounds played ___ · scoring errors ___ · FPS ___

---

## Checkpoint 5: Fair mode on the robot

Build: `rps_game.py --mode fair` live. Robot pumps during the countdown and lands its throw at SHOOT (start the move early by the measured transition time from checkpoint 2). CSV log per round: time, mode, commit hash, nonce, robot choice, time chosen, my gesture, lock time, winner, robot pose reached time.

Tests:
- [ ] First live round: the driver asks for Enter; the pump and the throw look right
- [ ] **60 scored rounds** (can be split over sessions): robot choice counts written down, χ² test against uniform (expect p > 0.05). Win / tie / loss counts
- [ ] Every logged commitment hash matches its reveal (`tools/plot_rps.py --verify`)
- [ ] In the log, the robot's choice time is **before** SHOOT − 0.1 s in every round
- [ ] Robot's pose is reached within ±100 ms of SHOOT (mean ± SD)
- [ ] Time from the robot starting to move to my throw locking (D3): mean ± SD, and how many rounds were under 200 ms

Result: robot rock / paper / scissors = ___ / ___ / ___ (χ² p = ___) · I won ___ · tie ___ · robot won ___ · reveal timing ___ ± ___ ms vs SHOOT

---

## Checkpoint 6: Rigged mode on the robot

Build: `rps_game.py --mode rigged` live, speed 7 for the answer. Same CSV log plus: time my throw locked, time command sent.

Tests:
- [ ] **30 scored rounds**: robot wins **30 / 30** (any loss: write down why, from the log)
- [ ] Latency per round, mean ± SD (target < 300 ms total for paper/scissors; rock reported separately, see D4): SHOOT → my throw locked, locked → command sent, command → robot pose reached, and the total. Split by my gesture (scissors should be ≈ 0 ms robot motion)
- [ ] Filmed check (phone slow-motion, my hand and the robot in one shot, 5 rounds): frames from my hand finishing the throw to the robot finishing its throw
- [ ] Does it *look* simultaneous? Ask 2–3 people to watch 10 rounds without knowing the mode and say "fair" or "cheating"; write the answers down (stretch if time is short)

Result: robot won ___ / 30 · total latency SHOOT → robot pose ___ ± ___ ms · video delay my hand → robot ___ ± ___ ms

---

## Checkpoint 7: Measure it (numbers for the paper)

Build: `tools/plot_rps.py` reads the CSV logs and makes: (1) bar chart of robot choices in fair mode with the 33 % line, (2) latency breakdown per gesture in rigged mode (stacked bars), (3) win/tie/loss per mode.

| Measure | Fair | Rigged |
|---|---|---|
| Scored rounds | | |
| Robot win rate | | |
| Robot choice distribution (R/P/S) | | — |
| χ² p-value (uniform) | | — |
| My gesture accuracy (from ch. 3) | | |
| SHOOT → my throw locked (ms) | | |
| SHOOT → robot pose reached (ms) | | |
| Video delay my hand → robot (ms) | | |
| Observers who called it "cheating" | | |

---

## Stretch goals (only after checkpoint 7)

- I lead the tempo: detect my 3 fist pumps (wrist landmark 0, vertical oscillation) and throw on the 4th beat
- Early prediction in rigged mode: guess my throw from the first frames of finger motion (e.g. index opening while ring stays closed → scissors) to cut latency
- Blinded test: mode chosen at random and hidden; observers guess
- Voice countdown with `say`; "best of 5"; show a running "robot strategy" explanation for the clinical/demo audience

---

## Prompt log

| # | Prompt (short) | What the AI produced | What I changed / kept |
|---|---|---|---|
| 1 | Checkpoint 0: read TASK_RPS.md, TASK_HAND_MIMIC.md, README and the mimic code; go through D1–D5 with me, write the final choices; then `rps_logic.py` + `tools/test_rps_logic.py` | Found that the D2 rock rule (SHOOT + 0.35 s) makes the D4 < 300 ms target impossible for rock; asked 3 questions (rock rule, fair reveal timing, next-round start). Added a full-length hash + 128-bit nonce (8 hex = 32 bit is brute-forceable) and "hand lost in countdown → replay". Pure logic module (no cv2/servos) + 32 fake-clock tests | Chose: rock-confirm time set from ch. 3 data, < 300 ms target for paper/scissors only; fair robot lands at SHOOT and its move-start time is logged; next round arms only after my hand leaves rock |
| 2 | Checkpoint 1: `rps_poses.py` (`show`, `pump` through `HandDriver.set_curls`) + `tools/test_rps_poses.py` at speed 3 with read-back and a Ctrl+C mode | Poses as in the table; `pump` only loosens the fist and returns (no sleep, so the camera loop is never blocked); test covers all 6 transitions, flags a blocked finger (stopped moving > 5° off), asks me after each pose and logs my notes; `--fake` mode for a no-hardware check, which also ran a real SIGINT | Kept all. I ran both hardware tests; confirmed every pose by eye, and no buzzing/heat when asked |

## AI mistakes log (for the paper's Discussion)

| Checkpoint | What the AI claimed or did | How we caught it (which number) | Fix |
|---|---|---|---|
| 0 | Wrote the test harness so that `to_ready()` also returned at MATCH_OVER; `play_round` then pressed Space during the 3 s match-over screen (ignored there) and silently returned the **previous** round's record, so the first run reported a FAIL in the fairness-order test that was the test's own bug | Count mismatch in the first run: `choose calls 43, rounds 50` | `to_ready()` waits for READY only; `play_round` now raises if no new round was recorded. Re-run: 50 / 50, 32 / 32 pass |
| 1 | The pose test script asked "looks right?" after each pose but never asked about **buzzing or heat**, which is part of the test; the AI reported the pose run as passed with that item left open | Checking the test list against the output before filling the Result line: the buzzing field had no data | Asked the user (answer: none) before closing the checkpoint; later hardware scripts should ask for every by-eye item of their test list |
| 1 | The pose test printed `write 1588.6 ms` for the first move: the timer also covered the driver's "press Enter" prompt, so the number looks like a 1.6 s bus write | The other six writes took 10–11 ms | Explained to the user; not used as a result. Timing in checkpoint 2 must start after the first-move confirmation |
