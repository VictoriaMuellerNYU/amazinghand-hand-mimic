# Paragraph-by-paragraph review (2026-12-17)

For each paragraph: **Flow** (does each sentence build on the previous one?), **Clarity** (easy to follow, research tone), **Refs** (is the citation correct?), **Message** (one red thread, its own point). Then what changed.
Before the review: `main_draft1_before_review.tex`. After: `main.tex`.

## AI mentions
- Removed from the abstract, the contribution list, Methods ("AI-assisted development") and Discussion ("AI mistake").
- New unnumbered section **AI Use Statement** after the Acknowledgment: what the AI did (code, tests, plots, drafting and editing the text), what you did, how the output was checked, and the left/right-label mistake.
- The non-AI part of the old AI subsection stays in Methods as **E. Software verification** (checkpoints, 132 unit tests, every number traced to a log).

## I. Introduction

**P1 Stroke and the hand**
- Flow: burden → hand impairment → individuation. OK.
- Clarity: "Many of them keep an impaired arm and hand" was vague and had no source. Now it leads straight into the Kwakkel cohort.
- Refs: [1] Feigin 2021 (12.2 M new strokes, 101 M living after stroke): correct. [2] Kwakkel 2003 (38 % some dexterity, 11.6 % full recovery, n = 102): correct. I removed "flaccid arm" from our sentence because I couldn't confirm the exact inclusion rule. [3] Lang & Schieber 2004: the paper is about less selective muscle activation during individuated finger movements, which goes with lower hand function. The sentence now says exactly that.
- Message: stroke often leaves lasting hand impairment, especially of individuation.

**P2 Practice dose and adherence** (was mixed with P3)
- Flow: the old paragraph had two messages (too little practice, and solutions like games and mirror therapy). Split in two.
- Refs: [4] Lang 2009: the 32 repetitions are the mean in sessions that *included* functional upper-limb practice, out of 312 observed sessions. Wording corrected (before, it sounded like 32 per session overall), and the authors' own comparison with animal models is added. [5] Neibling 2021: adherence 13–140 % of the prescribed dose; fatigue, depression, reduced motivation and lack of time are barriers. Now quoted precisely.
- Message: patients need more practice, and home practice only works if it stays motivating.

**P3 Games, mirror therapy, our idea** (new paragraph, from old P2 + P3)
- Refs: [6] Laver 2017: VR and gaming *added to usual care* improved arm function, low-quality evidence. The quality is now stated. [7] Thieme 2018: moderate-quality evidence for motor function. The description of mirror therapy is now correct (watching the mirror image of the unaffected hand).
- Clarity: removed the uncited claim "most systems require wearables". The sentence now just states our design choice (nothing attached to the hand).
- Message: games and mirror therapy help, and a robot hand could combine them.

**P4 Why RPS**: OK. Added "which gestures a person can form and how quickly" so "measures performance" is concrete.

**P5 Two modes**
- Refs: [8] is a news article (IEEE Spectrum, June 2012) about the Ishikawa Oku Lab (Univ. of Tokyo) robot that wins at RPS within about 1 ms. I couldn't confirm the author, so the reference now has no author. The sentence now states what that robot does and how ours differs (webcam vs. high-speed vision).
- Message: fair = trust; rigged = stress test + adjustable difficulty. OK.

**P6 Contributions**: removed contribution (4) (AI). Added a sentence saying what each section covers.

## II. Methods
- **Intro + Fig. 1 caption:** "D1–D3 mark the deliverables of the preliminary update" meant nothing to a reader who hadn't seen that update. The caption now spells out D1–D3.
- **Hardware:** reordered so the "CAN bus" remark follows the serial bus sentence. "Calibrated middle offset" is now "angles are relative to a calibrated middle position".
- **Driver:** OK. "user" → "operator". The last sentence now says that the read-back is the ground truth for the robot's motion (this links to the tests).
- **Tracking:** the curl definition was one 60-word sentence. It is now split into: what d is → why it is normalized → calibration → Eq. (1). Thumb and filter wording tightened.
- **RPS game:** "(robot: 20 % opening at speed 3)" is now a full clause. The collision sentence now says this happens at speed 7. "First to three wins" → "a match ends when one side has won three rounds".
- **Software verification:** new (see above).
- **Test protocols:** T2 now also covers the speed-3 pose accuracy test. Before, that result appeared in Results without a protocol.

## III. Results
- **Speed:** "time × setting roughly constant" is now explained (≈ 1750 ms → time inversely proportional to the setting). The pose-accuracy sentences moved to the T2 paragraph, where they belong.
- **T2:** now opens with a topic sentence ("The game poses were similarly accurate"). The definition of "reached" (within 5°) is now given.
- **Tracking:** OK, small wording.
- **Gesture:** the lock times now come with their meaning (paper/scissors right after SHOOT; rock close to the earliest allowed time).
- **RPS:** the second paragraph now starts with the figure reference and then explains why only 31 rounds have motion.

## IV. Discussion
- **Error sources:** OK. Added "therefore" to link robot accuracy → camera as the main uncertainty.
- **Limitations:** "(1) … (5)" became First / Second / Third / Fourth / Finally, which reads better as prose. The duplicate abduction remark is merged. **TODO still open:** your teammate's side-to-side version.
- **AI mistake:** moved to the AI Use Statement.
- **Clinical relevance:** now opens by linking back to the two needs from the introduction (repetitions, motivation).

## V. Conclusion
- OK. "lower latency" → "a shorter delay" (same term as in the text).

## Abstract (done last)
- Removed the AI sentence. Added "In tests with one healthy participant" so the scope is clear. Each sentence now goes: problem → idea → system → modes → results.

## Page count
Main text runs until the Conclusion in the left column of page 5 (≈ 4.4 pages; the 4-page minimum is met). The Acknowledgment, AI Use Statement and References follow.

## Follow-up: pointers to the AI Use Statement
- Methods, end of E. Software verification: one sentence pointing to the AI Use Statement (how the AI was used and checked).
- Discussion, end of Limitations: one sentence pointing to the AI mistake in the AI Use Statement.
- Main text now ends at the top of the right column on page 5 (≈ 4.5 pages).

## Follow-up 2: AI back in Methods and Discussion (not in the abstract)
- Methods II-E is now "Software development and verification": Claude Code wrote the code, tests and plots, and the subsection describes how its output was checked.
- Discussion has a paragraph "AI-assisted development" with the left/right-label mistake and the lesson from it.
- The AI Use Statement is shortened to a disclosure (code, plus drafting and editing of the text) that points to II-E.
- Abstract: no AI mention.
- Main text ends in the middle of the right column on page 5 (≈ 4.7 pages).

## Source check in Chrome (2026-12-17)
All 11 references were opened at the source (PubMed, Cochrane Library, Springer, arXiv, author page, GitHub, IEEE Spectrum). Bibliographic data matches.
Text corrections made after reading the sources:
- [2] Kwakkel: "prospective" removed (the abstract doesn't say so).
- [5] Neibling: the barriers sentence was replaced by the abstract finding (adherence is lower with more frequent sessions or longer programs).
- [6] Laver: added that VR was not better than conventional therapy (only better when added to usual care).
- [8] Spectrum: author Evan Ackerman confirmed in the byline. The page shows no date, so the reference says 2012 (from NPR coverage dated 27 Jun 2012).
- [9] AmazingHand: access date added. The repo confirms 8 DoF, 4 fingers, 2 SCS0009 per finger (flexion and abduction).
Couldn't open in Chrome (bot check, not bypassed): dblp, HAL, PubMed search. Checked through other sources instead (the authors' page for [11], the direct PubMed article pages).

## Mimic data found in the earlier chat "Webcam hand-mimic demo for AmazingHand" (2026-12-06, local time)
A live `camera_hand.py` run with the robot (terminal summary pasted into the chat; no CSV was written):
828 frames in 29.9 s = 27.7 FPS · 396 finger commands (13.2/s) · set_pose mean 4.63 ms, max 10.38 ms · q → safe stop open in 0.17 s, torque off.
On 2026-12-08 you wrote that the hand mimicking "worked great". The checkpoint 6 yes/no checks (dry run, single fingers, hand lost, 5-minute run) were never answered in that chat.
Added to the paper: Methods (speed 3, 2° dead band), protocol T3b, and Results subsection "Mimic mode on the robot".

## Teammates' branches on GitHub (fetched 2026-12-17)
- `Alex-Changes` (Alexander Nichols, Dec 8–10): sideways finger motion in mimic (`camera_hand_lateral.py`), better webcam capture. No log files.
- `diyapanchamia3012` (Diya, Dec 8–11): sideways "wagging" in mimic (`lateral_mimic.py`, `palm_geometry.py`), angle control UI, an exercise coach, a Simon Says game, a grasp bench test, and **logs**: `hand_mimic/results/angle_test_com4/` (index and middle finger, θ1 = 0/30/60°, speeds 1–4, two runs on Dec 11 on COM4 / Windows).
Added to the paper: Methods description of the sideways mapping (from `lateral_mimic.py`), test T1b, a Results paragraph and Table (settling time; all 48 settled, final error ≤ 0.63°, mean 0.34°, runs differ ≤ 10.5 ms).
