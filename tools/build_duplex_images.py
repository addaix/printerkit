"""Generate the SVG illustrations of the manual-duplex kit (then rendered to PNG)."""

import math
import os
import sys
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from printerkit.duplex import pass_pages, top_page_when_held
from printerkit.duplex.planner import ARCHETYPES, Document, plan

OUT = os.path.join(os.path.dirname(HERE), "printerkit", "duplex", "images")
INK, MUTED, BLUE, ORANGE = "#1C1C1E", "#5B5850", "#1D4ED8", "#C2410C"
BACK, GRAY, TINT, BTINT, OTINT = "#F1EFEA", "#8A867C", "#F6F4EE", "#E8EEFC", "#FBEDE6"
FONT = "Inter, 'DejaVu Sans', Arial, sans-serif"
SYM = "'DejaVu Sans', sans-serif"
FOOT = "#B8B3A7"  # the thin footer line of a page


# ---------- primitives ----------------------------------------------------------
def t(x, y, s, size=16, w=400, anchor="start", fill=INK, family=FONT, extra=""):
    return (
        f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{w}" text-anchor="{anchor}" '
        f'fill="{fill}" font-family="{family}" {extra}>{escape(str(s))}</text>'
    )


def lines(x, y, rows, size=16, fill=MUTED, gap=None, anchor="start", w=400):
    gap = gap or int(size * 1.45)
    return "".join(t(x, y + i * gap, r, size, w, anchor, fill) for i, r in enumerate(rows))


def sheet(x, y, w=56, h=78, fill="#fff", stroke=INK, dash=False, sw=1.6, rx=3):
    d = ' stroke-dasharray="5 4"' if dash else ""
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>'


def glyph(cx, cy, s, size=30, fill=INK, tf="", opacity=1, w=700):
    return (
        f'<g transform="translate({cx} {cy}) {tf}" opacity="{opacity}">'
        f'<text x="0" y="{size * 0.36:.1f}" font-size="{size}" font-weight="{w}" text-anchor="middle" '
        f'fill="{fill}" font-family="{FONT}">{escape(str(s))}</text></g>'
    )


def head(x, y, dx, dy, color, size=9, sw=2.2):
    n = math.hypot(dx, dy) or 1
    ux, uy = dx / n, dy / n
    px, py = -uy, ux
    a = (x - ux * size + px * size * 0.6, y - uy * size + py * size * 0.6)
    b = (x - ux * size - px * size * 0.6, y - uy * size - py * size * 0.6)
    return (
        f'<path d="M{a[0]:.1f} {a[1]:.1f} L{x} {y} L{b[0]:.1f} {b[1]:.1f}" fill="none" stroke="{color}" '
        f'stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round"/>'
    )


def arrow(x1, y1, x2, y2, color=INK, sw=2.2, size=9):
    return (
        f'<path d="M{x1} {y1} L{x2} {y2}" fill="none" stroke="{color}" stroke-width="{sw}" stroke-linecap="round"/>'
        + head(x2, y2, x2 - x1, y2 - y1, color, size, sw)
    )


def qarrow(x0, y0, cx, cy, x1, y1, color=BLUE, sw=2.4, size=10):
    return (
        f'<path d="M{x0} {y0} Q{cx} {cy} {x1} {y1}" fill="none" stroke="{color}" stroke-width="{sw}" stroke-linecap="round"/>'
        + head(x1, y1, x1 - cx, y1 - cy, color, size, sw)
    )


def dashed(x1, y1, x2, y2, color=GRAY):
    return f'<path d="M{x1} {y1} L{x2} {y2}" stroke="{color}" stroke-width="1.6" stroke-dasharray="6 5" fill="none"/>'


def ink_lines(x, y, w, n=2, gap=10, color="#B8B3A7"):
    return "".join(
        f'<path d="M{x} {y + i * gap} L{x + w - (i % 2) * w * 0.25:.0f} {y + i * gap}" stroke="{color}" stroke-width="3" stroke-linecap="round"/>'
        for i in range(n)
    )


def chip(x, y, parts, w=60, h=36, border=INK, bg="#fff"):
    """parts: list of (text, color)."""
    spans = "".join(f'<tspan fill="{c}">{escape(s)}</tspan>' for s, c in parts)
    return (
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="{bg}" stroke="{border}" stroke-width="1.6"/>'
        f'<text x="{x + w / 2}" y="{y + h / 2 + 7}" font-size="20" font-weight="700" text-anchor="middle" font-family="{FONT}">{spans}</text>'
    )


def mark(x, y, ok=True, size=24):
    return t(x, y, "✓" if ok else "✗", size, 700, "middle", BLUE if ok else ORANGE, SYM)


def page(x, y, w, h, label="1", back=False, tf="", label_size=None, opacity=None, bar=True, foot=True):
    """A page: thick header bar (top), big number, thin footer line (bottom). One component, used everywhere,
    so "which end is the top" reads the same in every picture: thick bar = top, thin line = bottom."""
    cx, cy = x + w / 2, y + h / 2
    ls = label_size or int(h * 0.38)
    op = opacity if opacity is not None else (0.4 if back else 1)
    body = sheet(x, y, w, h, BACK if back else "#fff")
    inner = ""
    if bar:
        inner += f'<rect x="{-w / 2 + w * 0.14:.1f}" y="{-h / 2 + h * 0.1:.1f}" width="{w * 0.72:.1f}" height="{h * 0.08:.1f}" rx="2" fill="{INK}"/>'
    if foot:
        inner += f'<rect x="{-w / 2 + w * 0.14:.1f}" y="{h * 0.33:.1f}" width="{w * 0.72:.1f}" height="{max(2.0, h * 0.025):.1f}" rx="1" fill="{FOOT}"/>'
    inner += (
        f'<text x="0" y="{ls * 0.36 + h * 0.06:.1f}" font-size="{ls}" font-weight="700" text-anchor="middle" '
        f'fill="{INK}" font-family="{FONT}">{escape(label)}</text>'
    )
    return body + f'<g transform="translate({cx} {cy}) {tf}" opacity="{op}">{inner}</g>'


def svg(w, h, body, title=None, captions=(), cap_size=17):
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        f'<rect x="0" y="0" width="{w}" height="{h}" rx="18" fill="#fff"/>',
    ]
    if title:
        out.append(t(32, 46, title, 24, 700))
    out.append(body)
    if captions:
        gap = int(cap_size * 1.5)
        y0 = h - 28 - gap * (len(captions) - 1)
        out.append(lines(32, y0, captions, cap_size, MUTED, gap))
    out.append("</svg>")
    return "".join(out)


def save(rel, content):
    path = os.path.join(OUT, rel + ".svg")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(content)


# ---------- concepts --------------------------------------------------------------
def c_sheet_page_mapping():
    b = ""
    for k, ox in enumerate([40, 236, 432]):
        f, bk = 2 * k + 1, 2 * k + 2
        b += page(ox, 90, 64, 90, str(f))
        if bk <= 5:
            b += page(ox + 84, 90, 64, 90, str(bk), back=True, opacity=1)
        else:
            b += sheet(ox + 84, 90, 64, 90, "#fff", GRAY, dash=True) + t(
                ox + 116, 140, "empty", 14, 700, "middle", ORANGE
            )
        b += qarrow(ox + 34, 84, ox + 74, 60, ox + 114, 84, INK, 2)
        b += t(ox + 32, 204, "front", 14, 400, "middle", MUTED) + t(ox + 116, 204, "back", 14, 400, "middle", MUTED)
        b += t(ox + 74, 232, f"sheet {k + 1}", 16, 700, "middle")
    return svg(
        640,
        340,
        b,
        "Sheets and pages (5-page example)",
        [
            "Sheet k: page 2k−1 on the front, page 2k on the back.",
            "Odd page count → the last sheet’s back stays empty.",
        ],
    )


def c_eight_reloads():
    b = ""
    cols = [
        ("Face", "which side meets the print head?"),
        ("Edge", "which edge goes in first?"),
        ("Order", "which sheet is fed first?"),
    ]
    for i, (h, q) in enumerate(cols):
        x0 = 40 + i * 310
        b += t(x0, 100, h, 22, 700) + t(x0, 124, q, 15, 400, "start", MUTED)
    # face
    x0 = 40
    b += mark(x0 + 10, 190) + page(x0 + 30, 150, 52, 72, "1") + page(x0 + 96, 150, 52, 72, "2", back=True, opacity=1)
    b += t(x0 + 30, 248, "blank side to the print head", 14, 400, "start", MUTED)
    b += mark(x0 + 10, 310, False) + sheet(x0 + 30, 270, 52, 72)
    b += glyph(x0 + 50, 304, "1", 28) + glyph(x0 + 64, 312, "2", 28, ORANGE)
    b += sheet(x0 + 96, 270, 52, 72, "#fff", GRAY, dash=True)
    b += t(x0 + 30, 368, "page 2 printed over page 1", 14, 400, "start", ORANGE)
    # edge
    x0 = 350
    b += mark(x0 + 10, 190) + page(x0 + 30, 150, 52, 72, "1") + page(x0 + 96, 150, 52, 72, "2", back=True, opacity=1)
    b += t(x0 + 30, 248, "page top enters first", 14, 400, "start", MUTED)
    b += (
        mark(x0 + 10, 310, False)
        + page(x0 + 30, 270, 52, 72, "1")
        + page(x0 + 96, 270, 52, 72, "2", back=True, tf="rotate(180)", opacity=1)
    )
    b += t(x0 + 30, 368, "back printed upside down", 14, 400, "start", ORANGE)
    # order
    x0 = 660
    b += mark(x0 + 10, 190)
    for j, (a, c) in enumerate([("1", "2"), ("3", "4"), ("5", "6")]):
        b += chip(x0 + 30 + j * 72, 166, [(f"{a}|{c}", INK)], 62)
    b += t(x0 + 30, 248, "sheet 1 fed first", 14, 400, "start", MUTED)
    b += mark(x0 + 10, 310, False)
    for j, (a, c, bad) in enumerate([("1", "6", True), ("3", "4", False), ("5", "2", True)]):
        b += chip(x0 + 30 + j * 72, 286, [(f"{a}|", INK), (c, ORANGE if bad else INK)], 62)
    b += t(x0 + 30, 368, "last sheet first: backs paired wrongly", 14, 400, "start", ORANGE)
    # 8 tiles
    b += '<path d="M40 400 L940 400" stroke="#E4E1D8" stroke-width="1.5"/>'
    for j, lab in enumerate(["face", "edge", "order"]):
        b += t(40, 452 + j * 40, lab, 15, 400, "start", MUTED)
    for i in range(8):
        f, e, o = (i & 4) == 0, (i & 2) == 0, (i & 1) == 0
        win = f and e and o
        x = 112 + i * 104
        b += (
            f'<rect x="{x}" y="420" width="90" height="130" rx="10" fill="{BTINT if win else "#fff"}" '
            f'stroke="{BLUE if win else "#E4E1D8"}" stroke-width="{2.4 if win else 1.5}"/>'
        )
        for j, ok in enumerate([f, e, o]):
            b += mark(x + 45, 460 + j * 40, ok, 22)
    return svg(980, 600, b, "Reloading = 3 yes/no choices → 2 × 2 × 2 = 8 ways, only 1 right")


def pose(cx, top, which, w=80, h=112, label="1"):
    """Sheet with a readable '1' + header bar, in one of the 4 poses."""
    x, y = cx - w / 2, top
    tf = {"keep": "", "book_flip": "scale(-1 1)", "calendar_flip": "scale(1 -1)", "spin_180": "rotate(180)"}[which]
    back = which in ("book_flip", "calendar_flip")
    b = page(x, y, w, h, label, back=back, tf=tf, label_size=46)
    my = y + h / 2
    if which == "book_flip":
        b += dashed(cx, y - 12, cx, y + h + 12) + qarrow(cx - 26, y - 6, cx, y - 26, cx + 26, y - 6)
    elif which == "calendar_flip":
        b += dashed(x - 14, my, x + w + 14, my) + qarrow(x + w + 8, my - 34, x + w + 32, my, x + w + 8, my + 34)
    elif which == "spin_180":
        b += qarrow(cx - 26, y + h + 14, cx, y + h + 40, cx + 26, y + h + 14)
    else:
        b += f'<circle cx="{cx}" cy="{y + h + 22}" r="5" fill="{INK}"/>'
    return b


POSE_TEXT = {
    "keep": ("K · keep", "do nothing"),
    "book_flip": ("B · book flip", "turn like a book page"),
    "calendar_flip": ("C · calendar flip", "turn like a wall calendar"),
    "spin_180": ("S · spin 180°", "rotate it flat"),
}


def c_four_poses():
    b = ""
    for i, m in enumerate(["keep", "book_flip", "calendar_flip", "spin_180"]):
        cx = 110 + i * 175
        b += pose(cx, 100, m)
        b += t(cx, 280, POSE_TEXT[m][0], 17, 700, "middle") + t(cx, 303, POSE_TEXT[m][1], 14, 400, "middle", MUTED)
    # Cayley table
    names = ["K", "B", "C", "S"]
    tab = [["K", "B", "C", "S"], ["B", "K", "S", "C"], ["C", "S", "K", "B"], ["S", "C", "B", "K"]]
    x0, y0, cw, chh = 790, 80, 56, 42
    b += t(x0 + cw / 2, y0 + 27, "then →", 13, 400, "middle", MUTED)
    for j, n in enumerate(names):
        b += t(x0 + (j + 1) * cw + cw / 2, y0 + 28, n, 19, 700, "middle")
        b += t(x0 + cw / 2, y0 + (j + 1) * chh + 28, n, 19, 700, "middle")
        for k in range(4):
            v = tab[j][k]
            diag, other = j == k, (j and k and j != k)
            bg, fg = (BTINT, BLUE) if diag else ((OTINT, ORANGE) if other else (TINT, INK))
            xx, yy = x0 + (k + 1) * cw + 3, y0 + (j + 1) * chh + 3
            b += f'<rect x="{xx}" y="{yy}" width="{cw - 6}" height="{chh - 6}" rx="6" fill="{bg}"/>'
            b += t(xx + (cw - 6) / 2, yy + 25, v, 19, 700, "middle", fg)
    b += lines(
        790,
        330,
        ["Blue: every move undoes itself.", "Orange: any two different moves", "give the third one."],
        15,
        MUTED,
    )
    return svg(
        1110,
        440,
        b,
        "A sheet has 4 poses (face × edge): the Klein four-group",
        [
            "Book flip seen from the tray = calendar flip seen while reading: they differ by one spin (B·S = C).",
            "Two mistakes can cancel each other, so errors seem to happen at random.",
        ],
        16,
    )


def printer_L(ox, oy, sc=2.0, hi=True):
    col = BLUE if hi else INK
    g = f'<g transform="translate({ox} {oy}) scale({sc})">'
    g += '<rect x="14" y="40" width="104" height="44" rx="6" fill="#fff" stroke="#1C1C1E" stroke-width="0.9"/>'
    g += '<path d="M100 40 L114 4" stroke="#1C1C1E" stroke-width="1" fill="none" stroke-linecap="round"/>'
    g += f'<path d="M108 8 L98 46 Q94 60 78 60 L6 60" fill="none" stroke="{col}" stroke-width="1.3" stroke-linecap="round"/>'
    g += f'<path d="M12 56 L6 60 L12 64" fill="none" stroke="{col}" stroke-width="1.3" stroke-linecap="round"/>'
    g += '<rect x="46" y="50" width="20" height="6" rx="1" fill="#1C1C1E"/></g>'
    return g


def printer_U(ox, oy, sc=2.0, hi=False):
    col = BLUE if hi else INK
    g = f'<g transform="translate({ox} {oy}) scale({sc})">'
    g += '<rect x="14" y="20" width="104" height="66" rx="6" fill="#fff" stroke="#1C1C1E" stroke-width="0.9"/>'
    g += '<rect x="22" y="68" width="70" height="12" rx="2" fill="#F1EFEA" stroke="#1C1C1E" stroke-width="0.8"/>'
    g += f'<path d="M30 74 L104 74 Q116 74 116 62 L116 44 Q116 32 104 32 L6 32" fill="none" stroke="{col}" stroke-width="1.3" stroke-linecap="round"/>'
    g += f'<path d="M12 28 L6 32 L12 36" fill="none" stroke="{col}" stroke-width="1.3" stroke-linecap="round"/>'
    g += '<rect x="60" y="22" width="20" height="6" rx="1" fill="#1C1C1E"/></g>'
    return g


def two_panel(title, left, right, lt, rt, captions=(), w=780, h=400):
    b = ""
    for i, (art, (h1, sub)) in enumerate([(left, lt), (right, rt)]):
        x = 32 + i * (w - 64) / 2
        pw = (w - 64) / 2 - 16
        b += f'<rect x="{x}" y="72" width="{pw}" height="{h - 72 - 40 - 26 * len(captions)}" rx="14" fill="{TINT}"/>'
        b += art
        b += t(x + 20, h - 118 - 26 * len(captions) + 30, h1, 18, 700)
        b += lines(x + 20, h - 118 - 26 * len(captions) + 54, sub, 14, MUTED, 20)
    return svg(w, h, b, title, captions, 16)


def c_property_a():
    return two_panel(
        "Property A · which side gets printed?",
        printer_L(70, 90),
        printer_U(440, 80),
        ("The side facing up", ["upright rear tray, L-shaped path", "e.g. Canon PIXMA G-series, Epson rear-feed"]),
        ("The side facing down", ["front cassette, U-turn path", "many lasers and cassette inkjets"]),
        ["The manual usually says it: “load with the print side facing up / down”."],
    )


def stack_side(x, y, ink_up=True, n=3, hi=None):
    b = ""
    for i in range(n):
        yy = y + i * 22
        stroke = BLUE if hi == i else INK
        b += f'<rect x="{x}" y="{yy}" width="170" height="8" rx="2" fill="#fff" stroke="{stroke}" stroke-width="{2.4 if hi == i else 1.6}"/>'
        if ink_up is not None:
            iy = yy - 4 if ink_up else yy + 12
            b += f'<path d="M{x + 16} {iy} L{x + 154} {iy}" stroke="{INK}" stroke-width="3.5" stroke-linecap="round"/>'
    return b


def c_property_b():
    return two_panel(
        "Property B · how do printed sheets land?",
        stack_side(110, 130, True),
        stack_side(480, 124, False),
        ("Printed side up", ["face-up output", "typical for rear-feed inkjets"]),
        ("Printed side down", ["face-down output", "typical for lasers (top tray)"]),
        ["Either way, the last sheet printed lands on top of the pile."],
    )


def c_property_c():
    left = stack_side(90, 120, None, 4, hi=0) + arrow(272, 124, 320, 124, BLUE)
    right = stack_side(460, 120, None, 4) + arrow(642, 190, 690, 190, INK)
    return two_panel(
        "Property C · which sheet is fed first?",
        left,
        right,
        ("Top / front sheet", ["almost every printer"]),
        ("Bottom sheet", ["rare: check if unsure"]),
    )


def c_property_lead():
    def art(x, top_first):
        b = sheet(x + 110, 104, 100, 140)
        b += f'<rect x="{x + 124}" y="116" width="72" height="10" rx="2" fill="{INK}"/>'
        b += glyph(x + 160, 180, "1", 44)
        y_edge = 104 if top_first else 244
        b += f'<path d="M{x + 98} {y_edge} L{x + 222} {y_edge}" stroke="{BLUE}" stroke-width="4" stroke-linecap="round"/>'
        b += (
            arrow(x + 240, y_edge + (14 if top_first else -14), x + 240, y_edge + (-28 if top_first else 28), BLUE)
            if False
            else ""
        )
        ya = (y_edge + 50, y_edge + 6) if top_first else (y_edge - 50, y_edge - 6)
        b += arrow(x + 70, ya[0], x + 70, ya[1], BLUE)
        b += t(x + 66, ya[0] + (18 if top_first else -10), "into printer", 13, 400, "end", BLUE)
        return b

    return two_panel(
        "Leading edge · which edge of the page enters first?",
        art(32, True),
        art(390, False),
        ("Page top first", ["nearly all printers (incl. Canon G3020)"]),
        ("Page bottom first", ["rare: the corner-mark test tells"]),
    )


def c_reversals():
    b = t(40, 110, "printed in order", 14, 400, "start", MUTED)
    for i in range(3):
        b += chip(40 + i * 62, 124, [(str(i + 1), INK)], 52)
    b += arrow(240, 142, 290, 142, INK)
    b += t(310, 110, "output pile (top ↓)", 14, 400, "start", MUTED)
    for i, n in enumerate(["3", "2", "1"]):
        b += chip(310, 124 + i * 44, [(n, INK)], 110)
    b += t(310, 278, "tray: +1", 16, 700, "start", ORANGE)
    b += arrow(440, 142, 490, 142, INK)
    b += t(510, 110, "turned over (top ↓)", 14, 400, "start", MUTED)
    for i, n in enumerate(["1", "2", "3"]):
        b += chip(510, 124 + i * 44, [(n, BLUE if n == "1" else INK)], 110, border=BLUE if n == "1" else INK)
    b += t(510, 278, "turn-over: +1", 16, 700, "start", ORANGE)
    b += f'<rect x="40" y="300" width="900" height="92" rx="12" fill="{TINT}"/>'
    b += t(
        60,
        334,
        "tray (always 1) + face-down pile turned to read (0/1) + flip (0/1) + driver reverse (0/1 each pass)",
        17,
        700,
    )
    b += (
        f'<text x="60" y="370" font-size="20" font-weight="700" font-family="{FONT}" fill="{INK}">total even '
        f'<tspan fill="{BLUE}">⇒ sheet 1 comes first ⇒ 2nd pass in normal order</tspan></text>'
    )
    b += lines(
        680,
        140,
        [
            "Each reversal swaps which",
            "sheet comes first. Count them:",
            "even → print the 2nd pass",
            "in normal order; odd → reverse.",
        ],
        16,
        MUTED,
    )
    return svg(980, 430, b, "Order rule · count the reversals")


def c_parity():
    b = t(40, 100, "5 pages on 3 sheets, second pass:", 18, 700)
    b += mark(52, 150)
    for j, (a, c) in enumerate([("1", "2"), ("3", "4"), ("5", "–")]):
        b += chip(76 + j * 74, 128, [(f"{a}|", INK), (c, GRAY if c == "–" else INK)], 64)
    b += lines(
        320,
        144,
        ["sheet 1 fed first → sheet 3 is never fed.", "Set it aside too: none stays in the tray."],
        15,
        MUTED,
        21,
    )
    b += mark(52, 230, False)
    for j, (a, c, bad) in enumerate([("1", "–", False), ("3", "2", True), ("5", "4", True)]):
        b += chip(76 + j * 74, 208, [(f"{a}|", INK), (c, ORANGE if bad else GRAY)], 64)
    b += lines(320, 224, ["sheet 3 fed first → every back shifts by one."], 15, ORANGE, 21)
    b += f'<rect x="40" y="268" width="820" height="66" rx="12" fill="#FDF6F2" stroke="{ORANGE}" stroke-width="2"/>'
    b += lines(
        60,
        296,
        [
            "Odd page count, either order: set the lone last sheet aside before",
            "reloading, or add a blank page so the count is even.",
        ],
        16,
        INK,
        22,
    )
    return svg(900, 360, b, "Parity rule · the odd-page trap")


def c_binding():
    def art(x, notepad):
        b = page(x + 40, 100, 80, 112, "1", label_size=44)
        if notepad:
            b += qarrow(x + 140, 120, x + 178, 156, x + 140, 192, BLUE)
        else:
            b += qarrow(x + 130, 110, x + 160, 86, x + 190, 110, BLUE)
        b += page(x + 200, 100, 80, 112, "2", back=True, opacity=1, label_size=44)
        return b

    return two_panel(
        "Binding edge · how the reader turns the sheet",
        art(32, False),
        art(390, True),
        ("Long-edge binding (book)", ["default · page top enters first again"]),
        ("Short-edge binding (notepad)", ["page bottom enters first instead"]),
    )


# ---------- diagnose ---------------------------------------------------------------
def d_overprint():
    b = sheet(200, 90, 100, 140) + glyph(238, 160, "1", 50) + glyph(262, 172, "2", 50, ORANGE)
    b += sheet(340, 90, 100, 140, "#fff", GRAY, dash=True) + t(390, 166, "empty", 15, 700, "middle", ORANGE)
    b += t(250, 254, "front", 14, 400, "middle", MUTED) + t(390, 254, "back", 14, 400, "middle", MUTED)
    return svg(
        640,
        380,
        b,
        "Symptom · page 2 printed over page 1",
        [
            "Cause: the printed side went back to the print head (face choice).",
            "Fix: change whether you turn the stack over (book/calendar ↔ keep/spin).",
        ],
        16,
    )


def d_upside_down():
    b = page(200, 90, 100, 140, "1", label_size=54) + page(
        340, 90, 100, 140, "2", back=True, opacity=1, tf="rotate(180)", label_size=54
    )
    b += t(250, 254, "front", 14, 400, "middle", MUTED) + t(390, 254, "back", 14, 400, "middle", MUTED)
    return svg(
        640,
        380,
        b,
        "Symptom · the back is upside down",
        [
            "Cause: the wrong edge went in first (book vs calendar mixed up).",
            "Fix: swap book flip ↔ calendar flip (or keep ↔ spin): add a 180° spin.",
        ],
        16,
    )


def d_mismatched():
    b = ""
    for j, (a, c, bad) in enumerate([("1", "6", True), ("3", "4", False), ("5", "2", True)]):
        b += chip(150 + j * 120, 130, [(f"{a} | ", INK), (c, ORANGE if bad else INK)], 100, 52)
    b += t(320, 220, "6 pages: sheet 1 got page 6, sheet 3 got page 2", 15, 400, "middle", MUTED)
    return svg(
        640,
        360,
        b,
        "Symptom · backs paired with the wrong fronts",
        ["Cause: sheets were fed last-to-first.", "Fix: print the second pass in the other order (normal ↔ reverse)."],
        16,
    )


def d_shift():
    b = ""
    for j, (a, c, bad) in enumerate([("1", "–", False), ("3", "2", True), ("5", "4", True)]):
        b += chip(150 + j * 120, 130, [(f"{a} | ", INK), (c, ORANGE if bad else GRAY)], 100, 52)
    b += t(320, 220, "5 pages: every back is shifted by one sheet", 15, 400, "middle", MUTED)
    return svg(
        640,
        360,
        b,
        "Symptom · every back shifted by one",
        [
            "Cause: odd page count and reverse second pass: the lone last sheet went first.",
            "Fix: take that sheet out before reloading, or add a blank page.",
        ],
        16,
    )


def d_corner_mark():
    b = ""
    # panel 1: mark the sheet
    b += f'<rect x="32" y="72" width="300" height="270" rx="14" fill="{TINT}"/>'
    b += sheet(132, 120, 100, 140)
    b += f'<path d="M120 112 L244 112" stroke="{BLUE}" stroke-width="4" stroke-linecap="round"/>'
    b += t(182, 100, "edge that goes into the printer", 13, 400, "middle", BLUE)
    b += arrow(182, 236, 182, 140, GRAY, 3)
    b += t(52, 300, "1 · Draw an arrow on the side", 16, 700) + t(
        52, 322, "you see, pointing into the printer", 14, 400, "start", MUTED
    )
    # panel 2: print test page
    b += f'<rect x="350" y="72" width="300" height="270" rx="14" fill="{TINT}"/>'
    b += sheet(450, 112, 100, 140) + t(500, 136, "TOP", 15, 700, "middle") + glyph(500, 196, "1", 46)
    b += t(370, 300, "2 · Print a page saying", 16, 700) + t(
        370, 322, "“TOP” at the top and a big “1”", 14, 400, "start", MUTED
    )
    # panel 3: read results
    b += f'<rect x="668" y="72" width="300" height="270" rx="14" fill="{TINT}"/>'
    b += sheet(768, 112, 100, 140) + t(818, 136, "TOP", 15, 700, "middle") + glyph(818, 196, "1", 46)
    b += arrow(796, 236, 796, 132, GRAY, 3)
    b += t(688, 300, "3 · Read the result", 16, 700) + t(
        688, 322, "arrow shown here: A = up, top first", 14, 400, "start", MUTED
    )
    return svg(
        1000,
        440,
        b,
        "Test · the corner-mark test (one sheet)",
        [
            "Arrow on the printed side → printer prints the side you see (A).  Arrow points to “TOP” → page top enters first."
        ],
        15,
    )


def d_four_page():
    b = ""
    for i in range(4):
        x = 60 + i * 130
        b += sheet(x, 90, 100, 140) + t(x + 50, 114, "TOP ↑", 14, 700, "middle") + glyph(x + 50, 178, str(i + 1), 50)
    b += t(600, 130, "Expected after the 2nd pass:", 16, 700)
    for j, (a, c) in enumerate([("1", "2"), ("3", "4")]):
        b += chip(600 + j * 90, 150, [(f"{a}|{c}", INK)], 76, 44)
    b += lines(600, 232, ["both sides “TOP ↑” at the same edge"], 14, MUTED)
    return svg(
        880,
        360,
        b,
        "Test · a 4-page test document",
        ["Print this with the planned recipe before a long job. Each mismatch maps to one symptom card."],
        16,
    )


# ---------- steps (360 x 400 cards, no numbers) ------------------------------------
def step(title, caps, art):
    b = art + t(24, 300, title, 20, 700) + lines(24, 328, caps, 14, MUTED, 20)
    return svg(360, 400, b)


def s_print_odd(rev=False):
    art = sheet(110, 70, 70, 98) + sheet(130, 54, 70, 98) + sheet(150, 38, 70, 98)
    top = "1" if rev else "5"
    art += page(150, 38, 70, 98, top, label_size=36)
    art += t(115, 90, "1" if not rev else "5", 13, 700, "start", MUTED) + t(135, 74, "3", 13, 700, "start", MUTED)
    art += t(180, 220, "pages 1, 3, 5…", 15, 400, "middle", MUTED)
    return step(
        "Print the odd pages",
        [
            ("Last page first (reverse order)." if rev else "Normal order (page 1 first)."),
            "Leave the printed sheets in the tray",
            "until they have all come out.",
        ],
        art,
    )


def s_hold_readable(first_on_top=False):
    """``first_on_top``: pass 1 came out with page 1 on top (a driver that reverses every job, or face-down output)."""
    art = page(130, 30, 100, 140, "1" if first_on_top else "5", label_size=48)
    art += f'<circle cx="180" cy="232" r="14" fill="none" stroke="{INK}" stroke-width="2"/><circle cx="175" cy="229" r="2" fill="{INK}"/><circle cx="185" cy="229" r="2" fill="{INK}"/>'
    art += arrow(180, 214, 180, 182, INK)
    return step(
        "Hold it so you can read it",
        [
            "Pick up the whole stack, printed side",
            "toward you, text right side up",
            "(turn it over first if it landed face-down).",
        ]
        + (["Page 1 is on top."] if first_on_top else []),
        art,
    )


def s_move(m, first_on_top=False, aside=False):
    """``aside``: the last sheet (page 5) was set aside first, so page 3 shows where 5 would."""
    flip = m in ("book_flip", "calendar_flip")
    # a flip reverses the pile: the page that was at the bottom ends on top
    art = pose(180, 60, m, 100, 140, label="1" if flip != first_on_top else ("3" if aside else "5"))
    title = {
        "keep": "Don’t flip it",
        "book_flip": "Flip it like a book page",
        "calendar_flip": "Flip it like a wall calendar",
        "spin_180": "Spin it 180°",
    }[m]
    caps = {
        "keep": ["Keep holding it exactly like that.", "The printed side stays toward you."],
        "book_flip": ["Turn it over left ↔ right.", "The blank side now faces you,", "the top stays at the top."],
        "calendar_flip": [
            "Top edge goes away from you and down.",
            "The blank side now faces you,",
            "the page top is now at the bottom.",
        ],
        "spin_180": [
            "Rotate it flat, half a turn.",
            "Printed side still toward you,",
            "the page top is now at the bottom.",
        ],
    }[m]
    return step(title, caps, art)


def s_load_upright(move=None, first_on_top=False, aside=False):
    """The sheet as the user sees it when loading: blank side toward them, the printed side faintly through the
    paper exactly as the move left it (calendar flip: top bar at the bottom; book flip: mirrored left-right); the flip reversed the pile, so page 1 is on top (the last front when ``first_on_top``)."""
    ghost = {"calendar_flip": "scale(1 -1)", "book_flip": "scale(-1 1)"}.get(move)
    if ghost is None:
        art = sheet(130, 20, 100, 140, BACK)
    else:
        # the flip reversed the pile: page 1 is on top, unless page 1 was on top before the flip
        last = "3" if aside else "5"  # page 5 set aside: page 3 is the last front left
        art = page(130, 20, 100, 140, last if first_on_top else "1", back=True, tf=ghost, label_size=48)
        art += lines(240, 86, ["printed side,", "facing away"], 12, MUTED, 16)
    art += arrow(180, 168, 180, 206, BLUE, 3)
    art += f'<rect x="40" y="214" width="280" height="44" rx="8" fill="#fff" stroke="{INK}" stroke-width="1.6"/>'
    art += f'<path d="M120 214 L240 214" stroke="{BLUE}" stroke-width="5" stroke-linecap="round"/>'
    return step(
        "Slide it into the rear tray",
        ["Keep the side facing you facing you.", "The bottom edge goes into the slot.", "Align the paper guides."],
        art,
    )


def s_load_flat():
    art = sheet(60, 40, 70, 98, BACK) + qarrow(140, 60, 200, 40, 230, 120, BLUE)
    art += f'<path d="M150 196 L330 196 L300 236 L120 236 Z" fill="{BACK}" stroke="{INK}" stroke-width="1.6"/>'
    art += f'<rect x="60" y="232" width="290" height="22" rx="5" fill="#fff" stroke="{INK}" stroke-width="1.6"/>'
    art += f'<path d="M156 198 L326 198" stroke="{BLUE}" stroke-width="5" stroke-linecap="round"/>'
    return step(
        "Lay it in the tray",
        [
            "Tip it away from you onto the tray:",
            "the side facing you ends up on top,",
            "its top edge points into the printer.",
        ],
        art,
    )


def s_print_even(rev=False):
    art = page(70, 50, 90, 126, "1", label_size=44) + page(200, 50, 90, 126, "2", back=True, opacity=1, label_size=44)
    art += qarrow(118, 42, 180, 18, 242, 42, INK, 2)
    return step(
        "Print the even pages",
        [
            ("Reverse order (last page first)." if rev else "Normal order (page 2 first)."),
            "Same printer settings as before.",
        ],
        art,
    )


def s_remove_after():
    art = page(130, 30, 100, 140, "5", label_size=48) + arrow(240, 100, 300, 100, BLUE, 3)
    art += t(180, 210, "last page, empty back", 14, 400, "middle", MUTED)
    return step(
        "Take out the leftover sheet",
        ["Odd page count: one sheet is never fed.", "Keep it aside: it is the last page,", "it goes at the end."],
        art,
    )


def s_set_aside_before():
    art = sheet(80, 30, 100, 140, BACK) + qarrow(190, 90, 230, 60, 270, 100, ORANGE)
    art += page(250, 110, 70, 98, "5", label_size=34)
    return step(
        "First set aside the last sheet",
        [
            "Odd page count: remove the sheet with",
            "the last page (nothing goes on its back).",
            "Add it back at the end afterwards.",
        ],
        art,
    )


def s_check():
    art = page(70, 40, 90, 126, "1", label_size=44) + page(200, 40, 90, 126, "2", back=True, opacity=1, label_size=44)
    art += mark(180, 210, True, 34)
    return step(
        "Check the first sheet", ["Page 2 on the back, same way up.", "If not, stop: match it to a symptom card."], art
    )


def s_turn_pile_over():
    """Face-up output: pass 2 leaves the last sheet on top, its back up; one turn of the whole pile collates it."""
    art = sheet(52, 58, 90, 126) + sheet(46, 52, 90, 126) + page(40, 46, 90, 126, "4", back=True, label_size=44)
    art += qarrow(140, 70, 180, 20, 220, 70, BLUE)
    art += sheet(232, 58, 90, 126) + sheet(226, 52, 90, 126) + page(220, 46, 90, 126, "1", label_size=44)
    return step(
        "Turn the whole pile over, once",
        [
            "The last back is on top as it comes out.",
            "Turn the pile over as one block:",
            "page 1 on top, all in order.",
        ],
        art,
    )


def s_last_sheet_at_bottom():
    """Odd page count: the sheet with the last page (blank back) goes under the finished pile."""
    art = sheet(76, 52, 100, 140) + sheet(70, 46, 100, 140) + page(64, 40, 100, 140, "1", label_size=48)
    art += page(220, 120, 80, 112, "5", label_size=40) + qarrow(240, 112, 210, 80, 180, 150, ORANGE)
    return step(
        "Put the last sheet at the bottom",
        ["The sheet with the last page", "(nothing on its back) goes under", "the pile, printed side up."],
        art,
    )


def s_last_sheet_on_top():
    """Odd page count, a pile that is not collated (its sheets last first; face-up output once
    turned over): the sheet with the last page goes on top, next to the sheet with the page
    before it (#28, #32)."""
    art = sheet(76, 112, 100, 140) + sheet(70, 106, 100, 140) + page(64, 100, 100, 140, "3", label_size=48)
    art += page(220, 40, 80, 112, "5", label_size=40) + qarrow(214, 80, 185, 45, 150, 92, ORANGE)
    return step(
        "Put the last sheet on top",
        ["The sheet with the last page", "(nothing on its back) goes on", "top of the pile, printed side up."],
        art,
    )


STEP_FUNCS = {
    "print_odd_normal": lambda: s_print_odd(False),
    "print_odd_reverse": lambda: s_print_odd(True),
    "hold_readable": s_hold_readable,
    "move_keep": lambda: s_move("keep"),
    "move_book_flip": lambda: s_move("book_flip"),
    "move_calendar_flip": lambda: s_move("calendar_flip"),
    "move_spin_180": lambda: s_move("spin_180"),
    "load_upright_tray": s_load_upright,
    "load_flat_tray": s_load_flat,
    "print_even_normal": lambda: s_print_even(False),
    "print_even_reverse": lambda: s_print_even(True),
    "remove_leftover_after": s_remove_after,
    "set_aside_last_sheet_before": s_set_aside_before,
    "check_result": s_check,
    "turn_pile_over": s_turn_pile_over,
    "last_sheet_at_bottom": s_last_sheet_at_bottom,
    "last_sheet_on_top": s_last_sheet_on_top,
}


# Steps whose picture shows which page is on top of the held stack: each also gets a ``-first`` variant, for a
# pass 1 that came out with page 1 on top (``top_page_when_held == 1``); ``image_for(..., first_on_top=True)`` picks it.
FIRST_ON_TOP_FUNCS = {
    "hold_readable": lambda: s_hold_readable(True),
    "move_keep": lambda: s_move("keep", True),
    "move_book_flip": lambda: s_move("book_flip", True),
    "move_calendar_flip": lambda: s_move("calendar_flip", True),
    "move_spin_180": lambda: s_move("spin_180", True),
}


# Pictures that, after the last sheet (page 5) is set aside, would still show it on top of the stack: each gets an
# ``-aside`` variant with page 3 in its place; ``image_for(..., aside=True)`` picks it.
ASIDE_FUNCS = {
    "move-keep-aside": lambda: s_move("keep", aside=True),
    "move-spin-180-aside": lambda: s_move("spin_180", aside=True),
    "move-book-flip-first-aside": lambda: s_move("book_flip", True, aside=True),
    "move-calendar-flip-first-aside": lambda: s_move("calendar_flip", True, aside=True),
    "load-upright-tray-after-book-flip-first-aside": lambda: s_load_upright("book_flip", True, aside=True),
    "load-upright-tray-after-calendar-flip-first-aside": lambda: s_load_upright("calendar_flip", True, aside=True),
}


def recipe(title, subtitle, steps, *, first_on_top=False):
    """One numbered strip of ``steps``; ``first_on_top``: pass 1 comes out with page 1 on top of the held stack."""
    n = len(steps)
    w, h = 40 + n * 380, 540
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        f'<rect x="0" y="0" width="{w}" height="{h}" rx="20" fill="{TINT}"/>',
        t(40, 62, title, 30, 700),
        t(40, 96, subtitle, 17, 400, "start", MUTED),
    ]
    for i, sid in enumerate(steps):
        x = 30 + i * 380
        prev = steps[i - 1] if i else ""
        aside = "set_aside_last_sheet_before" in steps[:i]
        if sid == "load_upright_tray" and prev.startswith("move_"):
            inner = s_load_upright(prev[5:], first_on_top, aside=aside)
        elif sid.startswith("move_"):
            inner = s_move(sid[5:], first_on_top, aside=aside)
        elif sid == "hold_readable":
            inner = s_hold_readable(first_on_top)
        else:
            inner = STEP_FUNCS[sid]()
        parts.append(inner.replace('<svg xmlns="http://www.w3.org/2000/svg" ', f'<svg x="{x}" y="120" ', 1))
        parts.append(
            f'<circle cx="{x + 330}" cy="150" r="18" fill="{INK}"/>' + t(x + 330, 157, i + 1, 18, 700, "middle", "#fff")
        )
    parts.append("</svg>")
    return "".join(parts)


RECIPES = {
    "rear-feed-inkjet": (
        "Rear-feed inkjet · e.g. Canon PIXMA G3020",
        "Prints the side facing up · lands printed side up · page top first",
    ),
    "cassette-laser-face-down": (
        "Cassette laser · face-down output",
        "Prints the side facing down · lands printed side down · page top first",
    ),
    "cassette-inkjet-face-up": (
        "Cassette inkjet (U-turn path) · face-up output",
        "Prints the side facing down · lands printed side up · page top first",
    ),
    "manual-slot-laser-face-down": (
        "Flat manual-feed slot · face-down output",
        "Prints the side facing up · lands printed side down · page top first",
    ),
}


def main():
    concepts = {
        "concepts/sheet-page-mapping": c_sheet_page_mapping,
        "concepts/three-choices-eight-reloads": c_eight_reloads,
        "concepts/four-poses-klein-group": c_four_poses,
        "concepts/property-a-print-side": c_property_a,
        "concepts/property-b-output-face": c_property_b,
        "concepts/property-c-feed-order": c_property_c,
        "concepts/leading-edge": c_property_lead,
        "concepts/rule-count-reversals": c_reversals,
        "concepts/rule-odd-page-parity": c_parity,
        "concepts/binding-edge": c_binding,
        "diagnose/symptom-overprint": d_overprint,
        "diagnose/symptom-back-upside-down": d_upside_down,
        "diagnose/symptom-backs-mismatched": d_mismatched,
        "diagnose/symptom-backs-shifted-by-one": d_shift,
        "diagnose/test-corner-mark": d_corner_mark,
        "diagnose/test-four-page-document": d_four_page,
    }
    for rel, fn in concepts.items():
        save(rel, fn())
    for sid, fn in STEP_FUNCS.items():
        save("steps/" + sid.replace("_", "-"), fn())
    for mv in ("calendar_flip", "book_flip"):  # the tray picture depends on how the sheet was just moved
        save(f"steps/load-upright-tray-after-{mv.replace('_', '-')}", s_load_upright(mv))
        save(f"steps/load-upright-tray-after-{mv.replace('_', '-')}-first", s_load_upright(mv, True))
    for sid, fn in FIRST_ON_TOP_FUNCS.items():
        save("steps/" + sid.replace("_", "-") + "-first", fn())
    for name, fn in ASIDE_FUNCS.items():
        save("steps/" + name, fn())
    for key, (title, sub) in RECIPES.items():
        arche = ARCHETYPES[key.replace("-", "_")]
        for n, kind in ((5, "odd"), (4, "even")):
            p = plan(arche, Document(n))
            first = top_page_when_held(pass_pages(n, p)[0], arche) == 1
            strip = recipe(title, f"{sub} · {kind} page count", p.steps, first_on_top=first)
            save(f"recipes/recipe-{key}-{kind}-pages", strip)


if __name__ == "__main__":
    main()

# Render PNGs (2x) with: for f in $(find images -name '*.svg'); do rsvg-convert -z 2 -o "${f%.svg}.png" "$f"; done
