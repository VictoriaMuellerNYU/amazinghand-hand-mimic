"""Game screen for rps_game.py: drawing only (no game logic, no servos, no camera).

Layout (1280 x 720):
    +------------------------------------------------------------------+
    |  FAIR  DRY RUN        YOU   2 : 1   ROBOT         first to 3 ... |  scoreboard
    +----------------------------------------------+-------------------+
    |                                              |  ROBOT  (pose)    |
    |   camera (my hand), big countdown / result   |  finger bars      |
    |   cards drawn on top of it                   |-------------------|
    |                                              |  YOU   (gesture)  |
    |        [ instruction pill ]                  |-------------------|
    |                                              |  commitment, keys |
    +----------------------------------------------+-------------------+

Text is drawn with a real font (Avenir Next / Helvetica Neue through Pillow) when available;
every text is rendered once and cached as an alpha mask, so a frame only blends small patches.
Falls back to OpenCV's Hershey font if Pillow or the fonts are missing.
"""
import math

import cv2
import numpy as np

from rps_logic import COUNTDOWN, IDLE, MATCH_OVER, READY, RESULT, THROW_WINDOW, verify_commit
from rps_poses import ROBOT_FINGERS

W, H = 1280, 720
TOP = 84                                   # scoreboard height
CAM = (24, TOP + 12, 832, 612)             # x, y, w, h of the camera view (4:3 -> 832 x 624, cropped)
SIDE_X, SIDE_W = 880, 376                  # right column


def bgr(hex_):
    hex_ = hex_.lstrip("#")
    r, g, b = (int(hex_[i:i + 2], 16) for i in (0, 2, 4))
    return (b, g, r)


BG = bgr("#11141B")
PANEL = bgr("#1B202B")
EDGE = bgr("#2A3140")
TEXT = bgr("#F2F4F8")
MUTED = bgr("#8A93A6")
DIM = bgr("#3A4254")
YOU = bgr("#2EC4B6")        # teal
ROBOT = bgr("#FF8A3D")      # orange
WIN = bgr("#3DDC84")
LOSE = bgr("#FF5C5C")
TIE = bgr("#B4BCCB")
AMBER = bgr("#FFC145")


# ---------------------------------------------------------------- text
_FONTS = {"bold": [("/System/Library/Fonts/Avenir Next.ttc", 0), ("/System/Library/Fonts/HelveticaNeue.ttc", 1)],
          "demi": [("/System/Library/Fonts/Avenir Next.ttc", 2), ("/System/Library/Fonts/HelveticaNeue.ttc", 10)],
          "regular": [("/System/Library/Fonts/Avenir Next.ttc", 5), ("/System/Library/Fonts/HelveticaNeue.ttc", 0)],
          "heavy": [("/System/Library/Fonts/Avenir Next.ttc", 8), ("/System/Library/Fonts/HelveticaNeue.ttc", 9)]}


class _Text:
    """Renders strings to cached float alpha masks; blends them onto the canvas in any colour."""

    def __init__(self):
        self.cache, self.fonts = {}, {}
        try:
            from PIL import Image, ImageDraw, ImageFont
            self.Image, self.ImageDraw, self.ImageFont = Image, ImageDraw, ImageFont
            self.pil = True
        except ImportError:
            self.pil = False

    def _font(self, weight, size):
        key = (weight, size)
        if key not in self.fonts:
            f = None
            for path, idx in _FONTS[weight]:
                try:
                    f = self.ImageFont.truetype(path, size, index=idx)
                    break
                except OSError:
                    continue
            self.fonts[key] = f
        return self.fonts[key]

    def mask(self, s, size, weight):
        key = (s, size, weight)
        m = self.cache.get(key)
        if m is not None:
            return m
        font = self._font(weight, size) if self.pil else None
        if font is not None:
            asc, desc = font.getmetrics()
            w = max(1, int(math.ceil(font.getlength(s))) + 2)
            img = self.Image.new("L", (w, asc + desc), 0)
            self.ImageDraw.Draw(img).text((1, 0), s, font=font, fill=255)
            m = np.asarray(img, dtype=np.float32)[..., None] / 255.0
        else:   # Hershey fallback, scaled so the cap height roughly matches `size`
            scale = size / 34.0
            th = max(1, int(size / 14))
            (tw, tht), base = cv2.getTextSize(s, cv2.FONT_HERSHEY_DUPLEX, scale, th)
            img = np.zeros((tht + base + 2 * th, tw + 2 * th), np.uint8)
            cv2.putText(img, s, (th, tht + th), cv2.FONT_HERSHEY_DUPLEX, scale, 255, th, cv2.LINE_AA)
            m = img.astype(np.float32)[..., None] / 255.0
        if len(self.cache) > 600:      # strings with nonces etc. change every round
            self.cache.clear()
        self.cache[key] = m
        return m

    def size(self, s, size, weight="demi"):
        m = self.mask(s, size, weight)
        return m.shape[1], m.shape[0]

    def draw(self, img, s, xy, size, color, weight="demi", anchor="lt", alpha=1.0):
        """anchor: horizontal l/c/r + vertical t/m (line box top / middle)."""
        if not s:
            return 0
        m = self.mask(s, size, weight)
        h, w = m.shape[:2]
        x, y = int(xy[0]), int(xy[1])
        if anchor[0] == "c":
            x -= w // 2
        elif anchor[0] == "r":
            x -= w
        if anchor[1] == "m":
            y -= h // 2
        x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + w, img.shape[1]), min(y + h, img.shape[0])
        if x1 <= x0 or y1 <= y0:
            return w
        a = m[y0 - y:y1 - y, x0 - x:x1 - x] * alpha
        roi = img[y0:y1, x0:x1]
        roi[:] = (roi * (1 - a) + np.array(color, np.float32) * a).astype(np.uint8)
        return w


TXT = _Text()


# ---------------------------------------------------------------- shapes
def rrect(img, x, y, w, h, r, color, alpha=1.0, border=None):
    """Filled rounded rectangle, optionally translucent, with an optional 1 px border colour."""
    x, y, w, h, r = int(x), int(y), int(w), int(h), int(min(r, w // 2, h // 2))
    x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + w, img.shape[1]), min(y + h, img.shape[0])
    if x1 <= x0 or y1 <= y0:
        return
    a = _rr_mask(w, h, r)[y0 - y:y1 - y, x0 - x:x1 - x]
    if alpha != 1.0:
        a = a * alpha
    roi = img[y0:y1, x0:x1]
    roi[:] = (roi * (1 - a) + np.array(color, np.float32) * a).astype(np.uint8)
    if border is not None:
        _rrect_outline(img, x, y, w, h, r, border)


_RR = {}


def _rr_mask(w, h, r):
    """Float alpha mask (h, w, 1) of a rounded rectangle, cached by size."""
    key = (w, h, r)
    a = _RR.get(key)
    if a is None:
        m = np.zeros((h, w), np.uint8)
        cv2.rectangle(m, (r, 0), (w - 1 - r, h - 1), 255, -1)
        cv2.rectangle(m, (0, r), (w - 1, h - 1 - r), 255, -1)
        for cx, cy in ((r, r), (w - 1 - r, r), (r, h - 1 - r), (w - 1 - r, h - 1 - r)):
            cv2.circle(m, (cx, cy), r, 255, -1, cv2.LINE_AA)
        a = (m.astype(np.float32) / 255.0)[..., None]
        if len(_RR) > 400:
            _RR.clear()
        _RR[key] = a
    return a


def _rrect_outline(img, x, y, w, h, r, color, th=1):
    lt = cv2.LINE_AA
    cv2.line(img, (x + r, y), (x + w - 1 - r, y), color, th, lt)
    cv2.line(img, (x + r, y + h - 1), (x + w - 1 - r, y + h - 1), color, th, lt)
    cv2.line(img, (x, y + r), (x, y + h - 1 - r), color, th, lt)
    cv2.line(img, (x + w - 1, y + r), (x + w - 1, y + h - 1 - r), color, th, lt)
    for (cx, cy), a0 in (((x + r, y + r), 180), ((x + w - 1 - r, y + r), 270),
                         ((x + w - 1 - r, y + h - 1 - r), 0), ((x + r, y + h - 1 - r), 90)):
        cv2.ellipse(img, (cx, cy), (r, r), 0, a0, a0 + 90, color, th, lt)


def pill(img, s, xy, size, fg, bg, weight="demi", anchor="c", pad=(14, 6), alpha=1.0):
    tw, th = TXT.size(s, size, weight)
    w, h = tw + 2 * pad[0], th + 2 * pad[1]
    x, y = int(xy[0]), int(xy[1]) - h // 2
    if anchor == "c":
        x -= w // 2
    elif anchor == "r":
        x -= w
    rrect(img, x, y, w, h, h // 2, bg, alpha)
    TXT.draw(img, s, (x + pad[0], y + pad[1]), size, fg, weight)
    return w


def ring(img, c, r, frac, color, th=8, track=DIM):
    cv2.circle(img, c, r, track, th, cv2.LINE_AA)
    if frac > 0:
        cv2.ellipse(img, c, (r, r), -90, 0, 360 * min(frac, 1.0), color, th, cv2.LINE_AA)


def check(img, c, s, color, th=3):
    x, y = c
    pts = np.array([(x - s, y), (x - s // 3, y + s * 2 // 3), (x + s, y - s * 2 // 3)], np.int32)
    cv2.polylines(img, [pts], False, color, th, cv2.LINE_AA)


def lock(img, c, s, color):
    """Small padlock icon (sealed choice)."""
    x, y = c
    cv2.ellipse(img, (x, y - s // 4), (s // 2, s // 2), 0, 180, 360, color, max(2, s // 6), cv2.LINE_AA)
    rrect(img, x - s * 3 // 4, y - s // 4, s * 3 // 2, s, 3, color)


# ---------------------------------------------------------------- hand pictograms
def hand_icon(img, pose, c, s, color, curls=None):
    """Simple palm-forward hand: pose rock / paper / scissors, or per-finger `curls` (0 open..1 closed).
    c = centre of the palm, s = palm width."""
    if curls is None:
        curls = {"rock": dict(index=1, middle=1, ring=1, thumb=1),
                 "paper": dict(index=0, middle=0, ring=0, thumb=0),
                 "scissors": dict(index=0, middle=0, ring=1, thumb=1)}.get(pose)
    if curls is None:
        TXT.draw(img, "?", c, int(s * 0.9), color, "bold", "cm")
        return
    x, y = int(c[0]), int(c[1])
    lt = cv2.LINE_AA
    fw = max(4, int(s * 0.21))                        # finger width
    palm_w, palm_h = int(s), int(s * 0.9)
    rrect(img, x - palm_w // 2, y - palm_h // 2, palm_w, palm_h, int(s * 0.25), color)
    # four fingers: index, middle, ring, pinky (pinky follows ring)
    names = ("index", "middle", "ring", "ring")
    lens = (0.72, 0.8, 0.72, 0.56)
    spread = (-12, -4, 4, 12)
    for k, (f, ln, sp) in enumerate(zip(names, lens, spread)):
        v = float(curls.get(f) or 0.0)
        fx = x - palm_w // 2 + fw // 2 + 2 + k * (palm_w - fw - 4) / 3.0
        base = (int(fx), y - palm_h // 2 + fw // 2)
        L = s * ln * (1.0 - 0.85 * v)
        if pose == "scissors" and k < 2:
            sp = (-16, 12)[k]                         # index and middle in a V
        ang = math.radians(sp * (1.0 - v))
        tip = (int(base[0] + L * math.sin(ang)), int(base[1] - L * math.cos(ang)))
        cv2.line(img, base, tip, color, fw, lt)
        if v > 0.5:      # knuckle bump of a closed finger
            cv2.circle(img, (base[0], base[1] - fw // 3), fw // 2 + 1, color, -1, lt)
    # thumb
    v = float(curls.get("thumb") or 0.0)
    tb = (x + palm_w // 2 - fw // 3, y + palm_h // 6)
    if v > 0.5:      # folded across the palm
        tip = (x - palm_w // 6, y + palm_h // 8)
        cv2.line(img, tb, tip, BG, fw + 4, lt)
        cv2.line(img, tb, tip, color, fw, lt)
    else:
        L = s * 0.62
        tip = (int(tb[0] + L * math.cos(math.radians(-35))), int(tb[1] + L * math.sin(math.radians(-35))))
        cv2.line(img, tb, tip, color, fw, lt)


# ---------------------------------------------------------------- screen
class Screen:
    """draw(...) returns a fresh 1280 x 720 BGR image for cv2.imshow."""

    WINDOW = "Rock Paper Scissors vs AmazingHand"

    def __init__(self, first_to):
        self.first_to = first_to
        self.base = np.full((H, W, 3), BG, np.uint8)
        cx, cy, cw, ch = CAM
        rrect(self.base, cx - 1, cy - 1, cw + 2, ch + 2, 18, EDGE)
        self.cam_mask = np.zeros((ch, cw), np.uint8)
        tmp = np.zeros((ch, cw, 3), np.uint8)
        rrect(tmp, 0, 0, cw, ch, 16, (255, 255, 255))
        alpha = tmp[..., 0].astype(np.float32) / 255.0
        self.corner_idx = np.nonzero(alpha < 1.0)                  # only the rounded corners blend
        self.corner_a = alpha[self.corner_idx][:, None]
        self.cards = {"robot": (SIDE_X, CAM[1], SIDE_W, 292),
                      "you": (SIDE_X, CAM[1] + 304, SIDE_W, 170),
                      "info": (SIDE_X, CAM[1] + 486, SIDE_W, CAM[3] - 486)}
        for x, y, w, h in self.cards.values():
            rrect(self.base, x, y, w, h, 16, PANEL, border=EDGE)
        x, y, _, _ = self.cards["robot"]
        TXT.draw(self.base, "ROBOT", (x + 20, y + 14), 17, ROBOT, "bold")
        x, y, _, _ = self.cards["you"]
        TXT.draw(self.base, "YOU", (x + 20, y + 14), 17, YOU, "bold")
        self.cam_bg = self.base[cy:cy + ch, cx:cx + cw][self.corner_idx].astype(np.float32)

    def _corners(self):
        """Re-round the camera view's corners (after drawing or dimming it)."""
        cx, cy, cw, ch = CAM
        roi = self._img[cy:cy + ch, cx:cx + cw]
        px = roi[self.corner_idx].astype(np.float32)
        roi[self.corner_idx] = (px * self.corner_a + self.cam_bg * (1 - self.corner_a)).astype(np.uint8)

    def _dim(self, k):
        cx, cy, cw, ch = CAM
        roi = self._img[cy:cy + ch, cx:cx + cw]
        cv2.convertScaleAbs(roi, roi, k, 0)
        self._corners()

    # ---- pieces
    def _camera(self, img, frame, right, hands):
        cx, cy, cw, ch = CAM
        fh, fw = frame.shape[:2]
        scale = max(cw / fw, ch / fh)                     # cover the box, crop the overflow
        sw, sh = int(round(fw * scale)), int(round(fh * scale))
        big = cv2.resize(frame, (sw, sh), interpolation=cv2.INTER_LINEAR)
        ox, oy = (sw - cw) // 2, (sh - ch) // 2
        roi = img[cy:cy + ch, cx:cx + cw]
        roi[:] = big[oy:oy + ch, ox:ox + cw]
        self._corners()

        def to_px(xn, yn):
            return int(cx + xn * sw - ox), int(cy + yn * sh - oy)

        from tracker import CONNECTIONS
        for hand in hands:
            pts = [to_px(x, y) for x, y, _ in hand.landmarks]
            if hand is right:
                for a, b in CONNECTIONS:
                    cv2.line(img, pts[a], pts[b], (235, 235, 235), 2, cv2.LINE_AA)
                for i, p in enumerate(pts):
                    cv2.circle(img, p, 5 if i in (4, 8, 12, 16, 20) else 3,
                               YOU if i in (4, 8, 12, 16, 20) else TEXT, -1, cv2.LINE_AA)
            else:      # ignored (left) hand: a faint box, so it is visibly seen and ignored
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                _rrect_outline(img, min(xs) - 8, min(ys) - 8, max(xs) - min(xs) + 16,
                               max(ys) - min(ys) + 16, 10, MUTED)
                TXT.draw(img, "left hand (ignored)", (min(xs) - 8, max(ys) + 12), 15, MUTED, "regular")

    def _scoreboard(self, img, game, args):
        sc = game.score
        cy = TOP // 2 + 4
        x = 28
        x += pill(img, game.mode.upper(), (x, cy), 16, BG, ROBOT if game.mode == "rigged" else YOU,
                  "bold", "l") + 10
        if args.dry_run:
            pill(img, "DRY RUN", (x, cy), 14, AMBER, bgr("#3A3220"), "bold", "l")
        mid = W // 2 - 40
        TXT.draw(img, ":", (mid, cy - 4), 46, MUTED, "bold", "cm")
        TXT.draw(img, str(sc["user"]), (mid - 26, cy), 52, YOU, "heavy", "rm")
        TXT.draw(img, str(sc["robot"]), (mid + 26, cy), 52, ROBOT, "heavy", "lm")
        TXT.draw(img, "YOU", (mid - 90, cy), 20, TEXT, "bold", "rm")
        TXT.draw(img, "ROBOT", (mid + 90, cy), 20, TEXT, "bold", "lm")
        right = f"first to {game.s.first_to}   ·   ties {sc['tie']}   ·   round {len(game.history) + 1}"
        TXT.draw(img, right, (W - 28, cy), 17, MUTED, "regular", "rm")

    def _robot_card(self, img, game, hand, t, label):
        x, y, w, h = self.cards["robot"]
        if label:
            TXT.draw(img, label, (x + w - 20, y + 16), 14, MUTED, "regular", "rt")
        name = hand.pose_name()
        icon = "rock" if name == "pump" else name
        bob = 10 if name == "pump" else 0
        hand_icon(img, icon, (x + w // 2, y + 130 + bob), 76, ROBOT,
                  curls=None if icon in ("rock", "paper", "scissors") else dict(hand.curls))
        word = {"pump": "ROCK  (pump)", "paper": "PAPER", "rock": "ROCK", "scissors": "SCISSORS"}.get(name, name)
        if name == "paper" and game.state in (IDLE, MATCH_OVER):
            word = "OPEN  (resting)"
        TXT.draw(img, word, (x + w // 2, y + 196), 26, TEXT, "bold", "ct")
        self._bars(img, hand.curls, x + 20, y + 244, w - 40, ROBOT, compact=True)

    def _you_card(self, img, gesture, curls):
        x, y, w, h = self.cards["you"]
        g = gesture or "no hand"
        known = g in ("rock", "paper", "scissors")
        hand_icon(img, g if known else None, (x + 80, y + 108), 54, YOU if known else DIM,
                  curls=None if known else (curls or {f: 0.5 for f in ROBOT_FINGERS}))
        TXT.draw(img, g.upper(), (x + 150, y + 40), 24, TEXT if known else MUTED, "bold")
        self._bars(img, curls, x + 150, y + 86, w - 170, YOU, compact=False)

    def _bars(self, img, curls, x, y, w, color, compact):
        if compact:      # 4 bars side by side
            bw = (w - 3 * 12) // 4
            for i, f in enumerate(ROBOT_FINGERS):
                bx = x + i * (bw + 12)
                v = curls.get(f) if curls else None
                rrect(img, bx, y, bw, 8, 4, DIM)
                if v:
                    rrect(img, bx, y, max(8, int(bw * v)), 8, 4, color)
                TXT.draw(img, f, (bx + bw // 2, y + 14), 13, MUTED, "regular", "ct")
        else:            # 4 thin rows
            for i, f in enumerate(ROBOT_FINGERS):
                by = y + i * 17
                v = curls.get(f) if curls else None
                TXT.draw(img, f, (x, by + 3), 12, MUTED, "regular", "lm")
                bx, bw = x + 52, w - 52
                rrect(img, bx, by, bw, 6, 3, DIM)
                if v:
                    rrect(img, bx, by, max(6, int(bw * v)), 6, 3, color)

    def _info_card(self, img, game, rec, fps, detect_ms, note):
        x, y, w, h = self.cards["info"]
        c = rec.commitment if rec is not None else None
        if game.mode == "fair":
            TXT.draw(img, "SEALED CHOICE", (x + 20, y + 14), 13, MUTED, "bold")
            if c is not None and game.state in (COUNTDOWN, THROW_WINDOW, RESULT):
                lock(img, (x + 30, y + 52), 14, AMBER)
                TXT.draw(img, f"#{c.short}", (x + 50, y + 52), 24, TEXT, "demi", "lm")
                TXT.draw(img, "sha256(choice : nonce)", (x + w - 20, y + 52), 13, MUTED, "regular", "rm")
            else:
                TXT.draw(img, "robot picks at random when the countdown starts", (x + 20, y + 44), 14, MUTED,
                         "regular")
        else:
            TXT.draw(img, "RIGGED", (x + 20, y + 14), 13, ROBOT, "bold")
            TXT.draw(img, "the robot watches your hand and answers", (x + 20, y + 44), 14, MUTED, "regular")
        cv2.line(img, (x + 20, y + h - 46), (x + w - 20, y + h - 46), EDGE, 1, cv2.LINE_AA)
        TXT.draw(img, note or "Space start  ·  m mode  ·  q quit", (x + 20, y + h - 24), 14,
                 AMBER if note else MUTED, "demi" if note else "regular", "lm")
        TXT.draw(img, f"{fps:4.1f} fps", (x + w - 20, y + h - 24), 12, MUTED, "regular", "rm")

    # ---- overlays on the camera view
    def _instruction(self, img, s, color=TEXT, sub=None):
        cx, cy, cw, ch = CAM
        y = cy + ch - 78
        pill(img, s, (cx + cw // 2, y), 24, color, (20, 20, 24), "demi", "c", pad=(26, 10), alpha=0.78)
        if sub:
            TXT.draw(img, sub, (cx + cw // 2, y + 36), 15, MUTED, "regular", "ct")

    def _countdown(self, img, game, t, rec, args):
        cx, cy, cw, ch = CAM
        c = (cx + cw // 2, cy + ch // 2 - 20)
        k = int((t - rec.t_countdown) // game.s.beat)
        frac = ((t - rec.t_countdown) % game.s.beat) / game.s.beat
        words = ("ROCK", "PAPER", "SCISSORS", "SHOOT!") if args.words else ("1", "2", "3", "SHOOT!")
        word = words[max(0, min(3, k))]
        if k >= 3:
            pill(img, word, c, 120, TEXT, LOSE, "heavy", "c", pad=(46, 4), alpha=0.92)
            if rec.user:
                TXT.draw(img, f"you: {rec.user.upper()}", (c[0], c[1] + 96), 24, TEXT, "demi", "ct")
            return
        r = 118
        cv2.circle(img, c, r + 14, (30, 24, 20), -1, cv2.LINE_AA)
        ring(img, c, r, frac, AMBER, th=10, track=(56, 52, 48))
        TXT.draw(img, word, c, 150 if len(word) == 1 else 44, TEXT, "heavy", "cm")
        dots_y = c[1] + r + 46
        for i in range(4):
            cv2.circle(img, (c[0] - 45 + i * 30, dots_y), 7, AMBER if i <= k else (84, 76, 70), -1, cv2.LINE_AA)

    def _result(self, img, game, rec, t):
        cx, cy, cw, ch = CAM
        self._dim(0.4)
        bw, bh = 600, 340 if rec.commitment is not None and rec.scored else 300
        bx, by = cx + (cw - bw) // 2, cy + (ch - bh) // 2 - 10
        rrect(img, bx, by, bw, bh, 22, PANEL, 0.96, border=EDGE)
        if not rec.scored:
            TXT.draw(img, "AGAIN", (bx + bw // 2, by + 60), 54, AMBER, "heavy", "cm")
            TXT.draw(img, {"no throw": "no throw seen in time",
                           "hand lost": "your hand left the camera"}.get(rec.reason, rec.reason),
                     (bx + bw // 2, by + 118), 22, TEXT, "regular", "cm")
            TXT.draw(img, "this round does not count", (bx + bw // 2, by + 156), 17, MUTED, "regular", "cm")
            return
        head, col = {"user": ("YOU WIN", WIN), "robot": ("ROBOT WINS", LOSE), "tie": ("TIE", TIE)}[rec.outcome]
        TXT.draw(img, head, (bx + bw // 2, by + 58), 54, col, "heavy", "cm")
        iy = by + 186
        for xx, who, g, colr in ((bx + 150, "YOU", rec.user, YOU), (bx + bw - 150, "ROBOT", rec.robot, ROBOT)):
            hand_icon(img, g, (xx, iy), 64, colr)
            TXT.draw(img, f"{who}  ·  {g.upper()}", (xx, iy + 46), 17, TEXT, "demi", "ct")
        TXT.draw(img, "vs", (bx + bw // 2, iy), 26, MUTED, "demi", "cm")
        c = rec.commitment
        if c is not None and c.nonce:
            ok = verify_commit(c.digest, c.choice, c.nonce)
            ly = by + bh - 36
            line = f"revealed  {c.choice} : {c.nonce[:8]}…   hashes to   #{c.short}"
            tw, _ = TXT.size(line, 15, "regular")
            x0 = bx + (bw - tw - 30) // 2
            TXT.draw(img, line, (x0, ly), 15, MUTED, "regular", "lm")
            if ok:
                check(img, (x0 + tw + 18, ly), 8, WIN)
            else:
                TXT.draw(img, "MISMATCH", (x0 + tw + 10, ly), 15, LOSE, "bold", "lm")

    def _match_over(self, img, game):
        cx, cy, cw, ch = CAM
        self._dim(0.3)
        won = game.match_winner == "user"
        col = WIN if won else LOSE
        c = (cx + cw // 2, cy + ch // 2 - 40)
        TXT.draw(img, "MATCH", (c[0], c[1] - 90), 26, MUTED, "bold", "cm")
        TXT.draw(img, "YOU WIN" if won else "ROBOT WINS", (c[0], c[1] - 30), 84, col, "heavy", "cm")
        sc = game.score
        TXT.draw(img, f"{sc['user']}  :  {sc['robot']}", (c[0], c[1] + 60), 54, TEXT, "heavy", "cm")

    # ---- whole frame
    def draw(self, frame, right, hands, game, t, gesture, curls, hand, args, fps=0.0, detect_ms=0.0,
             note="", robot_label=""):
        img = self._img = self.base.copy()
        self._camera(img, frame, right, hands)
        self._scoreboard(img, game, args)
        rec = game.current
        self._robot_card(img, game, hand, t, robot_label)
        self._you_card(img, gesture if right is not None else None, curls)
        self._info_card(img, game, rec, fps, detect_ms, note)

        if game.state == IDLE:
            self._instruction(img, "Show your right hand", sub="palm towards the camera")
        elif game.state == READY:
            if not game.armed:
                self._instruction(img, "Open your hand", sub="then make a fist to play again")
            else:
                p = game.hold_progress(t)
                if p > 0:
                    cxx, cyy, cww, chh = CAM
                    c = (cxx + cww // 2, cyy + chh // 2 - 20)
                    cv2.circle(img, c, 84, (30, 24, 20), -1, cv2.LINE_AA)
                    ring(img, c, 70, p, YOU, th=10, track=(56, 52, 48))
                    hand_icon(img, "rock", (c[0], c[1] + 6), 50, YOU)
                self._instruction(img, "Hold a fist to start", sub="or press Space")
        elif game.state in (COUNTDOWN, THROW_WINDOW) and rec is not None:
            self._countdown(img, game, t, rec, args)
        elif game.state == RESULT and game.history:
            self._result(img, game, game.history[-1], t)
        elif game.state == MATCH_OVER:
            self._match_over(img, game)
            self._instruction(img, "Open your hand for a new match")
        return img
