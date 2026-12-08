"""Rock paper scissors: PURE game logic (no cv2, no servos, no real clock).

Everything here is driven by the caller's timestamps, so it can be unit-tested with a fake
clock (tools/test_rps_logic.py). Design decisions D1-D5 are in TASK_RPS.md.

- classify(curls)          my hand's curls -> "rock" | "paper" | "scissors" | "unclear"
- winner(user, robot)      -> "user" | "robot" | "tie";  COUNTER[x] beats x
- FairStrategy             picks at random at countdown start, with a commit/reveal hash
- RiggedStrategy           holds rock, answers my locked throw with COUNTER[throw]
- Round                    the game state machine; update(t, gesture, start) -> list of Action

Robot actions returned by Round.update (rps_game.py turns them into HandDriver calls):
  Action("ready")            go to rock (slow): entering READY
  Action("pump", beat)       one fist squeeze on countdown beat 0, 1, 2
  Action("throw", gesture)   show the robot's throw (fast)
  Action("open")             open slowly: match over or idle
"""
import hashlib
import hmac
import secrets
from dataclasses import dataclass

GESTURES = ("rock", "paper", "scissors")
UNCLEAR = "unclear"
COUNTER = {"rock": "paper", "paper": "scissors", "scissors": "rock"}   # COUNTER[x] beats x
BEATS = {"rock": "scissors", "paper": "rock", "scissors": "paper"}     # x beats BEATS[x]

# ---------------------------------------------------------------- classifier
CLOSED_T = 0.6   # curl above this = finger closed
OPEN_T = 0.35    # curl below this = finger open
CLASSIFY_FINGERS = ("index", "middle", "ring")   # thumb ignored at first (unreliable in scissors)


def classify(curls):
    """curls: {finger: curl 0..1 or None}. Uses index, middle, ring only.
    rock = all closed, paper = all open, scissors = index + middle open and ring closed.
    Anything else (half-bent, missing finger) -> "unclear"."""
    if not curls:
        return UNCLEAR
    vals = [curls.get(f) for f in CLASSIFY_FINGERS]
    if any(v is None for v in vals):
        return UNCLEAR
    i, m, r = vals
    closed = [v > CLOSED_T for v in vals]
    opened = [v < OPEN_T for v in vals]
    if all(closed):
        return "rock"
    if all(opened):
        return "paper"
    if i < OPEN_T and m < OPEN_T and r > CLOSED_T:
        return "scissors"
    return UNCLEAR


def winner(user, robot):
    if user not in GESTURES or robot not in GESTURES:
        raise ValueError(f"not a gesture: {user!r} / {robot!r}")
    if user == robot:
        return "tie"
    return "user" if BEATS[user] == robot else "robot"


# ---------------------------------------------------------------- commit / reveal
def commit_hash(choice, nonce):
    """Full SHA-256 hex of 'choice:nonce'. The screen shows only the first 8 characters."""
    return hashlib.sha256(f"{choice}:{nonce}".encode()).hexdigest()


def verify_commit(digest, choice, nonce):
    return hmac.compare_digest(digest, commit_hash(choice, nonce))


@dataclass
class Commitment:
    digest: str          # published at countdown start
    choice: str = None   # revealed after the round
    nonce: str = None

    @property
    def short(self):
        return self.digest[:8]


# ---------------------------------------------------------------- strategies
class FairStrategy:
    """Chooses BEFORE the throw window. choose() takes no argument about my hand, and
    react() never changes the throw, so the robot cannot use what the camera sees."""
    name = "fair"

    def __init__(self, rng=None):
        self._rng = rng or secrets.SystemRandom()
        self.choice = self.nonce = None

    def choose(self):
        return self._rng.choice(GESTURES)

    def begin_round(self):
        """Called at countdown start. Returns (planned throw, Commitment with digest only)."""
        self.choice = self.choose()
        self.nonce = secrets.token_hex(16)   # 128-bit nonce
        return self.choice, Commitment(commit_hash(self.choice, self.nonce))

    def react(self, user_throw):   # noqa: ARG002 - fair: my throw is ignored by design
        return None

    def reveal(self, commitment):
        commitment.choice, commitment.nonce = self.choice, self.nonce
        return commitment


class RiggedStrategy:
    """Holds rock through the countdown, then answers my locked throw with the counter."""
    name = "rigged"

    def begin_round(self):
        return None, None

    def react(self, user_throw):
        return COUNTER[user_throw]

    def reveal(self, commitment):
        return commitment


# ---------------------------------------------------------------- state machine
IDLE, READY, COUNTDOWN, THROW_WINDOW, RESULT, MATCH_OVER = (
    "IDLE", "READY", "COUNTDOWN", "THROW_WINDOW", "RESULT", "MATCH_OVER")


@dataclass
class Action:
    kind: str            # ready | pump | throw | open
    arg: object = None


@dataclass
class RoundRecord:
    """One played round (scored or not); one CSV row in rps_game.py."""
    n: int
    mode: str
    t_countdown: float
    t_shoot: float
    t_chosen: float = None        # fair: when the robot chose (countdown start)
    commitment: Commitment = None
    robot_planned: str = None     # fair: choice; rigged: None until my throw locks
    t_first_window_frame: float = None
    user: str = None              # my locked throw
    t_lock: float = None
    robot: str = None             # robot's final throw
    t_throw_cmd: float = None     # when Action("throw") was returned
    outcome: str = None           # user | robot | tie | again
    reason: str = ""              # why "again": no throw / hand lost
    scored: bool = False


@dataclass
class Settings:
    beat: float = 0.7             # s per beat (D1: 0.5 felt too fast in checkpoint 3, 0.7 chosen)
    window_before: float = 0.1    # throw window starts at SHOOT - this
    window_after: float = 0.6     # ... and ends at SHOOT + this
    stable_frames: int = 3        # same gesture this many frames in a row = locked
    rock_confirm: float = 0.25    # rock only counts at/after SHOOT + this (D2; ch. 3: p95 of paper/
                                  # scissors lock = 172 ms; 150-250 ms all 59/60, 0 wrong; 250 chosen)
    fair_throw: str = "lock"      # fair: when the robot shows its (sealed) choice. "lock" = when my throw
                                  # locks, like rigged (D3 changed after live run 1: the robot moved
                                  # 249 ms before SHOOT and I could see it); "shoot" = land at SHOOT
    robot_lead: float = 0.0       # fair_throw "shoot" only: start the throw this early (ch. 2)
    hold_fist: float = 1.0        # hold rock this long in READY to start (D1)
    result_min: float = 1.5       # result on screen at least this long (D1)
    match_over_min: float = 3.0   # match-over screen at least this long
    lost_abort: float = 0.5       # hand missing this long in the countdown -> replay (D5)
    idle_after: float = 5.0       # no hand this long -> IDLE, robot opens (D5)
    first_to: int = 3             # match: first to N wins (D5)


class Round:
    """IDLE -> READY -> COUNTDOWN -> THROW_WINDOW -> RESULT -> (READY | MATCH_OVER).

    Call update(t, gesture, start=False) once per camera frame.
      gesture: "rock" | "paper" | "scissors" | "unclear", or None when no hand is seen
      start:   True when Space was pressed
    Returns a list of Action (empty = robot does nothing new).
    """

    def __init__(self, strategy, settings=None):
        self.strategy = strategy
        self.s = settings or Settings()
        self.state = IDLE
        self.t_state = None
        self.score = {"user": 0, "robot": 0, "tie": 0}
        self.history = []
        self.current = None
        self.match_winner = None
        self.last_hand_t = None
        self._fist_since = None
        self._armed = True            # may a fist hold start the next round?
        self._run_gesture, self._run_len = None, 0
        self._pending_throw = None    # (time to send, gesture) for fair mode

    # ---- helpers
    @property
    def mode(self):
        return self.strategy.name

    def set_strategy(self, strategy):
        if self.state in (COUNTDOWN, THROW_WINDOW):
            raise RuntimeError("cannot switch mode during a round")
        self.strategy = strategy

    def _go(self, state, t):
        self.state, self.t_state = state, t

    @property
    def match_decided(self):
        return max(self.score["user"], self.score["robot"]) >= self.s.first_to

    def _new_match(self):
        self.score = {"user": 0, "robot": 0, "tie": 0}
        self.match_winner = None

    @property
    def armed(self):
        """May a fist hold start the next round? False right after I threw rock (D1)."""
        return self._armed

    def hold_progress(self, t):
        """0..1 progress of the fist hold in READY (for the progress ring)."""
        if self.state != READY or not self._armed or self._fist_since is None:
            return 0.0
        return min(1.0, (t - self._fist_since) / self.s.hold_fist)

    def shoot_time(self):
        return self.current.t_shoot if self.current else None

    def beat_word(self, t):
        """ROCK / PAPER / SCISSORS / SHOOT! for the screen during the countdown."""
        if self.state not in (COUNTDOWN, THROW_WINDOW) or self.current is None:
            return ""
        k = int((t - self.current.t_countdown) // self.s.beat)
        return ("ROCK", "PAPER", "SCISSORS", "SHOOT!")[max(0, min(3, k))]

    # ---- main entry
    def update(self, t, gesture, start=False):
        acts = []
        if self.t_state is None:
            self.t_state = t
        hand = gesture is not None
        if hand:
            self.last_hand_t = t

        # fair mode: send the pre-chosen throw when its time comes, in any state
        if self._pending_throw and t >= self._pending_throw[0]:
            acts.append(Action("throw", self._pending_throw[1]))
            self.current.t_throw_cmd = t
            self._pending_throw = None

        # 5 s without a hand -> IDLE (any state except IDLE). An unfinished match keeps its score;
        # a finished one (someone reached first_to) is reset, so no round is added to it.
        if self.state != IDLE and not hand and self.last_hand_t is not None \
                and t - self.last_hand_t >= self.s.idle_after:
            if self.state in (COUNTDOWN, THROW_WINDOW):
                self._finish_again(t, "hand lost")
            if self.match_decided:
                self._new_match()
            self._go(IDLE, t)
            self._pending_throw = None
            acts.append(Action("open"))
            return acts

        handler = getattr(self, "_" + self.state.lower())
        acts += handler(t, gesture, start)
        return acts

    # ---- states
    def _idle(self, t, gesture, start):
        if gesture is not None or start:
            return self._enter_ready(t, armed=True)
        return []

    def _enter_ready(self, t, armed):
        self._go(READY, t)
        self._armed = armed
        self._fist_since = None
        return [Action("ready")]

    def _ready(self, t, gesture, start):
        if gesture is not None and gesture != "rock" and gesture != UNCLEAR:
            self._armed = True       # hand left rock since the last throw (D1)
        if start:
            return self._start_countdown(t)
        if gesture == "rock" and self._armed:
            if self._fist_since is None:
                self._fist_since = t
            if t - self._fist_since >= self.s.hold_fist:
                return self._start_countdown(t)
        else:
            self._fist_since = None
        return []

    def _start_countdown(self, t):
        self._go(COUNTDOWN, t)
        planned, commitment = self.strategy.begin_round()
        rec = RoundRecord(n=len(self.history) + 1, mode=self.mode, t_countdown=t,
                          t_shoot=t + 3 * self.s.beat, commitment=commitment,
                          robot_planned=planned)
        if planned is not None:
            rec.t_chosen = t
            if self.s.fair_throw == "shoot":
                self._pending_throw = (max(t, rec.t_shoot - self.s.robot_lead), planned)
        self.current = rec
        self._run_gesture, self._run_len = None, 0
        self._fist_since = None
        acts = [Action("pump", 0)]
        self._beats_done = 1
        return acts

    def _countdown_common(self, t, gesture):
        """Pumps on beats 0-2, abort if the hand is lost. Returns (actions, aborted)."""
        acts = []
        rec = self.current
        while self._beats_done < 3 and t >= rec.t_countdown + self._beats_done * self.s.beat:
            acts.append(Action("pump", self._beats_done))
            self._beats_done += 1
        if gesture is None and self.last_hand_t is not None \
                and t - max(self.last_hand_t, rec.t_countdown) >= self.s.lost_abort:
            self._finish_again(t, "hand lost")
            return acts, True
        return acts, False

    def _countdown(self, t, gesture, start):
        acts, aborted = self._countdown_common(t, gesture)
        if aborted:
            return acts
        if t >= self.current.t_shoot - self.s.window_before:
            self._go(THROW_WINDOW, t)
            acts += self._throw_window(t, gesture, start)
        return acts

    def _throw_window(self, t, gesture, start):
        rec = self.current
        acts, aborted = self._countdown_common(t, gesture)
        if aborted:
            return acts
        if rec.t_first_window_frame is None:
            rec.t_first_window_frame = t
        # stable run of the same clear gesture
        if gesture in GESTURES and gesture == self._run_gesture:
            self._run_len += 1
        elif gesture in GESTURES:
            self._run_gesture, self._run_len = gesture, 1
        else:
            self._run_gesture, self._run_len = None, 0
        g = self._run_gesture
        if g and self._run_len >= self.s.stable_frames:
            if g != "rock" or t >= rec.t_shoot + self.s.rock_confirm:
                return acts + self._lock(t, g)
        if t >= rec.t_shoot + self.s.window_after:
            self._finish_again(t, "no throw")
        return acts

    def _lock(self, t, user):
        rec = self.current
        rec.user, rec.t_lock = user, t
        acts = []
        answer = self.strategy.react(user)
        if answer is not None:              # rigged: answer now
            rec.robot = answer
            rec.t_throw_cmd = t
            acts.append(Action("throw", answer))
        else:                               # fair: the choice made (and sealed) at countdown start;
            rec.robot = rec.robot_planned   # my throw only decides WHEN it is shown, never WHICH
            if self.s.fair_throw == "lock":
                rec.t_throw_cmd = t
                acts.append(Action("throw", rec.robot))
        rec.commitment = self.strategy.reveal(rec.commitment)
        rec.outcome = winner(user, rec.robot)
        rec.scored = True
        self.score[rec.outcome] += 1
        self.history.append(rec)
        self._armed = user != "rock"        # after a rock throw I must leave rock first
        self._go(RESULT, t)
        return acts

    def _finish_again(self, t, reason):
        rec = self.current
        self._pending_throw = None          # fair: aborted before the throw was sent -> don't send
        rec.outcome, rec.reason, rec.scored = "again", reason, False
        rec.commitment = self.strategy.reveal(rec.commitment)
        if rec.robot is None:
            rec.robot = rec.robot_planned or "rock"
        self.history.append(rec)
        self._armed = True
        self._go(RESULT, t)

    def _result(self, t, gesture, start):
        if gesture is not None and gesture not in ("rock", UNCLEAR):
            self._armed = True
        if t - self.t_state < self.s.result_min:
            return []
        if self.match_decided:
            self.match_winner = "user" if self.score["user"] > self.score["robot"] else "robot"
            self._go(MATCH_OVER, t)
            self._armed = False             # new match only after my hand leaves rock (or Space)
            return [Action("open")]
        return self._enter_ready(t, armed=self._armed)

    def _match_over(self, t, gesture, start):
        if gesture is not None and gesture not in ("rock", UNCLEAR):
            self._armed = True
        if t - self.t_state >= self.s.match_over_min and (self._armed or start):
            self._new_match()
            return self._enter_ready(t, armed=True)
        return []
