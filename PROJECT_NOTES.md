# Robot Hand Project — Key Notes from the Lectures

Course: **BE-GY 6353 B — Intelligent Healthcare Systems and Technologies**, Project 3: *Dexterous Hand Controls Software Development (vibe coding)*.

Sources: `lectures/Lecture 11 - project.pdf`, `lectures/Lecture 12 - Dexterous Hand (1).pdf`, `lectures/Bionic Robot Hand Project.pptx` (newest version of Lecture 12, with speaker notes), `lectures/Lecture 13 - project updates.pdf`, and `AmazingHand_Setting.pdf`.

> Where the PDF of Lecture 12 and the `.pptx` disagree, these notes follow the `.pptx`, which is the newer version. Differences are flagged below.

---

## 1. Deadlines and deliverables

| What | Due | Points |
|---|---|---|
| **Preliminary update** — 1–2 page PDF, any format: progress, problems, questions (for feedback) | **Dec 10, 11:59 PM** | — |
| **Final paper** (per team) — IEEE *journal* format (not conference), 4–6 pages + references, Overleaf IEEE Journal template. Sections: abstract, introduction, methods, results, discussion, conclusion | **Dec 17, 11:59 PM** | 50 |
| **Final video** (per team) — at least 5 min: presentation + demo of the software and the robot | **Dec 17, 11:59 PM** | 50 |

### Grading rubric (100 pts; each line scores full, half or zero)

| Part | Full points require | Pts |
|---|---|---|
| Paper: Format | IEEE journal template, 4–6 pages, IEEE-style references | 5 |
| Paper: Introduction | Abstract with your **main numbers**; clinical problem with **3+ sources** | 10 |
| Paper: Methods | **Block diagram**; algorithm with its numbers; **how you used and checked the AI** | 10 |
| Paper: Results | **Repeatable test against ground truth**; **3+ trials as mean ± SD**; **one plot** | 15 |
| Paper: Discussion | Error sources, limits, **one AI mistake**, next step | 10 |
| Video: Presentation | Problem, method and main numbers | 15 |
| Video: Demo | Core system and feature working, **ground truth in the same shot** | 30 |
| Video: Clarity | Readable screen, clear audio, **every member appears** | 5 |

The demo is worth the most (30). "Ground truth in the same shot" means the camera should show your real hand *and* the robot hand (and any measurement display) at the same time.

### Things worth collecting as you go (from Lecture 12)
The PDF version of Lecture 12 listed these five deliverables; Lecture 13 replaced them with the paper and video. They are still the raw material for the paper:
- **Repo with README**: code a classmate can install and run; test scripts in `tools/`
- **Prompt log**: every prompt that produced code you kept, and what you changed → feeds *Methods: how you used and checked the AI*
- **Results table**: the numbers your feature needs (latency, accuracy, jitter) → feeds *Results*
- **Post-mortem** (1 page): what the AI got wrong and how you caught it → feeds *Discussion: one AI mistake*
- Lecture 12 said "live demo, a recording does not count"; Lecture 13 asks for a **video**. Ask the TA if unsure.

---

## 2. Project objectives (AmazingHand)

Pipeline: **your hand → webcam → your code → USB cable → servo bus → the hand's motors**

| | AmazingHand |
|---|---|
| You start with | Pollen's webcam tracking demo (`Demo/HandTracking`), which already copies your hand |
| You build | (1) each finger at a slow and a fast speed, then (2) **one clinical feature** as a new dora node reading `hand_pos` |
| You measure | each finger's close time at both speeds; frames per second and delay from your hand to the robot; your feature's test numbers |

### Step 1 — Connect and run the demo
- Plug in (servo cable → 5 V supply → USB), get the code, run `PythonExample/AmazingHand_Demo.py`
- Ask the AI to turn **only servo 1 by 20°**: which finger moves, and how?
- `Move_Index(90, −90)`, then `Move_Index(−10, 80)`: what does the finger do each time?
- Press **Ctrl+C while the hand closes**: which pose stays, and why is that a risk?

### Step 2 — Run Pollen's webcam tracking
- Set the serial port in `Demo/dataflow_tracking_real.yml` and your offsets in `Demo/AHControl/config/r_hand.toml`, then run it
- Open hand, fist, one finger bent: does the robot copy each one?
- Step back 50 cm from the camera: what happens, and why? (Curl is based on distances in the image, so it changes with distance unless you normalize.)

### Step 3 — Each finger at two speeds (required before the clinical feature)
- Each finger closes and opens **alone**, once slow and once fast: thumb, index, middle, ring (both servos of each)
- **Slow = speed 3** (Pollen's `CloseSpeed`), **Fast = speed 7** (Pollen's `MaxSpeed`)
- How: a script using `Move_Index`, `Move_Middle`, … (they take a speed)
- Check: time each close from video; fast is clearly quicker; **no other finger moves**

### Step 4 — Choose ONE clinical feature (all carry the same weight)

| Feature | Clinical use | Test on the real hand |
|---|---|---|
| Mirror mode | Mirror therapy after a stroke | Your **left** hand drives the right robot hand; bend one finger → the matching robot finger moves; report the delay |
| Counting | Finger exercises after hand surgery | Show a number of fingers (AmazingHand: **1–4**); robot shows the same; 10 tries |
| Rock paper scissors | Hand exercise as a game | 30 rounds: accuracy, answer within 1 s, false triggers per minute |
| Grasp and hold | Prosthetic grasp | Close on a soft object until position error shows contact; release on a key; 10 tries |
| Grip macros | Prosthetic grip patterns | Three gestures start three multi-step hand actions; 10 tries each |

Remember that the rubric needs **3+ trials as mean ± SD** and **one plot**, so plan your feature's test to produce those numbers.

---

## 3. AmazingHand hardware facts

- 4 fingers (thumb, index, middle, ring), **8 Feetech SCS0009 servos**, all inside the hand. Thumb can touch the index finger.
- Each servo has its own angle sensor and controller: send an angle, it goes there and holds.
- **Two servos per finger**, in parallel. Same direction → finger bends (flexion/extension). Opposite directions → finger tilts sideways (abduction/adduction).
- Open source by Pollen Robotics, 3D printed, under €200. Code Apache 2.0, design CC BY 4.0.
- **The class hand is already assembled and tuned. Don't open it, don't change servo IDs, don't recalibrate.**

### Settings (from `AmazingHand_Setting.pdf`)

| Item | Value |
|---|---|
| Hand | **Right** hand |
| Power | **5 V only** (servos rated 4–7.4 V). 5 V supply gives up to 3 A. **Never 12 V**: it destroys the servo bus driver. USB alone cannot power the servos |
| Bus | One serial bus, **1,000,000 baud** |
| Servo IDs | index **1, 2** · middle **3, 4** · ring **5, 6** · thumb **7, 8** |
| Middle positions | `MiddlePos = [-4, 4, -12, 12, 0, -6, -8, 4]` (degrees, servo ID 1→8) |
| Goal sent to servo k | `np.deg2rad(MiddlePos[k-1] + angle)` |
| Safe angles (θ1, θ2) | Open **(−35, 35)** · Closed **(90, −90)** · tilt extremes (−10, 80) and (−80, 10) · **every angle between −90 and 90** |
| Speed | Demo: `MaxSpeed = 7`, `CloseSpeed = 3`. **Use 3 for new code until it works** |
| Serial port | Find it on this laptop, don't copy it from the demo. Mac: `/dev/tty.usbmodem…` or `/dev/cu.usb…` |
| Library | `rustypot` → `from rustypot import Scs0009PyController` |

**Never copy middle positions from Pollen's demo or config — they belong to Pollen's hand, not ours.**

### Poses (index finger example)

| Pose | `Move_Index(θ1, θ2)` | Finger |
|---|---|---|
| Open | −35, 35 | straight |
| Closed | 90, −90 | fully bent |
| Tilt one way | −10, 80 | straight, tilted |
| Tilt other way | −80, 10 | straight, tilted the other way |

The servos face each other, so one bending motion needs **opposite signs** on θ1 and θ2.

```python
def Move_Index(Angle_1, Angle_2, Speed):
    c.write_goal_speed(1, Speed)
    c.write_goal_speed(2, Speed)
    Pos_1 = np.deg2rad(MiddlePos[0] + Angle_1)
    Pos_2 = np.deg2rad(MiddlePos[1] + Angle_2)
    c.write_goal_position(1, Pos_1)
    c.write_goal_position(2, Pos_2)
```

---

## 4. Safety and setup

**Plug-in order:** (1) hand's servo cable into the driver's servo port (fits only one way, fully in) → (2) **read the label**, 5 V supply into the driver and the wall → (3) USB into the driver and the laptop; check that a new serial port appears.

**Unplug order after class:** 5 V supply out first, then USB.

- Stand the hand on the table with fingers free; nothing between fingers and palm; keep your own fingers out while it moves.
- **Ctrl+C** stops the script. If a servo **buzzes or gets warm → unplug the 5 V supply**.
- A finger buzzes at "open"? Compare `MiddlePos` with the settings file; if it matches, tell the TA.

**Rules for the coding agent (from the settings file):**
- Use the port, IDs and `MiddlePos` from the settings file. Change nothing else in the official scripts unless asked.
- The first time new code moves the hand: **print the 8 angles and wait for Enter**.
- **On Ctrl+C or any error: open the hand slowly, then exit.**
- One feature per request.

---

## 5. Computer vision: your hand as numbers

- **MediaPipe Hands** (Google) finds **21 landmarks** per frame. Each has x, y (fractions of image width/height) and z (depth relative to the wrist), plus a Left/Right label.
- **Finger curl**: distance d from the finger's base to its tip. Long = straight, short = bent. Scale it to **curl 0 (open) … 1 (closed)** using your open hand and your fist as calibration ends.
  - Thumb: base = landmark **2**, tip = landmark **4**; usually needs its own calibration ends.
- **Curl → AmazingHand command:** `bend = −35 + 125 × curl`, then `θ1 = bend`, `θ2 = −bend`

| Finger | curl | θ1, θ2 |
|---|---|---|
| open | 0 | −35, 35 |
| half bent | 0.5 | 27.5, −27.5 |
| closed | 1 | 90, −90 |

- Loop: each frame → 21 points → curl per finger → motor commands → bus, about **30 Hz**.
- **Smoothing against jitter:** start with a **3-frame moving average**. An N-frame average delays the robot by about **(N − 1)/2 frames**. A **One-Euro filter** (used in the LinkerHand GUI) smooths when you hold still and follows quickly when you move — a good upgrade.
- Alternative pose estimator mentioned: rtmlib (RTMPose).

---

## 6. Verify everything the AI claims

For every "it works", ask **which number proves it**. Ask the AI for a diagnostic first, then a fix.

| The AI says | The number that proves it |
|---|---|
| "The finger moved" | The measured position read back matches the target |
| "Tracking is steady" | Jitter σ of each finger while your hand is still |
| "It runs in real time" | Frames per second, and delay from your hand to the robot |

Real case from the course: the AI took frames seen in `candump` as "the hand is online", but they were the laptop's own frames. Only the receive counter showed the truth. This is the kind of example the *Discussion: one AI mistake* section asks for, so **log your own AI mistakes as they happen**.

---

## 7. Starter prompt for the feature (fill in the angle brackets)

```
Add <feature> to my robot-hand code.
Where:   AmazingHand: a new node reading hand_pos; read AmazingHand_Setting.md first.
Hand:    <which joints and poses: AmazingHand (θ1, θ2) in degrees, each between -90 and 90>
Camera:  <which hand points or curls you use>
Do:      <the behaviour, with numbers>
Show:    <what the window shows>
Check:   <a test on the real hand> should show <expected number>.
```

(The older PDF version also had a starter prompt for building your own `camera_hand.py` from scratch with MediaPipe; the newer slides start from Pollen's `Demo/HandTracking` instead.)

---

## 8. Notes on this repo (things to check)

- `AmazingHand/PythonExample/AmazingHand_Demo.py` already has `MiddlePos = [-4, 4, -12, 12, 0, -6, -8, 4]` and a Mac `serial_port`. Check that the port matches the one on your laptop.
- `AmazingHand/Demo/dataflow_tracking_real.yml` still has `--serialport /dev/ttyACM0` (Linux default). **Change it to your Mac port.**
- `AmazingHand/Demo/AHControl/config/r_hand.toml` still has **Pollen's offsets** (e.g. 0.122 rad ≈ 7°, 0.087 rad ≈ 5°), not our middle positions. The slides say to put **your offsets** there. They are in **radians**, so ours would be `deg2rad(MiddlePos)`. Before the hand moves, confirm the sign convention (and whether `invert` matters) with the TA or the AHControl tools, since the Rust controller may apply offsets differently from the Python demo.
- In the dora dataflow, the tracking node outputs `r_hand_pos`; a feature node would read it (the slides call it `hand_pos`).
- Running the demo needs Rust, `uv`, and `dora-rs` (`dora up`, then `dora build dataflow_tracking_real.yml --uv` once, `dora run dataflow_tracking_real.yml --uv`). Try `dataflow_tracking_simu.yml` first to test without hardware.

---

## 9. Discussion questions (good prompts for the paper's Discussion)

- What did you have to tell the AI that it could not see?
- Where does the robot copy your hand badly, and why?
- A prosthetic hand moves next to a person: which extra safety check would you add?

## 10. References

- AmazingHand (code, CAD, docs): github.com/pollen-robotics/AmazingHand
- rustypot servo library: github.com/pollen-robotics/rustypot
- MediaPipe Hands (Google); rtmlib (RTMPose)
- dora-rs: dora-rs.ai
