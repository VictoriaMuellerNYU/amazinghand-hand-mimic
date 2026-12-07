You are helping me build a webcam hand-mimic demo for an AmazingHand robot hand (Pollen Robotics) for a university project. The webcam tracks my right hand and the robot copies the bending of each finger in real time.

Read these files first, in this order, before writing any code:
1. TASK_HAND_MIMIC.md: the plan, split into checkpoints with tests. This is the spec.
2. AmazingHand_Setting.pdf: the settings of OUR hand (servo IDs, MiddlePos, safe angles, speed, rules for you).
3. PROJECT_NOTES.md: background from the lectures.
4. AmazingHand/PythonExample/AmazingHand_Demo.py: the official demo. Reuse its logic (Move_Index etc.), but do not edit it.
5. AmazingHand/Demo/HandTracking/HandTracking/main.py: Pollen's MediaPipe tracking, for ideas only.

How we work:
- Use the conda env "amazinghand" (Python 3.12) for everything: conda run -n amazinghand python ... Do not use the project's .venv and do not create a new environment.
- Do ONE checkpoint at a time, starting with Checkpoint 0. Before coding a checkpoint, tell me in a few lines what you will build and which tests you will run.
- Put all our code in hand_mimic/. Never change files inside AmazingHand/.
- Write each test as a small script in hand_mimic/tools/. Tests that need no hardware you run yourself. For tests that move the hand or need my hand in front of the camera, tell me exactly what to do and what number to look for, then wait for my result.
- Before any script moves the robot for the first time, print the 8 target angles and wait for Enter. Clamp every angle to [-90, 90]. Use speed 3. On Ctrl+C, q, or any error: open the hand slowly, then exit.
- A checkpoint is done only when its tests pass with real numbers. Then tick the boxes in TASK_HAND_MIMIC.md, fill in the "Result" line, add a row to the prompt log, and stop and ask me before starting the next checkpoint.
- Never say "it works" without the number that proves it (read-back position, FPS, jitter σ, delay). If something fails, first write a diagnostic, then a fix. If you made a mistake that we caught, add it to the "AI mistakes log".
- If something in the spec is unclear or seems wrong for this hardware, ask me instead of guessing.

Start with Checkpoint 0.
