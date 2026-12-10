"""Чорно-білі іконки погоди для e-ink: малюються Pillow і вбудовуються як PNG data-URI
(старий браузер PocketBook надійно показує PNG, на відміну від SVG чи емодзі)."""
import io
import base64
from functools import lru_cache

from PIL import Image, ImageDraw

K = 4  # малюємо в 4 рази більше і зменшуємо — згладжування


def kind_for(code, is_day=True):
    if code in (0, 1):
        return "sun" if is_day else "moon"
    if code == 2:
        return "partly" if is_day else "partly_night"
    if code == 3:
        return "cloud"
    if code in (45, 48):
        return "fog"
    if code in (56, 57, 66, 67):
        return "sleet"
    if code in (51, 53, 55, 61, 63, 65, 80, 81, 82):
        return "rain"
    if code in (71, 73, 75, 77, 85, 86):
        return "snow"
    if code in (95, 96, 99):
        return "thunder"
    return "cloud"


class _P:
    """Малювання в координатах 0..100."""

    def __init__(self, size):
        self.n = size * K
        self.im = Image.new("L", (self.n, self.n), 255)
        self.d = ImageDraw.Draw(self.im)
        self.s = self.n / 100.0

    def c(self, *v):
        return [x * self.s for x in v]

    def circle(self, cx, cy, r, fill=0):
        self.d.ellipse(self.c(cx - r, cy - r, cx + r, cy + r), fill=fill)

    def ring(self, cx, cy, r, w):
        self.circle(cx, cy, r)
        self.circle(cx, cy, r - w, 255)

    def line(self, x1, y1, x2, y2, w):
        self.d.line(self.c(x1, y1, x2, y2), fill=0, width=max(1, int(w * self.s)))
        for x, y in ((x1, y1), (x2, y2)):  # круглі кінці
            self.circle(x, y, w / 2)

    def rrect(self, x1, y1, x2, y2, r, fill):
        self.d.rounded_rectangle(self.c(x1, y1, x2, y2), radius=r * self.s, fill=fill)

    def poly(self, pts, fill=0):
        self.d.polygon([(x * self.s, y * self.s) for x, y in pts], fill=fill)

    def png(self, size):
        im = self.im.resize((size, size), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "PNG", optimize=True)
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def _sun(p, cx, cy, r, w=6):
    import math
    p.ring(cx, cy, r, w)
    for k in range(8):
        a = k * math.pi / 4
        p.line(cx + math.cos(a) * (r + 7), cy + math.sin(a) * (r + 7),
               cx + math.cos(a) * (r + 15), cy + math.sin(a) * (r + 15), w)


def _moon(p, cx, cy, r):
    p.circle(cx, cy, r)
    p.circle(cx + r * 0.55, cy - r * 0.35, r * 0.85, 255)


def _cloud(p, dy=0, w=6):
    parts = [("c", 32, 60 + dy, 16), ("c", 52, 46 + dy, 22), ("c", 72, 60 + dy, 15),
             ("r", 18, 58 + dy, 86, 76 + dy, 9)]
    for fill, grow in ((0, w), (255, 0)):
        for prt in parts:
            if prt[0] == "c":
                p.circle(prt[1], prt[2], prt[3] + grow, fill)
            else:
                p.rrect(prt[1] - grow, prt[2] - grow, prt[3] + grow, prt[4] + grow, prt[5] + grow, fill)


@lru_cache(maxsize=None)
def icon(kind, size):
    p = _P(size)
    if kind == "sun":
        _sun(p, 50, 50, 20)
    elif kind == "moon":
        _moon(p, 50, 50, 28)
    elif kind in ("partly", "partly_night"):
        if kind == "partly":
            _sun(p, 36, 34, 14, 5)
        else:
            _moon(p, 36, 32, 20)
        _cloud(p, dy=10)
    elif kind == "cloud":
        _cloud(p, dy=0)
    elif kind == "fog":
        _cloud(p, dy=-12)
        for y, x1, x2 in ((76, 14, 78), (88, 24, 90)):
            p.line(x1, y, x2, y, 6)
    elif kind in ("rain", "sleet", "snow", "thunder"):
        _cloud(p, dy=-14)
        if kind == "rain":
            for x in (34, 52, 70):
                p.line(x, 74, x - 6, 92, 6)
        elif kind == "snow":
            for x, y in ((32, 80), (52, 90), (72, 80)):
                for dx, dy in ((8, 0), (4, 7), (4, -7)):
                    p.line(x - dx, y - dy, x + dx, y + dy, 4.5)
        elif kind == "sleet":
            p.line(36, 74, 30, 92, 6)
            p.line(68, 74, 62, 92, 6)
            p.circle(50, 84, 5)
        else:
            p.poly([(58, 60), (32, 86), (48, 86), (38, 104), (70, 76), (54, 76), (64, 60)])
    return p.png(size)
