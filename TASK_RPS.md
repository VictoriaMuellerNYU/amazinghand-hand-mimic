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

**Final D1:** robot-led beat as proposed, but the screen counts **1 · 2 · 3 · SHOOT!** instead of ROCK · PAPER · SCISSORS · SHOOT! (my choice at checkpoint 4, because gesture words confused me in checkpoint 3; `--words` keeps the classic chant) (**0.7 s per beat**, changed from 0.5 s in checkpoint 3: "the counting is too fast"; 0.7 s "was great"; countdown also has a sound, see checkpoint 3; fist squeeze on each beat, hold fist ~1 s or `Space` to start). **Starting the next round:** the 1 s fist hold only arms after the result has been on screen ≥ 1.5 s **and** my hand has left rock at least once since the throw (or I press `Space`). Reason: after I throw rock I am already holding a fist, and the next round must not start by accident.

### D2. When is my throw read?
- **Throw window**: from SHOOT − 0.1 s to SHOOT + 0.6 s (tunable)
- My throw = the first gesture that is the **same for 3 frames in a row** (≈ 100 ms at 28 FPS) inside the window
- Problem: my countdown pose already IS rock, so "rock" would lock at once. Rule: paper and scissors count as soon as they are stable; rock counts only if it is still rock at SHOOT + 0.35 s (I had time to change and didn't)
- Nothing stable in the window → **"no throw, again"**: the round is replayed and not scored (same rule in both modes)
- After my throw is locked, changing my hand does not change the result (no late switching)

**Final D2:** as proposed, with rock-confirm **SHOOT + 0.25 s** (set in checkpoint 3 from data: 95th percentile of my paper/scissors lock times 172 ms; 150–250 ms all gave 59/60 with 0 wrong on the same 60 throws; 250 ms chosen by me for margin). Consequence: a change from rock that starts later than ≈ SHOOT + 150 ms is read as rock. Known risk to measure in checkpoint 3: going from fist to paper may pass through a scissors-like shape for a few frames (index/middle open before the ring), which a 3-frame lock could catch.

### D3. Fair mode: how to prove the robot doesn't peek
- The robot chooses with `secrets.choice(["rock", "paper", "scissors"])` **at the start of the countdown**, before any throw-window frame exists
- Commitment: at that moment the screen and the log show `sha256(choice + random nonce)[:8]`; after the round the choice and the nonce are shown, so anyone can check it wasn't changed
- In the code, `FairStrategy.choose()` takes **no argument about my hand**. A unit test checks that it is called before the first throw-window frame
- The robot moves to its choice exactly at SHOOT (minus the measured servo delay, so it lands on time)

**Final D3 (changed 2026-12-07 after live run 1, see checkpoint 5):** the robot shows its sealed choice **when my throw locks** (same timing as rigged), not at SHOOT. *Original choice:* robot **starts moving early so its pose lands at SHOOT**. Because that shows its choice slightly before SHOOT, the log also records **when the robot started moving**, so the paper can show that my throw locked too soon after that for me to have reacted (human reaction time ≈ 200 ms). Commitment details (my addition, to make "provably" hold): nonce = `secrets.token_hex(16)` (128 bit); the **full** 64-hex SHA-256 of `choice + ":" + nonce` goes in the log and is what `--verify` checks; the screen shows only the first 8 hex characters (8 hex = 32 bit alone could be brute-forced on a laptop, so it is a display aid, not the proof).

### D4. Rigged mode: how to always win in time
- The robot holds **rock** through the countdown (it is pumping a fist anyway)
- As soon as my throw is locked: answer with the counter (rock → paper, paper → scissors, scissors → rock) at **speed 7**
- Nice trick: if I throw scissors, the robot is already in rock and does **not move at all** (0 ms)
- Latency budget (to be measured, checkpoint 6): camera + MediaPipe (≈ 36 ms) + 3 stable frames (≈ 100 ms) + bus write (< 5 ms) + servo travel at speed 7 (checkpoint 2) ⇒ target **< 300 ms from SHOOT to robot pose reached**
- Optional `--reveal-delay` for fair mode, so both modes reveal at the same moment and an observer can't tell them apart by timing (useful for a blinded test, stretch)
- If my throw is unclear: robot stays in rock and the round is replayed (same as fair mode), so "always wins" means: **wins every round that is scored**

**Final D4:** as proposed. Because of the D2 rock rule, I can't lock rock before the rock-confirm time (≥ 0.35 s for now), so the **< 300 ms target applies to paper and scissors only**; latency when I throw rock is reported on its own line. (Checkpoint 3: rock deadline now 250 ms; checkpoint 2: a full robot move takes ≈ 370 ms, so < 300 ms is not reachable for paper/scissors either; see checkpoint 2 notes.)

### D5. How does the game end?
- Match: **first to 3 wins** (`--first-to N`); ties replay. Then a "YOU WIN / ROBOT WINS" screen with the score, the robot does a short closing move (e.g. opens slowly), and the game waits for a new match (hold fist 1 s or `Space`)
- **No hand in view for 5 s** → back to idle (robot opens slowly at speed 3, holds)
- `q` / Esc / Ctrl+C → open slowly, exit (always works, in every state)
- Mode chosen at start: `--mode fair|rigged` (and `m` key in idle to switch, shown on screen; stretch: hide the mode for a blinded test)

**Final D5:** as proposed. Addition: if my hand is lost **during the countdown or throw window**, the round is aborted and replayed, not scored (same rule as "no throw"); the 5 s rule to go back to idle still applies. Idle keeps the score of an **unfinished** match; a **finished** match is reset when the game goes idle (fixed in checkpoint 4, see AI mistakes log).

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
- [ ] All 6 transitions (rock→paper, rock→scissors, paper→rock, …) at speed 7: time from command to read-back within ±5°, **3 trials each**, mean ± SD. The rock→paper and rock→scissors times are the ones that matter for rigged mode — run 1 (`logs/test_rps_poses_timing_20261207_202830.csv`, read-back every 4.1 ms): command → within 5°: rock→paper **377 ± 0**, rock→scissors **370 ± 1**, paper→rock 395 ± 1, paper→scissors 377 ± 1, scissors→rock 384 ± 2, scissors→paper 373 ± 3 ms (18/18 reached, slowest 396 ms). Command → first servo moved > 2°: 45–51 ms in every transition (dead time). Temperature 19–20 → max 21 °C. No buzzing. **FAIL: I saw the thumb hit the index finger** (never at speed 3); the read-back does not show it clearly (max sideways tilt θ1+θ2 6.4°, index in paper→rock; no finger pushed back > 1.8°), so which transition it is is being found by eye (`--ask-each`). **My observation:** the collision happens when the index and the thumb bend (close) at the same time; closing the thumb first and then the index, or the other way round, is fine. **Fix:** `rps_poses.PoseMover` staggers the fingers in any move where the thumb and index both close (paper → rock, the closing half of a pump); non-blocking, 10 unit tests in `test_rps_logic.py`. First try (AI's choice): index/middle/ring first, thumb 200 ms later → I saw the hand not close fully (by eye only: the 85.3 / −85.2° the AI first quoted as proof are the readings at the moment the 5° band was reached, not where the thumb stopped; see AI mistakes log). **Second try (my choice): thumb first (with middle and ring), index `stagger` s later** (`logs/test_rps_poses_timing_20261207_210833.csv`): no collision in 3/3 trials at 200 ms and 1/1 at 150 ms (stopped there). It **looks weird**: the index stays up while the rest already folds. Thumb faster is impossible (already at the maximum speed 7), so two options to compare by eye: (A) index, middle and ring wait together (`--late index middle ring --stagger …`), (B) all start together but index/middle/ring at a lower speed (`--stagger 0 --late-speed …`). Compared on paper → rock at speed 7, 2 trials each (`logs/test_rps_poses_timing_20261207_211159.csv`, `…_211228.csv`): A 100 ms → 493 ms, A 50 ms → 436 ms, B speed 5 → 509 ms, B speed 4 → 610 ms (to within 5°); **8/8 clean, no collision; both looked fine to me**. **Chosen (AI, since both were fine to me): A, 100 ms** (`STAGGER_S`, `LATE_FINGERS` in `rps_poses.py`): 0 ms collides, 50 ms was clean in only 2 trials, so 100 ms keeps a margin; the extra time doesn't matter because the game never does paper → rock at speed 7 (only the speed-3 ready move and the pump close use the stagger). **Run 2 with the chosen stagger** (`logs/test_rps_poses_timing_20261207_211756.csv`, 16/18 moves: I stopped with Ctrl+C before the last 2 of trial 3): command → within 5°, mean ± SD: rock→paper **376 ± 2** (n=3), rock→scissors **367 ± 1** (n=3), paper→rock 485 ± 2 (n=3, incl. the 100 ms stagger), paper→scissors 376 ± 0 (n=3), scissors→rock 377 ± 0 (n=2), scissors→paper 372 ± 0 (n=2) ms; dead time 43–54 ms; **16/16 clean by eye**; settled error ≤ 2.5° (servo 1 in rock, 87.5 vs 90, the known offset), settled rock thumb 89.2–89.7 / −89.8 to −90.1°, i.e. the thumb closes fully
- [ ] 50 fast pose changes in a row at speed 7: no buzzing, no servo warm to the touch, no collision — run 1 (`logs/test_rps_poses_stress_20261207_211921.csv`): **only 12/50** (stopped with Ctrl+C), 12/12 reached, 390 ± 43 ms (max 482 ms, paper→rock with stagger), settled error ≤ 2.5°; start temperature 20–21 °C (end not printed because of the Ctrl+C); "all fine" by eye, but the script's by-eye questions were not reached
- [ ] Pump: pick the amplitude (e.g. curl 1.0 ↔ 0.7) and speed so 3 pumps at 0.5 s per beat are clearly visible and the hand is back in full rock at SHOOT. Write down the chosen values — run 1 (`logs/test_rps_poses_pump_20261207_211942.csv`, speed 3, close 0.25 s after each beat): amplitude 0.2 / 0.3 / 0.4 → reached dip 25 / 37 / 45–47° (commanded 25 / 38 / 50), **all clearly visible**, no buzzing, temperature ≤ 22 °C. **FAIL: not back in rock at SHOOT** in any: error at SHOOT 11.8 / 23.0 / 36.2°, back within 5° only **51 / 123 / 196 ms after SHOOT**. Cause (from the log, amplitude 0.2): the pump close also triggers the 100 ms stagger, so the thumb starts closing at 1311 ms but index/middle/ring only at 1411–1419 ms and reach rock at 1543–1551 ms (SHOOT 1500). **Decided (me): amplitude 0.2, speed 3, and the finger stagger only above speed 3** (`STAGGER_ABOVE_SPEED`, `PUMP_AMPLITUDE` in `rps_poses.py`; the collision was only seen at speed 7, paper → rock at speed 3 was clean in checkpoint 1). Re-run still to do
- [x] Safe stop still opens at speed 3 even when the last move was at speed 7 — Ctrl+C at 8.52 s mid speed-7 move to scissors (`logs/test_rps_poses_ctrlc_20261207_212013.csv`) → open in **0.81 s**, torque 0 on 8/8, 0.8° from open; also Ctrl+C after speed-7 moves in the timing and stress runs → open in 0.76 / 0.71 s (speed-7 move ≈ 0.37 s). Run 1: last move speed 7 to rock → safe stop open in **0.76 s**, the same as rock → paper at speed 3 in checkpoint 1 (0.76 s) and 2× the speed-7 time (377 ms); torque 0 on 8/8

Result (**open**): rock→paper **376 ± 2 ms** · rock→scissors **367 ± 1 ms** · slowest transition **485 ± 2 ms** (paper→rock with the 100 ms stagger; 395 ± 1 ms without it, but then the thumb hits the index) · pump amplitude **0.2**, speed **3** (re-run to do) · safe stop after speed 7: speed 3 (0.71–0.81 s)
**Still to do before checkpoint 5** (my decision on 2026-12-07: start checkpoint 3 first, it is camera only): (1) stress test, full 50 changes (only 12 done); (2) pump re-run with amplitude 0.2 and no stagger at speed 3, must be in rock before SHOOT. Speed 7 is not used in the game until both pass

---

## Checkpoint 3: Reading my throw (camera only, no robot)

Build: `tools/test_rps_gesture.py`: guided test, the screen says which gesture to throw (random order), I throw it from a fist on a countdown (the real game timing, `--beat 0.5`), it records the classifier output in the throw window.

Tests:
- [x] **Confusion matrix**, 20 throws per gesture (60 total): accuracy **≥ 95 %**; write the matrix here. Wrong class (e.g. scissors read as paper) is worse than "unclear"; count them separately — run 3 (`logs/rps_gesture_20261207_214855_*.csv`, beat 0.7 s, sound, rock deadline 0.6 s, window to SHOOT + 0.8 s, One-Euro, 28.0 FPS): **59/60 = 98.3 %, wrong class 0/60, unclear 1/60**

  | threw ↓ / read → | rock | paper | scissors | unclear |
  |---|---|---|---|---|
  | rock | 20 | 0 | 0 | 0 |
  | paper | 0 | 19 | 0 | 1 |
  | scissors | 0 | 0 | 20 | 0 |

  The unclear one (throw 8, paper): middle and ring opened (0.00) but the index curl stayed 0.75–1.00 for most of the window and the other fingers jumped back and forth; read as paper only in 3 single frames, never 3 in a row. Probably index tracking (or my hand turned), not knowable from the log
- [x] Time from SHOOT to my throw being locked (3 stable frames): mean ± SD per gesture — rock 632 ± 11 (fixed by the 600 ms deadline), paper **66 ± 82** [−3..266], scissors **19 ± 40** [−2..166] ms. **Surprise:** many locks at ≈ −1 ms, the earliest possible (window opens at SHOOT − 100 ms + 3 frames ≈ 100 ms), so the window start cuts off my real throw time. From the frame log, the final shape appeared at SHOOT **−17 ± 101 ms** for paper (4/19 before the window opened) and **−116 ± 80 ms** for scissors (14/20 before the window opened): with the slower beat and the sound I throw slightly before SHOOT
- [x] Set the rock-confirm time (D2) from the 95th percentile of the paper/scissors lock times + margin; write the value into D2 — 95th percentile **172 ms** (+1 frame = 208 ms). Re-scored on the same 60 throws: deadline 100 ms → 58/60, 1 paper read as rock; 150 / 200 / 250 ms → 59/60, 0 wrong (rock then locks at 182 / 247 / 276 ms mean). **Value: 250 ms** (my decision; `Settings.rock_confirm` in `rps_logic.py`)
- [x] Count how often fist → paper is wrongly locked as scissors on the way (D2 risk) — **0/20** paper throws had even one scissors frame on the way; 0/20 locked as scissors (run 1: 0/3)
- [x] Pumping my fist up and down during the countdown does not cause wrong locks (motion blur check): 10 rounds pumping vs 10 still — pumping (`logs/rps_gesture_20261207_220407_*.csv`, beat 0.7, 27.1 FPS): **10/10 correct, 0 wrong, 0 unclear**; still (60-throw run): 59/60, 0 wrong. Re-scored at the final 250 ms rock deadline: lock time pumping rock 274 ± 16, paper 132 ± 34, scissors 22 ± 20 ms vs still 276 ± 45, 66 ± 82, 19 ± 40 ms. Pumping made single **unclear frames 4× more common** (53/787 = 6.7 % vs 85/4940 = 1.7 %) but never a wrong lock; the hand was found in every frame of both runs. Limitation: the log has no wrist position, so how much I actually pumped is not measured
- [x] If the thumb or little finger make scissors/paper unreliable, try them as an extra signal and write down which version was kept and why (with numbers, like checkpoint 4 of the mimic) — not needed: index/middle/ring alone gave 0 wrong in 60 (scissors 20/20, paper 19/20 with the one unclear caused by the index, not by thumb or little finger). **Kept: index, middle, ring only.** Thumb and little-finger values are in the frame log if needed later

Run 1 (`logs/rps_gesture_20261207_212903_*.csv`, 19/60 throws, I stopped it; rock deadline 350 ms; not counted for the result): 17/19 correct, 2 wrong, 0 unclear; lock time rock 366 ± 0, paper 133 ± 121 (one at −1 ms: I opened before SHOOT), scissors **345 ± 131 ms [133..566]**; loop 27.4 FPS. From the frame log: **neither error came from the classifier**: throw 14 (scissors → read rock): my hand was still a fist at 366 ms (all curls > 0.78), so the 350 ms rock deadline cut off a late throw; throw 16 (rock → read paper): index/middle/ring really opened to 0.00 at 66–100 ms (thumb folded). Slow scissors (throws 3, 10): fingers stay at 1.00 until 300–360 ms, then flip to scissors within 1–2 frames, so the delay is my throw, not the classifier. **My feedback:** it was unclear when to do the final motion (→ add a sound), and I was sometimes confused which position to do next: the countdown showed ROCK / PAPER / SCISSORS as words next to the target gesture (probably why throw 16 opened). **Changes for run 2:** countdown sound (`rps_sound.py`: one wav, ticks on beats 1–3, higher and longer tone on SHOOT, macOS `afplay`; its start-up delay is not measured, so the sound may lag SHOOT by a constant few tens of ms), screen shows 1 / 2 / 3 / SHOOT! and the target as the only big word, measurement deadline 0.6 s with window until SHOOT + 0.8 s (AI's choice, my answer was pending), frames logged until the window ends and `--analyze … --rock-confirm X` re-scores any deadline up to the recorded one

Result: accuracy **98.3 %** (59/60) · wrong class **0 / 60** · unclear **1 / 60** · lock time (final settings: beat 0.7 s, rock deadline 250 ms, re-scored) rock **276 ± 45** / paper **66 ± 82** / scissors **19 ± 40 ms** · pumping 10/10, 0 wrong · classifier: index/middle/ring only (2026-12-07)

---

## Checkpoint 4: Full game, dry run (camera, no robot)

Build: `rps_game.py --dry-run`: the whole state machine with the real camera; the robot's moves are only shown on screen (a small drawing or text of the robot pose).

Window shows: video, my landmarks, my classified gesture, state + big countdown text, robot's (virtual) throw, score, mode, FPS, the commit hash in fair mode, "DRY RUN".

Tests:
- [ ] Hold fist 1 s → countdown starts; `Space` also starts it
- [ ] 10 rounds per mode play through; winner and score always correct (check by eye, write down any wrong one)
- [ ] No throw → "again", not scored; hand out of view 5 s → idle; `q` exits at any state
- [ ] Loop FPS ≥ 20 during the countdown

Run 1 (`logs/rps_game_20261207_221000_*.csv`, fair, 11 rounds): 11 scored, outcome = winner(me, robot) in 11/11, commitments verified 11/11, chosen before the throw window 11/11; I won 1, robot 7, tie 3; FPS 27.9 all, **27.0 in countdown + window**. **1 scoring error: round 5 showed score 0:4** although the match had ended 0:3 in round 4. Frame log: after the match-over screen (4.1 s with my hand in view, probably still a fist) I took my hand away; after exactly 5.0 s the game went IDLE and kept the score; my hand came back → READY in the finished match → round 5 counted as 0:4. Fixed in `rps_logic.py` (a finished match is reset when going idle), 3 new unit tests (55/55), the first of which fails on the old code with score 0:3 kept. Also seen in this run: hand out of view 5 s → IDLE (exactly 5.00 s). Robot won 7/11: a fair robot wins ≥ 7 of 11 with p = 0.039 (computed after noticing it); robot choices rock 2 / paper 2 / scissors 7 (χ² p ≈ 0.10); checkpoint 5's 60-round test is the real check.
Run 2 (`logs/rps_game_20261207_221218_*.csv`, rigged, 3 rounds): robot won 3/3, 0 scoring errors, FPS 27.3 all, 26.2 in countdown + window.
Still to do: rigged up to 10 rounds, a round started with Space, a no-throw round, `q` to quit (both runs ended with Ctrl+C), re-check the idle fix live.
Screen redesign (my request after runs 1–2: "doesn't look so nice to interact with"): new `rps_ui.py` (drawing only; the game logic and the logs are unchanged). The window is 1280 × 720 with a scoreboard, the camera with a large countdown ring / SHOOT! / result card on top, a robot card (pose icon + finger bars), a card for me (gesture icon + curls), and the sealed hash (fair) or a "rigged" note. Text uses Avenir Next through Pillow, cached. Previews of every state without camera: `tools/preview_rps_ui.py`. Draw time measured offline: **3.8 ms/frame** (the first version took 11.7 ms; rounded-rectangle masks are now cached, and only the corner pixels of the camera view are blended). Run 3 (`logs/rps_game_20261207_222429_*.csv`, rigged, new screen, 3 rounds, 38 s): robot won 3/3, 0 scoring errors; FPS **25.9 all, 23.9 in countdown + window** (runs 1–2 with the old screen: 27.9/27.0 and 27.3/26.2). The countdown frame time went up by ≈ 3.7 ms, which matches the 3.8 ms draw time. Still ≥ 20.

Result: rounds played ___ · scoring errors ___ · FPS ___

---

## Checkpoint 5: Fair mode on the robot

Build: `rps_game.py --mode fair` live. Robot pumps during the countdown and lands its throw at SHOOT (start the move early by the measured transition time from checkpoint 2). CSV log per round: time, mode, commit hash, nonce, robot choice, time chosen, my gesture, lock time, winner, robot pose reached time.

Built (2026-12-07, before the open checkpoint 2 tests, because I asked to move the hand): `rps_game.py` without `--dry-run` = live (fair or rigged).
- The hand first opens at speed 3; the driver prints the 8 angles and waits for Enter; then the camera starts.
- `LiveHand` (`rps_poses.py`) sends every command through `PoseMover` → `HandDriver`, so the stagger and the safe stop apply. Throw at `--throw-speed` (default 7), everything else at speed 3.
- `q` / Esc / Ctrl+C / error → `driver.safe_stop()`.
- All 8 servos are read back once per frame and logged in `_frames.csv` (`t_read`, `servo1..8`).
- The rounds CSV has `robot_write_ms`, `robot_start_ms` (> 2° moved) and `robot_reached_ms` (all 8 within 5°), all vs SHOOT. The resolution is one frame (≈ 36 ms), not 4 ms as in checkpoint 2.
- Checked without hardware: a fake servo bus and a fake camera ran 4 fair and 4 rigged rounds; the safe stop ran on Ctrl+C; 4 new unit tests (59/59). The live FPS (+ ≈ 4 ms per frame for the read-back) is still to be measured.

Live run 1 (`logs/rps_game_20261207_223116_*.csv`, fair, 12 rounds = 3 matches):
- Score: I won **0**, robot 9, tie 3. Commitments verified 12/12; robot chosen 2.1 s before SHOOT 12/12.
- **The robot moves too early (my observation; the log agrees):** it started moving **−249 ± 11 ms** before SHOOT (−235 to −270) and reached its pose at **+9 ± 37 ms** (−82 to +55). My throw locked at +33 to +366 ms (median ≈ 200). So in every round the robot was visibly moving 280–620 ms before my throw counted.
- **I said my wins were not counted.** The log shows no missed win: in 12/12 rounds my locked gesture was held steadily (25–41 identical frames, clean curls), and the robot's read-back matched its logged throw (12/12). In all 9 robot wins my throw was the one the robot's throw beats. If my throws were independent of the robot's, 0 wins in 12 would happen with p = (2/3)^12 ≈ 0.008, so my throws probably were not independent of the robot's early movement. Open question for me: which round do I remember winning?

**D3 changed (my decision after live run 1, option A):** in fair mode the robot shows its sealed choice **when my throw locks**, with the same timing as rigged mode. The choice is still made at random and committed (hash) at countdown start; my throw only decides *when* it is shown, never *which* (`Settings.fair_throw = "lock"`; the old behaviour is `--fair-throw shoot`). Why: it can never move before I have thrown, and fair and rigged now look identical in timing (needed for the "fair or cheating" observers in checkpoint 6). The cost: the robot lands ≈ 0.37 s after my lock, so it looks like a reaction. New tests (61/61): over 9 rounds, no throw command before the lock, and the shown throw = the committed choice; no clear throw → the robot never moves. The game summary now counts "robot started moving BEFORE my throw locked" (fake-bus check: 0/4 with lock, 3/3 with `--fair-throw shoot`).

Live run 2 (`logs/rps_game_20261207_224216_*.csv`, fair, throw at lock, 22 rounds): 22 scored, 0 scoring errors. **I won 9**, robot 8, tie 5; my wins were counted. Commitments verified 22/22, chosen before the window 22/22. Robot rock / paper / scissors = 6 / 8 / 8. **Robot started moving before my throw locked: 0/16** (the other 6 rounds: the robot was already in its throw pose, rock). Robot vs SHOOT: command written +266 ± 143 ms, started moving +322 ± 106 ms, pose reached +550 ± 229 ms (n=22). FPS 21.4 all, **20.7** in countdown + window (live read-back included; ≥ 20 but with little margin).
Checkpoint 2 re-runs before it: pump at amplitude 0.2, beat 0.7 (`logs/test_rps_poses_pump_20261207_223052.csv`): back in rock (all within 5°) at 1947 ms = **153 ms before SHOOT**, 2.8° off at SHOOT (the known servo-1 offset) → **pass**. Stress (`logs/test_rps_poses_stress_20261207_223025.csv`): **24/50** changes logged (stopped early), so still open.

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

Live run 1 (`logs/rps_game_20261207_224615_*.csv`, rigged, 9 rounds; I read the log at 5 rounds while the run was still going, final numbers from my pasted summary): robot won **9/9**, 0 scoring errors; robot moved before my lock **0/6**. Robot reached vs SHOOT: I threw rock 846 ± 146 ms (n=2, lock 310 ± 15), paper 632 ± 79 ms (n=4, lock 182 ± 90), scissors 278 ± 123 ms (n=3, robot already in rock, no motion). FPS 21.8 / 20.7.
Latency breakdown, from the per-frame read-back, over all 22 rounds where the robot moved after my lock (fair run 2 + this run; same code path):
- **lock → command written: 50–81 ms.** This is camera + MediaPipe: the lock time is the frame's capture time, and the loop handles that frame ≈ 56 ms later (capture → read-back median 56 ms, p95 74).
- **written → first motion: 50–58 ms.** The servo dead time (43–54 ms in checkpoint 2) plus the one-frame read resolution.
- **first motion → pose reached: 300–355 ms** (checkpoint 2: ≈ 370 ms incl. dead time).
- **lock → pose reached: 428–487 ms.**
- One outlier, rigged round 8: lock → written 205 ms, lock → reached 629 ms. The loop stalled (frame gaps of 107 and 199 ms right before and after the lock; cause not known yet).
- Frame gaps in all three new-screen runs: median 34 ms, p95 67 ms (the camera delivers 30 FPS, so sometimes one frame is dropped).
- So the D4 target (< 300 ms SHOOT → robot pose) is missed by about 150–200 ms even without my throw time: the camera pipeline ≈ 60 + servo dead time ≈ 50 + travel ≈ 340 ms.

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
| 3 | Checkpoint 2 (still open): speed-7 timing, 50-change stress, countdown pump, safe stop after speed 7; later: "thumb hits the index when both bend together", "thumb first, then index", "looks weird, align the fingers or close the thumb faster", "both fine", pump fix | Timing/stress/pump/Ctrl+C modes in `test_rps_poses.py` (read-back every ~4 ms, temperature read, by-eye questions, `--ask-each`, `--only`, `--stagger`/`--late`/`--late-speed` sweeps); `PoseMover` in `rps_poses.py` (non-blocking finger stagger); found that the D4 < 300 ms target is impossible (a full move alone is 370 ms); found from the log that the pump is late because of the stagger | Chose thumb first (AI had picked index first); both stagger options looked fine, AI picked A 100 ms; I chose amplitude 0.2, no stagger at speed ≤ 3, and to start checkpoint 3 before finishing the stress and pump re-runs |
| 4 | Checkpoint 3: gesture test with the real game timing; then "add a sound", "confused which position next", "counting too fast", rock deadline | `test_rps_gesture.py` (real `Round` logic, confusion matrix, per-frame log incl. thumb and an uncalibrated little-finger ratio, offline re-scoring of the rock deadline, `--analyze`); `rps_sound.py` (one countdown wav, afplay); numbers instead of gesture words on screen; frame analysis showing both run-1 errors were timing, not the classifier; found that I throw before SHOOT | Asked for sound, slower beat (0.7 s chosen by me after trying it), and picked the 250 ms rock deadline from the AI's re-scoring table; kept the classifier without thumb/little finger |
| 5 | Checkpoints 4–6 (open): dry run; "make the layout nicer"; "move the HAND"; "robot acts too early, I could see his movement" + "the board is not counting when I win"; "use A"; "now we play the rigged game" | `rps_game.py` (dry run + live, round/frame CSVs, summary); fixed the finished-match score bug; `rps_ui.py` screen (Pillow fonts, cached, 3.8 ms/frame) + `tools/preview_rps_ui.py`; live mode via `LiveHand` → `PoseMover` → `HandDriver`, per-frame servo read-back and robot start/reach times; from the log: robot started 249 ms before SHOOT; no missed win (0/12, the camera and servo read-back agree); proposed option A (fair throw at my lock); latency breakdown lock → write → motion → reached | Asked for the nicer screen and for live play before the open checkpoint 2/4 items were finished; chose A (D3 changed); my wins then counted (9/22) |
| 5 | Proposed in checkpoint 0 that the fair robot "lands at SHOOT, showing its choice only slightly before SHOOT", and that reaction time (≈ 200 ms) would make that harmless | Live run 1: the robot started moving 249 ± 11 ms before SHOOT and my throw locked at +33…+366 ms; I could see it coming, I won 0/12 | D3 changed to option A (throw at my lock); the summary now counts "robot moved before my throw locked" (0/16 and 0/6 since) |
| 5 | Recorded the rigged run as "5 rounds" in TASK_RPS.md: I read the CSV while the game was still running | My pasted summary said 9 rounds | Re-wrote the entry from the final log; read logs only after a run has ended |
