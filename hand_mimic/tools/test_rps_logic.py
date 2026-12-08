"""Checkpoint 0 (RPS) unit tests: rps_logic with a fake clock. No camera, no robot.

Run:  hand_mimic/run.sh hand_mimic/tools/test_rps_logic.py

Note: the fairness test uses the REAL random source (secrets), as the game does. A uniformity
test at p > 0.01 therefore fails by pure chance about 1 run in 100; re-run once if only that fails.
"""
import inspect
import math
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rps_logic import (COUNTER, GESTURES, IDLE, MATCH_OVER, READY, RESULT, UNCLEAR,  # noqa: E402
                       FairStrategy, RiggedStrategy, Round, Settings, classify, commit_hash,
                       verify_commit, winner)

FPS = 28.0
DT = 1.0 / FPS
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}")


class Sim:
    """Feeds a Round one frame every DT seconds and records every action with its time."""

    def __init__(self, strategy, settings=None, t0=100.0):
        self.r = Round(strategy, settings)
        self.t = t0
        self.actions = []   # (t, Action)

    def step(self, gesture, start=False):
        acts = self.r.update(self.t, gesture, start)
        self.actions += [(self.t, a) for a in acts]
        self.t += DT
        return acts

    def run(self, seconds, gesture_fn, start_first=False):
        """gesture_fn(t) -> gesture; runs for `seconds` of fake time."""
        end = self.t + seconds
        first = True
        while self.t < end:
            self.step(gesture_fn(self.t), start=start_first and first)
            first = False

    def until(self, cond, gesture_fn, max_s=30.0):
        end = self.t + max_s
        while not cond() and self.t < end:
            self.step(gesture_fn(self.t))
        return cond()

    def play_round(self, throw_fn, start_with_space=True):
        """From READY: start the countdown, then gesture = throw_fn(t - t_shoot) until the result.
        Returns the RoundRecord."""
        n = len(self.r.history)
        self.step("rock", start=start_with_space)
        if not start_with_space:
            self.until(lambda: self.r.current is not None and self.r.state != READY, lambda t: "rock")
        shoot = self.r.current.t_shoot
        self.until(lambda: len(self.r.history) > n, lambda t: throw_fn(t - shoot), max_s=5)
        if len(self.r.history) != n + 1:
            raise AssertionError(f"no round was played (state {self.r.state})")
        return self.r.history[-1]

    def to_ready(self, gesture="paper"):
        """Wait (showing a non-rock gesture) until READY (passes through MATCH_OVER if needed)."""
        if not self.until(lambda: self.r.state == READY, lambda t: gesture):
            raise AssertionError(f"never got to READY (state {self.r.state})")


def throw_at(gesture, at=0.0, before="rock"):
    """rock until SHOOT + at, then `gesture`."""
    return lambda dt: before if dt < at else gesture


def test_winner():
    table = {("rock", "scissors"): "user", ("rock", "paper"): "robot", ("rock", "rock"): "tie",
             ("paper", "rock"): "user", ("paper", "scissors"): "robot", ("paper", "paper"): "tie",
             ("scissors", "paper"): "user", ("scissors", "rock"): "robot",
             ("scissors", "scissors"): "tie"}
    ok = all(winner(u, r) == w for (u, r), w in table.items())
    check("winner correct for all 9 combinations", ok and len(table) == 9)
    check("COUNTER[x] beats x for all 3", all(winner(COUNTER[x], x) == "user" for x in GESTURES),
          f"{COUNTER}")


def test_classifier():
    def c(i, m, r, th=0.5):
        return {"index": i, "middle": m, "ring": r, "thumb": th}
    clean = {"rock": c(1, 1, 1), "paper": c(0, 0, 0), "scissors": c(0, 0, 1)}
    check("clean rock / paper / scissors", all(classify(v) == k for k, v in clean.items()))
    near = {"rock": c(0.9, 0.85, 0.95), "paper": c(0.1, 0.05, 0.2), "scissors": c(0.1, 0.2, 0.9)}
    check("realistic noisy poses (0.05-0.2 off)", all(classify(v) == k for k, v in near.items()))
    check("thumb is ignored (scissors with thumb open or closed)",
          classify(c(0, 0, 1, 0.0)) == classify(c(0, 0, 1, 1.0)) == "scissors")
    half = [c(0.5, 0.5, 0.5), c(0.5, 0, 1), c(0, 0.5, 1), c(0, 0, 0.5), c(1, 1, 0.5), c(1, 0, 1),
            c(0, 1, 1), c(1, 1, 0), c(0.45, 0.45, 0.45), c(0.6, 0.6, 0.6)]
    got = [classify(h) for h in half]
    check("half-bent / mixed values -> unclear (10 cases)", all(g == UNCLEAR for g in got), f"{got}")
    check("missing finger or no curls -> unclear",
          classify({"index": 0, "middle": 0, "ring": None}) == UNCLEAR and classify(None) == UNCLEAR)


def test_fair():
    check("FairStrategy.choose takes no argument about my hand",
          list(inspect.signature(FairStrategy.choose).parameters) == ["self"])
    # choose() is called before the first throw-window frame, in every round
    calls = []
    fs = FairStrategy()
    orig = fs.choose
    sim = Sim(fs)

    def spy():
        calls.append(sim.t)
        return orig()
    fs.choose = spy
    sim.step("paper")   # IDLE -> READY
    rnd = random.Random(1)
    ok_order, verified, n = True, True, 0
    for _ in range(50):
        sim.to_ready()
        g = rnd.choice(GESTURES)
        rec = sim.play_round(throw_at(g, rnd.uniform(-0.1, 0.2)))
        n += 1
        t_choose = calls[-1]
        if not (rec.t_chosen == t_choose and rec.t_first_window_frame is not None
                and t_choose < rec.t_first_window_frame):
            ok_order = False
        c = rec.commitment
        verified &= verify_commit(c.digest, c.choice, c.nonce) and c.choice == rec.robot_planned
    check("choose() called before the first throw-window frame (50 rounds)", ok_order and len(calls) == n,
          f"(choose calls {len(calls)}, rounds {n})")
    check("commitment hash checks out after the reveal (50 rounds)", verified)
    c = sim.r.history[-1].commitment
    other = next(g for g in GESTURES if g != c.choice)
    check("a changed choice does NOT verify", not verify_commit(c.digest, other, c.nonce)
          and len(c.digest) == 64 and len(c.nonce) == 32, "(64-hex SHA-256, 128-bit nonce)")
    check("commit_hash is deterministic", commit_hash("rock", "ab") == commit_hash("rock", "ab"))

    # D3 (after live run 1): the fair throw is shown when my throw locks, and it is the sealed choice
    ok_all, info = True, []
    for user in GESTURES * 3:
        sim = Sim(FairStrategy())
        sim.step("paper")
        rec = sim.play_round(throw_at(user, 0.0))
        thr = [(t, a.arg) for t, a in sim.actions if a.kind == "throw"]
        ok = (len(thr) == 1 and thr[0][0] == rec.t_lock and thr[0][1] == rec.robot_planned == rec.robot
              and rec.t_throw_cmd == rec.t_lock and verify_commit(rec.commitment.digest, rec.robot,
                                                                  rec.commitment.nonce))
        ok_all &= ok
        info.append(f"{user}->{rec.robot}")
    check("fair (default): no robot move before my throw locks; it then shows the committed choice",
          ok_all, f"({', '.join(info)})")
    sim = Sim(FairStrategy())
    sim.step("paper")
    rec = sim.play_round(lambda dt: "rock" if dt < 0 else "unclear")   # fist, then no clear throw
    check("fair, no throw -> 'again' and the robot never moves", rec.outcome == "again"
          and not any(a.kind == "throw" for _, a in sim.actions), f"({rec.reason})")

    # old D3 option: robot throw is sent at SHOOT - robot_lead
    sim = Sim(FairStrategy(), Settings(robot_lead=0.2, fair_throw="shoot"))
    sim.step("paper")
    rec = sim.play_round(throw_at("paper", 0.0))
    t_throw = [t for t, a in sim.actions if a.kind == "throw"]
    lag = t_throw[0] - (rec.t_shoot - 0.2) if t_throw else None
    check("fair_throw='shoot': throw sent at SHOOT - robot_lead (within 1 frame)", t_throw and 0 <= lag < DT + 1e-9,
          f"(lag {lag * 1000:.1f} ms)" if lag is not None else "(no throw action)")

    # distribution of 30 000 choices
    fs = FairStrategy()
    counts = {g: 0 for g in GESTURES}
    N = 30000
    for _ in range(N):
        counts[fs.choose()] += 1
    exp = N / 3
    chi2 = sum((v - exp) ** 2 / exp for v in counts.values())
    p = math.exp(-chi2 / 2)   # exact chi-square survival function for 2 degrees of freedom
    pct = {g: 100 * v / N for g, v in counts.items()}
    check("30 000 choices: each 33.3 % +- 1 %", all(abs(v - 100 / 3) <= 1 for v in pct.values()),
          "(" + ", ".join(f"{g} {v:.2f} %" for g, v in pct.items()) + ")")
    check("chi-square vs uniform p > 0.01", p > 0.01, f"(chi2 {chi2:.2f}, p {p:.3f})")


def test_rigged():
    sim = Sim(RiggedStrategy(), Settings(first_to=10**9))
    sim.step("paper")
    rnd = random.Random(2)
    scored = won = 0
    for _ in range(3000):
        sim.to_ready()
        g = rnd.choice(GESTURES)
        rec = sim.play_round(throw_at(g, rnd.uniform(-0.1, 0.25)))
        if rec.scored:
            scored += 1
            won += rec.outcome == "robot"
    check("rigged wins 100 % of scored rounds with a clear throw", scored == 3000 and won == scored,
          f"({won} / {scored} won, 3000 played)")
    # scissors -> robot answers rock, which it already holds
    sim = Sim(RiggedStrategy())
    sim.step("paper")
    rec = sim.play_round(throw_at("scissors", 0.0))
    check("rigged: my scissors -> robot rock, sent at the lock frame",
          rec.robot == "rock" and rec.t_throw_cmd == rec.t_lock)


def test_state_machine():
    # no throw -> again, not scored
    sim = Sim(FairStrategy())
    sim.step("paper")
    rec = sim.play_round(lambda dt: UNCLEAR if dt > -0.2 else "rock")
    check("no throw in window -> 'again', not scored",
          rec.outcome == "again" and not rec.scored and rec.reason == "no throw"
          and sum(sim.r.score.values()) == 0, f"({rec.outcome}, {rec.reason})")

    # rock from the countdown counts only after SHOOT + 0.35
    sim = Sim(RiggedStrategy())
    sim.step("paper")
    rec = sim.play_round(lambda dt: "rock")
    dt_lock = rec.t_lock - rec.t_shoot
    rc = sim.r.s.rock_confirm
    check(f"held rock locks only at/after SHOOT + {rc} s (rock deadline)", rec.user == "rock" and rc <= dt_lock < rc + DT,
          f"(locked at SHOOT + {dt_lock * 1000:.0f} ms)")
    # paper at SHOOT locks after 3 frames, long before 0.35
    sim = Sim(RiggedStrategy())
    sim.step("paper")
    rec = sim.play_round(throw_at("paper", 0.0))
    dt_lock = rec.t_lock - rec.t_shoot
    check("paper at SHOOT locks after 3 stable frames", rec.user == "paper" and dt_lock < 3 * DT + 1e-9,
          f"(SHOOT + {dt_lock * 1000:.0f} ms)")
    # rock -> scissors shortly before the rock deadline: rock did not lock early, scissors wins
    sim = Sim(RiggedStrategy())
    sim.step("paper")
    late = sim.r.s.rock_confirm - 3 * DT - 0.01
    rec = sim.play_round(throw_at("scissors", late))
    check(f"late change from rock to scissors (SHOOT + {late * 1000:.0f} ms) -> scissors", rec.user == "scissors")
    # 2 frames of scissors are not enough
    sim = Sim(RiggedStrategy())
    sim.step("paper")
    rec = sim.play_round(lambda dt: "scissors" if 0 <= dt < 2 * DT else ("paper" if dt >= 2 * DT else "rock"))
    check("2-frame scissors blip is not locked (paper is)", rec.user == "paper")

    # change after lock changes nothing
    sim = Sim(FairStrategy())
    sim.step("paper")
    rec = sim.play_round(lambda dt: "rock" if dt < 0 else ("paper" if dt < 0.15 else "scissors"))
    check("changing my hand after lock-in changes nothing", rec.user == "paper" and sim.r.state == RESULT)

    # pumps on beats 0, 1, 2
    sim = Sim(RiggedStrategy())
    sim.step("paper")
    rec = sim.play_round(throw_at("paper", 0.0))
    pumps = [(t - rec.t_countdown, a.arg) for t, a in sim.actions if a.kind == "pump"]
    beat = sim.r.s.beat
    ok = [b for _, b in pumps] == [0, 1, 2] and all(0 <= dt - beat * b < DT + 1e-9 for dt, b in pumps)
    check(f"3 pumps on beats 0 / {beat:g} / {2 * beat:g} s; SHOOT at {3 * beat:g} s",
          ok and math.isclose(rec.t_shoot - rec.t_countdown, 3 * beat), f"({[(round(dt, 3), b) for dt, b in pumps]})")

    # first to 3 ends the match; opens; new match after leaving rock
    sim = Sim(RiggedStrategy())
    sim.step("paper")
    for _ in range(3):
        sim.to_ready()
        sim.play_round(throw_at("paper", 0.0))
    sim.run(1.6, lambda t: "paper")
    opened = any(a.kind == "open" for _, a in sim.actions)
    check("first to 3 ends the match (robot 3:0), robot opens",
          sim.r.state == MATCH_OVER and sim.r.match_winner == "robot" and opened, f"(score {sim.r.score})")
    sim.run(3.5, lambda t: "paper")
    check("new match after the match-over screen: score reset, READY",
          sim.r.state == READY and sim.r.score == {"user": 0, "robot": 0, "tie": 0})

    # finished match, then hand away 5 s -> IDLE -> back: new match, not a 4th point (checkpoint 4 bug)
    sim = Sim(RiggedStrategy())
    sim.step("paper")
    for _ in range(3):
        sim.to_ready()
        sim.play_round(throw_at("paper", 0.0))
    sim.run(5.6, lambda t: "rock")      # result screen + 4 s MATCH_OVER, hand in view but a fist the
                                        # whole time (as in my log), so no new match starts
    s_over = sim.r.state
    sim.run(5.2, lambda t: None)
    s_away = sim.r.state
    sim.run(0.2, lambda t: "paper")
    check("match over (fist held) -> hand away 5 s -> IDLE -> hand back: score reset to 0:0, READY",
          s_over == MATCH_OVER and s_away == IDLE and sim.r.state == READY
          and sim.r.score == {"user": 0, "robot": 0, "tie": 0}, f"({s_over} -> {s_away} -> {sim.r.state}, {sim.r.score})")
    # same during the result screen of the deciding round
    sim = Sim(RiggedStrategy())
    sim.step("paper")
    for _ in range(3):
        sim.to_ready()
        sim.play_round(throw_at("paper", 0.0))
    sim.run(5.2, lambda t: None)
    check("deciding round's result -> hand away 5 s -> IDLE: score reset", sim.r.state == IDLE
          and sim.r.score == {"user": 0, "robot": 0, "tie": 0})
    # unfinished match keeps its score through IDLE
    sim = Sim(RiggedStrategy())
    sim.step("paper")
    sim.play_round(throw_at("paper", 0.0))
    sim.run(5.2, lambda t: None)
    sim.run(0.2, lambda t: "paper")
    check("unfinished match (0:1) keeps its score through IDLE", sim.r.score["robot"] == 1 and sim.r.state == READY)

    # 5 s without hand -> IDLE + open
    sim = Sim(FairStrategy())
    sim.step("paper")
    sim.run(4.9, lambda t: None)
    s1 = sim.r.state
    sim.run(0.2, lambda t: None)
    check("5 s without a hand -> IDLE and robot opens (not at 4.9 s)",
          s1 == READY and sim.r.state == IDLE and sim.actions[-1][1].kind == "open", f"(at 4.9 s: {s1})")

    # hand lost in the countdown -> again
    sim = Sim(FairStrategy())
    sim.step("paper")
    rec = sim.play_round(lambda dt: None if dt > -1.2 else "rock")
    check("hand lost 0.5 s in the countdown -> 'again', not scored, no robot throw",
          rec.outcome == "again" and rec.reason == "hand lost"
          and not any(a.kind == "throw" for _, a in sim.actions))

    # D1: fist hold starts a round; after a rock throw the fist hold is not armed
    sim = Sim(RiggedStrategy())
    sim.step("paper")
    sim.run(0.9, lambda t: "rock")
    s_09 = sim.r.state
    sim.run(0.2, lambda t: "rock")
    check("hold fist 1 s in READY starts the countdown (not at 0.9 s)",
          s_09 == READY and sim.r.current is not None and sim.r.state != READY)
    sim.until(lambda: sim.r.state == RESULT, lambda t: "rock")   # I threw rock
    sim.run(5, lambda t: "rock")                                 # keep holding the fist
    check("after a rock throw, keeping the fist does NOT start the next round",
          sim.r.state == READY and len(sim.r.history) == 1)
    sim.run(0.2, lambda t: "paper")
    sim.run(1.1, lambda t: "rock")
    check("after leaving rock once, fist 1 s starts the next round", sim.r.state not in (READY, RESULT))
    # Space starts
    sim = Sim(FairStrategy())
    sim.step("paper")
    sim.step("paper", start=True)
    check("Space in READY starts the countdown", sim.r.current is not None and sim.r.state != READY)


class RecDriver:
    """Fake HandDriver: records set_curls calls."""

    def __init__(self):
        self.calls = []

    def set_curls(self, curls, speed):
        self.calls.append((dict(curls), speed))
        return curls


def test_pose_mover():
    from rps_poses import POSES, PoseMover
    clock = [0.0]
    d = RecDriver()
    m = PoseMover(d, stagger=0.12, clock=lambda: clock[0])   # default late fingers: index, middle, ring
    m.show("paper", 3)
    check("first move (start unknown): one command, all 4 fingers, no stagger",
          len(d.calls) == 1 and set(d.calls[0][0]) == set(POSES["paper"]) and not m.busy)
    m.show("rock", 7)
    first = d.calls[-1][0]
    check("paper -> rock (default): thumb now, index/middle/ring held back",
          first == {"thumb": 1.0} and m.busy)
    clock[0] = 0.119
    early = m.update()
    clock[0] = 0.121
    sent = m.update()
    check("index/middle/ring sent together at +120 ms, not at +119 ms, same speed", not early and sent
          and d.calls[-1] == ({"index": 1.0, "middle": 1.0, "ring": 1.0}, 7) and not m.busy)
    n = len(d.calls)
    for a, b in (("rock", "paper"), ("rock", "scissors"), ("scissors", "rock"), ("scissors", "paper")):
        m.show(a, 7)
        m.update(t=1e9)
        k = len(d.calls)
        m.show(b, 7)
        if m.busy or len(d.calls) != k + 1 or set(d.calls[-1][0]) != set(POSES[b]):
            break
    else:
        b = None
    check("rock->paper, rock->scissors, scissors->rock, scissors->paper: one command, no stagger",
          b is None, f"(failed at {b})" if b else "")
    # paper -> scissors closes ring + thumb, not index: no stagger
    m.show("paper", 7)
    m.update(t=1e9)
    m.show("scissors", 7)
    check("paper -> scissors (index stays open): no stagger", not m.busy)
    # pump close: both close from 0.7 -> 1
    m.show("rock", 3)
    m.update(t=1e9)
    m.pump(0.3, 3)
    check("pump loosen (opening): no stagger", not m.busy)
    m.show("rock", 3, t=10.0)
    check("pump close at speed 3: NOT staggered (stagger only above speed 3)",
          not m.busy and set(d.calls[-1][0]) == set(POSES["rock"]))
    m.pump(0.3, 7)
    m.show("rock", 7, t=10.0)
    check("pump close at speed 7: staggered", m.busy and "index" not in d.calls[-1][0])
    m.update(t=1e9)
    m.show("paper", 3)
    m.show("rock", 3)
    check("paper -> rock at speed 3: one command", not m.busy and set(d.calls[-1][0]) == set(POSES["rock"]))
    # a new command cancels a waiting thumb
    m.show("paper", 7, t=10.05)
    check("new command while the index waits: waiting index dropped, new pose sent whole",
          not m.busy and set(d.calls[-1][0]) == set(POSES["paper"]) and m.update(t=11) is False)
    d2 = RecDriver()
    m2 = PoseMover(d2, 0.1, late=("index", "middle"), clock=lambda: 0.0)
    m2.show("paper")
    m2.show("rock", 7)
    check("late=(index, middle): thumb + ring first", d2.calls[-1][0] == {"thumb": 1.0, "ring": 1.0})
    d3 = RecDriver()
    m3 = PoseMover(d3, 0.0, late=("index", "middle", "ring"), late_speed=5, clock=lambda: 0.0)
    m3.show("paper")
    m3.show("rock", 7)
    check("stagger 0 + late_speed 5: thumb at 7 and the 3 fingers at 5, same moment",
          d3.calls[-2:] == [({"thumb": 1.0}, 7), ({"index": 1.0, "middle": 1.0, "ring": 1.0}, 5)]
          and not m3.busy)
    m3.show("paper", 7)
    m3.show("rock", 4)
    check("late_speed never makes a finger FASTER (speed 4 command -> 4, not 5)", d3.calls[-1][1] == 4)
    check("stagger 0 = old behaviour (one command)", (lambda m0: (m0.show("paper", 7), m0.show("rock", 7),
          not m0.busy and len(d0.calls) == 2))(PoseMover(d0 := RecDriver(), 0.0))[-1])


def test_action_player():
    from rps_logic import Action
    from rps_poses import POSES, PUMP_AMPLITUDE, ActionPlayer, VirtualHand
    vh = VirtualHand()
    p = ActionPlayer(vh, beat=0.7, clock=lambda: 0.0)
    p.handle(Action("ready"), t=0.0)
    check("ready -> rock at speed 3", vh.pose_name() == "rock" and vh.speed == 3)
    p.handle(Action("pump", 0), t=1.0)
    check(f"pump -> fist loosened to {1 - PUMP_AMPLITUDE:.1f} at speed 3",
          vh.pose_name() == "pump" and abs(vh.curls["index"] - (1 - PUMP_AMPLITUDE)) < 1e-9 and vh.speed == 3)
    p.update(t=1.34)
    early = vh.pose_name()
    p.update(t=1.351)
    check("pump closes back to rock after beat/2 (0.35 s), not before", early == "pump" and vh.pose_name() == "rock")
    p.handle(Action("pump", 1), t=2.0)
    p.handle(Action("throw", "paper"), t=2.1)
    p.update(t=3.0)
    check("throw cancels a pending pump close; throw at speed 7",
          vh.pose_name() == "paper" and vh.speed == 7 and p.last_throw == (2.1, "paper"))
    p.handle(Action("open"), t=4.0)
    check("open -> paper at speed 3", vh.pose_name() == "paper" and vh.speed == 3)
    # a full simulated round drives the player without errors and ends in the robot's throw
    sim = Sim(RiggedStrategy())
    vh2 = VirtualHand()
    p2 = ActionPlayer(vh2, beat=sim.r.s.beat)
    sim.step("paper")
    for t, a in sim.actions:
        p2.handle(a, t)
    n = len(sim.actions)
    rec = sim.play_round(throw_at("scissors", 0.0))
    for t, a in sim.actions[n:]:
        p2.handle(a, t)
        p2.update(t)
    check("rigged round: ready, 3 pumps, throw rock -> virtual hand shows rock",
          [a.kind for _, a in sim.actions] == ["ready", "pump", "pump", "pump", "throw"] and vh2.pose_name() == "rock",
          f"({[a.kind for _, a in sim.actions]})")



def test_live_hand():
    from rps_poses import POSES, LiveHand, PoseMover

    class Rec:                      # stands in for HandDriver: records set_curls calls
        def __init__(self):
            self.calls = []

        def set_curls(self, curls, speed):
            self.calls.append((dict(curls), speed))
            return curls

    d = Rec()
    now = [5.0]
    lh = LiveHand(PoseMover(d, clock=lambda: now[0]), clock=lambda: now[0])
    lh.set_curls(POSES["paper"], 3, t=5.0)
    check("live: command goes through PoseMover to the driver; t_write and pose kept for the screen",
          d.calls == [(POSES["paper"], 3)] and lh.t_write == 5.0 and lh.pose_name() == "paper")
    now[0] = 6.0
    lh.set_curls(POSES["rock"], 7, t=6.0)       # thumb + index close at speed 7 -> staggered
    late_waiting = lh.m.busy
    lh.update(6.05)
    mid = len(d.calls)
    lh.update(6.1)
    check("live: paper -> rock at speed 7 keeps the checkpoint-2 stagger (index/middle/ring 100 ms later)",
          late_waiting and mid == 2 and len(d.calls) == 3 and set(d.calls[2][0]) == {"index", "middle", "ring"}
          and lh.pose_name() == "rock", f"({d.calls})")
    import rps_game
    tg = rps_game.pose_targets("scissors")
    check("pose_targets(scissors): index/middle open (-35/35), ring/thumb closed (90/-90)",
          tg == {1: -35.0, 2: 35.0, 3: -35.0, 4: 35.0, 5: 90.0, 6: -90.0, 7: 90.0, 8: -90.0}, f"({tg})")
    w = rps_game.ReachWatch(1.0, "paper", {i: 0.0 for i in range(1, 9)})
    w.feed(1.04, {i: 1.0 for i in range(1, 9)})
    w.feed(1.08, {i: (-20.0 if i % 2 else 20.0) for i in range(1, 9)})
    w.feed(1.12, {i: (-31.0 if i % 2 else 31.0) for i in range(1, 9)})
    w.feed(1.16, {i: (-34.0 if i % 2 else 34.0) for i in range(1, 9)})
    check("ReachWatch: start = first read > 2 deg moved, reached = first read all within 5 deg",
          w.t_start == 1.08 and w.t_reached == 1.12, f"({w.t_start}, {w.t_reached})")


def main():
    for t in (test_winner, test_classifier, test_fair, test_rigged, test_state_machine, test_pose_mover,
              test_action_player, test_live_hand):
        print(f"\n--- {t.__name__}")
        t()
    print(f"\n{sum(results)} / {len(results)} pass")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
