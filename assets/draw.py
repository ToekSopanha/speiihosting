"""Draw the animated pixel art in the README. Run `python assets/draw.py` after a change.

Every picture is an SVG that moves with CSS, so it stays sharp and plays inside an
<img> on GitHub. The mustard greens come from desktop/icons.py. One unit is one pixel
of the drawing; show each picture at a whole multiple of its size. People who ask
their system for less motion see the finished picture, standing still.
"""

from __future__ import annotations

import math
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "desktop"))
import icons  # noqa: E402

INK = "#" + icons.COLORS["k"]
LEAF = {key: "#" + value for key, value in icons.COLORS.items()}
CREAM, LIME, GREEN, MOSS, PINE = LEAF["w"], LEAF["h"], LEAF["l"], LEAF["m"], LEAF["d"]
WOOD, BARK, SOIL, FURROW = "#c98f52", "#8a5a32", "#6b4a2f", "#543823"
SUN, SCREEN, STEEL, SHADE = "#ffd75e", "#12332b", "#d9e0d2", "#93a392"

LARGE, MEDIUM, SMALL = map(icons.drawing, (icons.LARGE, icons.MEDIUM, icons.SMALL))
SPROUT = """
.kkk..kkk.
khhlkkllmk
klllkklmmk
.klmkkmmk.
..kkppkk..
....kp....
...kppk...
""".split()

# Capitals are 7 tall; g, j and p use the two rows below the line.
FONT = {
    "Y": "#...# #...# .#.#. ..#.. ..#.. ..#.. ..#..",
    "C": ".###. #...# #.... #.... #.... #...# .###.",
    "D": "####. #...# #...# #...# #...# #...# ####.",
    "V": "#...# #...# #...# #...# #...# .#.#. ..#..",
    "W": "#...# #...# #...# #.#.# #.#.# ##.## #...#",
    "a": ".... .... .##. ...# .### #..# .###",
    "c": ".... .... .### #... #... #... .###",
    "d": "...# ...# .### #..# #..# #..# .###",
    "e": ".... .... .##. #..# #### #... .###",
    "f": ".## .#. ### .#. .#. .#. .#.",
    "i": "# . # # # # #",
    "j": "..# ... ..# ..# ..# ..# ..# ..# ##.",
    "l": "# # # # # # #",
    "m": "..... ..... ####. #.#.# #.#.# #.#.# #.#.#",
    "n": ".... .... ###. #..# #..# #..# #..#",
    "o": ".... .... .##. #..# #..# #..# .##.",
    "p": ".... .... ###. #..# #..# #..# ###. #... #...",
    "r": "... ... #.# ##. #.. #.. #..",
    "s": ".... .... .### #... .##. ...# ###.",
    "t": ".#. .#. ### .#. .#. .#. ..#",
    "u": ".... .... #..# #..# #..# #..# .###",
    "w": "..... ..... #...# #.#.# #.#.# #.#.# .#.#.",
    " ": "... ... ... ... ... ... ...",
}
TINY = {
    "A": ".#. #.# ### #.# #.#",
    "B": "##. #.# ##. #.# ##.",
    "E": "### #.. ##. #.. ###",
    "I": "# # # # #",
    "O": "### #.# #.# #.# ###",
    "P": "### #.# ### #.. #..",
    "T": "### .#. .#. .#. .#.",
    "W": "#...# #...# #.#.# ##.## #...#",
}
# The name is drawn at twice this size. The dots of "ii" are left out: they are leaves.
TITLE = {
    "S": ".####. ##..## ##.... .####. ....## ....## ##..## .####.",
    "p": "...... ...... #####. ##..## ##..## ##..## ##..## #####. ##.... ##....",
    "e": "...... ...... .####. ##..## ###### ##.... ##..## .####.",
    "i": ".. .. ## ## ## ## ## ##",
    "H": "##..## ##..## ##..## ###### ###### ##..## ##..## ##..##",
    "o": "...... ...... .####. ##..## ##..## ##..## ##..## .####.",
    "s": "..... ..... .#### ##... ####. .#### ...## ####.",
    "t": ".##.. .##.. ##### .##.. .##.. .##.. .##.. ..###",
    "n": "...... ...... #####. ##..## ##..## ##..## ##..## ##..##",
    "g": "...... ...... .##### ##..## ##..## ##..## ##..## .##### ....## #####.",
}


class Layer:
    """A sheet of colored pixels that turns into one path per color."""

    def __init__(self) -> None:
        self.cells: dict[tuple[int, int], str] = {}

    def rect(self, x: int, y: int, w: int, h: int, color: str) -> Layer:
        self.cells.update({(i, j): color for i in range(x, x + w) for j in range(y, y + h)})
        return self

    def sprite(self, rows: list[str], x: int, y: int, colors: dict[str, str] = LEAF) -> Layer:
        for j, row in enumerate(rows):
            for i, key in enumerate(row):
                if key in colors:
                    self.cells[x + i, y + j] = colors[key]
        return self

    def text(self, words: str, x: int, y: int, color: str, font=FONT, scale: int = 1) -> int:
        for letter in words:
            rows = font[letter].split()
            for j, row in enumerate(rows):
                for i, key in enumerate(row):
                    if key == "#":
                        self.rect(x + i * scale, y + j * scale, scale, scale, color)
            x += (len(rows[0]) + 1) * scale
        return x - scale

    def outline(self, color: str, drop: int = 0) -> Layer:
        around = {}
        for x, y in self.cells:
            for dx in (-1, 0, 1):
                for dy in range(-1, 2 + drop):
                    around[x + dx, y + dy] = color
        self.cells = around | self.cells
        return self

    def svg(self) -> str:
        paths: dict[str, str] = {}
        for x, y in sorted(self.cells, key=lambda cell: (cell[1], cell[0])):
            color = self.cells[x, y]
            if self.cells.get((x - 1, y)) == color:
                continue
            end = x + 1
            while self.cells.get((end, y)) == color:
                end += 1
            paths[color] = paths.get(color, "") + f"M{x} {y}h{end - x}v1h{x - end}z"
        return "".join(f'<path fill="{color}" d="{path}"/>' for color, path in paths.items())


def width(words: str, font=FONT) -> int:
    return sum(len(font[letter].split()[0]) + 1 for letter in words) - 1


def picture(name: str, w: int, h: int, title: str, css: str, body: str) -> None:
    (HERE / name).write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
        f'width="{w * 3}" height="{h * 3}" shape-rendering="crispEdges" role="img">'
        f"<title>{title}</title><style>{' '.join(css.split())}"
        "@media (prefers-reduced-motion:reduce){*{animation:none!important}}"
        f"</style>{body}</svg>\n",
        encoding="utf-8",
    )


# --- Mustard greens that grow, then sway -----------------------------------------------

PLANT_PARTS = {
    "top": Layer().sprite([row if y < 10 else "" for y, row in enumerate(LARGE)], -16, -32),
    "mid": Layer().sprite([row if 10 <= y < 21 else "" for y, row in enumerate(LARGE)], -16, -32),
    "low": Layer().sprite([row if y >= 21 else "" for y, row in enumerate(LARGE)], -16, -32),
    "g24": Layer().sprite(MEDIUM, -12, -24),
    "g16": Layer().sprite(SMALL, -8, -16),
    "g8": Layer().sprite(SPROUT, -5, -7),
}
PLANT_DEFS = "".join(f'<g id="{name}">{part.svg()}</g>' for name, part in PLANT_PARTS.items())
# Neighboring parts never move more than one pixel apart, so a leaf cannot tear.
PLANT_CSS = """
.top{animation:top 4.8s step-end infinite} .mid{animation:mid 4.8s step-end infinite}
@keyframes top{0%{transform:none}12%,37%{transform:translateX(1px)}50%{transform:none}
62%,87%{transform:translateX(-1px)}100%{transform:none}}
@keyframes mid{0%{transform:none}25%{transform:translateX(1px)}37%{transform:none}
75%{transform:translateX(-1px)}87%,100%{transform:none}}
.g8,.g16,.g24{opacity:0}
"""


def plant(x: int, y: int, delay: float, cycle: str) -> str:
    """One plant whose stages are switched by the keyframes `cycle`8, 16, 24 and 32."""

    def stage(size: int) -> str:
        return (
            f'style="animation-name:{cycle}{size};animation-delay:{delay}s" class="{cycle} g{size}"'
        )

    sway = f'style="animation-delay:-{(x * 7) % 48 / 10}s"'
    return (
        f'<g transform="translate({x} {y})">'
        + "".join(f'<use href="#g{size}" {stage(size)}/>' for size in (8, 16, 24))
        + f"<g {stage(32)}>"
        + "".join(f'<use href="#{part}" class="{part}" {sway}/>' for part in ("low", "mid", "top"))
        + "</g></g>"
    )


# --- Banner ----------------------------------------------------------------------------

W, H, GROUND = 256, 108, 84


def sky(colors: list[str]) -> str:
    """Flat bands with a dithered edge, the way old games drew a sunset."""
    band = math.ceil(GROUND / len(colors))
    out = ""
    for i, color in enumerate(colors):
        out += f'<path fill="{color}" d="M0 {i * band}h{W}v{band}H0z"/>'
        if i:
            for row, dash in ((-3, "1 5"), (-2, "1 3"), (-1, "1 1")):
                y = i * band + row + 0.5
                out += f'<path stroke="{color}" stroke-dasharray="{dash}" d="M{row % 2} {y}H{W}"/>'
    return out


def hills(base: int, waves: list[tuple[float, float, float]], color: str, rim: str) -> str:
    layer = Layer()
    for x in range(W):
        top = round(base - sum(a * math.sin(x / length + phase) for a, length, phase in waves))
        layer.rect(x, top, 1, GROUND - top, color).rect(x, top, 1, 1, rim)
    return layer.svg()


def disc(radius: float, color: str, rim: str) -> Layer:
    layer = Layer()
    reach = math.ceil(radius)
    for x in range(-reach, reach):
        for y in range(-reach, reach):
            far = math.hypot(x + 0.5, y + 0.5)
            if far <= radius:
                layer.cells[x, y] = rim if far > radius - 1.4 else color
    return layer


def ground() -> str:
    rng = random.Random(4)
    layer = Layer().rect(0, GROUND, W, H - GROUND, SOIL).rect(0, GROUND, W, 2, MOSS)
    for x in range(W):
        if rng.random() < 0.45:
            layer.rect(x, GROUND - 1, 1, 1, GREEN)
        if rng.random() < 0.5:
            layer.rect(x, GROUND + 2, 1, 1, PINE)
    for row in (GROUND + 7, GROUND + 13, GROUND + 19):
        for x in range(0, W, 2):
            if rng.random() < 0.85:
                layer.rect(x, row + (x // 24) % 2, 2, 1, FURROW)
    for _ in range(34):
        layer.rect(rng.randrange(W), rng.randrange(GROUND + 5, H), 1, 1, BARK)
    return layer.svg()


def laptop(x: int, y: int) -> Layer:
    """A laptop 46 wide whose keyboard rests on y."""
    layer = Layer()
    layer.rect(x + 3, y - 32, 40, 28, INK).rect(x + 4, y - 31, 38, 26, SHADE)
    layer.rect(x + 6, y - 29, 34, 22, SCREEN)
    layer.rect(x, y - 5, 46, 5, INK).rect(x + 1, y - 4, 44, 3, STEEL).rect(
        x + 1, y - 2, 44, 1, SHADE
    )
    layer.rect(x + 18, y - 4, 10, 1, SHADE)
    return layer


def sign(words: str, x: int, y: int) -> Layer:
    """A wooden garden label, centered on x."""
    w = width(words, TINY) + 4
    left = x - w // 2
    layer = Layer().rect(x - 1, y + 9, 2, 5, BARK)
    layer.rect(left, y, w, 9, WOOD).rect(left, y + 8, w, 1, BARK)
    layer.text(words, left + 2, y + 2, INK, TINY)
    return layer.outline(INK)


def banner() -> None:
    title = Layer()
    first = title.text("Spe", 0, 0, LIME, TITLE, 2)
    dots = first + 2
    after = title.text("ii", first + 2, 0, LIME, TITLE, 2)
    end = title.text("Host", after + 2, 0, CREAM, TITLE, 2)
    title.rect(end + 2, 0, 4, 2, CREAM)
    end = title.text("ing", end + 2, 0, CREAM, TITLE, 2)
    left = (W - end) // 2
    # The lower half of each letter is a shade darker, like the leaves.
    for (x, y), color in list(title.cells.items()):
        if y >= 10:
            title.cells[x, y] = GREEN if color == LIME else "#dfeab6"
    title.outline(INK, drop=1)
    leaf = [".kkkkk.", "khhhllk", "khhlllk", "khllmmk", ".kkkkk."]
    leaves = (
        f'<g class="wag">{Layer().sprite(leaf, dots - 3, -4).svg()}</g>'
        f'<g class="wag late">{Layer().sprite([row[::-1] for row in leaf], dots + 6, -4).svg()}</g>'
    )

    skies = {
        "dawn": ["#5d7fae", "#8d93bd", "#d39db0", "#f2b69a", "#fbd6a2"],
        "day": ["#6fc3d8", "#8fd2da", "#aeddd8", "#cfe8d0", "#ecf3cd"],
        "dusk": ["#35406f", "#6a4f80", "#b5607a", "#e98a62", "#fbc26a"],
        "night": ["#0c1c2e", "#102638", "#153343", "#1b424b", "#245250"],
    }
    rng = random.Random(11)
    stars = [Layer(), Layer()]
    while sum(len(layer.cells) for layer in stars) < 54:
        x, y = rng.randrange(3, W - 3), rng.randrange(3, 56)
        stars[len(stars[0].cells) > len(stars[1].cells)].rect(x, y, 1, 1, CREAM)
    cloud = Layer()
    for x, y, w, h in ((4, 4, 26, 4), (8, 1, 9, 4), (16, 2, 9, 3), (1, 6, 34, 3)):
        cloud.rect(x, y, w, h, "#ffffff")
    cloud.rect(1, 8, 34, 1, "#d6ebe4")
    moon = disc(6.5, "#f4f1d0", "#d9dcb4")
    for x, y in ((-2, -2), (-1, -2), (-2, -1), (2, 1), (1, 3), (2, 3)):
        moon.cells[x, y] = "#c9cfa4"

    screen = Layer().sprite(SMALL, 120, GROUND - 24)
    cursor = Layer().rect(139, GROUND - 13, 3, 2, LIME)
    lines = Layer().rect(112, GROUND - 25, 6, 1, MOSS).rect(112, GROUND - 22, 4, 1, MOSS)
    lines.rect(139, GROUND - 25, 5, 1, MOSS).rect(139, GROUND - 22, 3, 1, MOSS)
    glow = ""
    for wide, tall in ((34, 25), (43, 31), (54, 38)):
        oval = Layer()
        for y in range(-tall, tall):
            reach = round(wide * math.sqrt(1 - ((y + 0.5) / tall) ** 2))
            oval.rect(128 - reach, GROUND - 15 + y, 2 * reach, 1, LIME)
        glow += f'<g opacity=".08">{oval.svg()}</g>'

    wings = {"b": "#ff9d5c", "B": "#ffd0a0", "k": INK}
    opened = Layer().sprite(["bb.bb", "bBkBb", ".bkb.", "b.k.b"], 0, 0, wings).svg()
    closed = Layer().sprite(["..b..", ".bkb.", "..kb.", "..k.."], 0, 0, wings).svg()
    butterfly = f'<g class="flapA">{opened}</g><g class="flapB">{closed}</g>'
    flies = "".join(
        f'<g class="fly" style="animation-delay:-{delay}s"><rect class="blink" '
        f'style="animation-delay:-{delay * 0.7:.1f}s" x="{x}" y="{y}" width="1" height="1" fill="{SUN}"/></g>'
        for x, y, delay in (
            (20, 50, 0), (47, 44, 3), (83, 58, 5), (97, 47, 1.5),
            (163, 52, 4), (178, 60, 2), (206, 46, 6), (243, 55, 3.4),
        )
    )  # fmt: skip

    row = GROUND + 4
    plants = "".join(
        plant(x, row, delay, "grow") for x, delay in ((25, 0.9), (64, 0.3), (192, 0.6), (231, 1.2))
    )
    signs = "".join(
        sign(words, x, row + 2).svg()
        for words, x in (("WEB", 25), ("APP", 64), ("API", 192), ("BOT", 231))
    )
    css = (
        PLANT_CSS
        + """
.grow{animation:2.4s step-end both}
@keyframes grow8{0%{opacity:1}30%,100%{opacity:0}}
@keyframes grow16{0%{opacity:0}30%{opacity:1}60%,100%{opacity:0}}
@keyframes grow24{0%{opacity:0}60%{opacity:1}100%{opacity:0}}
@keyframes grow32{0%{opacity:0}100%{opacity:1}}
.dawn,.dusk,.night,.dark{opacity:0}
.sky,.dark{animation:30s steps(1) -2s infinite}
.dawn{animation-name:dawn}.dusk{animation-name:dusk}.night{animation-name:night}.dark{animation-name:dark}
.dark,.night,.dusk,.dawn{animation-timing-function:steps(6)}
@keyframes dusk{0%,42%{opacity:0}48%,56%{opacity:1}60%,100%{opacity:0}}
@keyframes night{0%,50%{opacity:0}56%,92%{opacity:1}96%,100%{opacity:0}}
@keyframes dawn{0%{opacity:1}5%{opacity:0}88%{opacity:0}92%,100%{opacity:1}}
@keyframes dark{0%{opacity:.3}5%,42%{opacity:0}56%,90%{opacity:1}100%{opacity:.3}}
.sun{animation:sun 30s steps(60) -2s infinite}
@keyframes sun{0%{transform:translateY(48px)}10%,34%{transform:none}52%,96%{transform:translateY(74px)}
100%{transform:translateY(48px)}}
.moon{animation:moon 30s steps(20) -2s infinite}
@keyframes moon{0%,50%{transform:translate(8px,8px)}100%{transform:translate(-8px,-2px)}}
.drift{animation:drift 96s steps(296) infinite}
@keyframes drift{from{transform:translateX(-38px)}to{transform:translateX(258px)}}
.twinkle{animation:twinkle 2.6s step-end infinite}
@keyframes twinkle{0%{opacity:1}50%{opacity:.35}}
.cursor{animation:cursor 1s step-end infinite}
@keyframes cursor{50%{opacity:0}}
.wag{animation:wag 2.4s step-end infinite}.late{animation-delay:-1.1s}
@keyframes wag{0%{transform:none}50%{transform:translateY(1px)}}
.flapA,.flapB{animation:cursor .36s step-end infinite}.flapB{animation-delay:-.18s}
.flutter{animation:flutter 15s steps(75) infinite}
@keyframes flutter{0%{transform:translate(-8px,60px)}14%{transform:translate(38px,46px)}
24%{transform:translate(48px,50px)}40%{transform:translate(92px,40px)}56%{transform:translate(160px,48px)}
66%{transform:translate(172px,44px)}82%{transform:translate(214px,48px)}100%{transform:translate(264px,34px)}}
.day{animation:day 30s steps(4) -2s infinite}
@keyframes day{0%{opacity:0}6%,42%{opacity:1}48%,100%{opacity:0}}
.fly{animation:fly 9s steps(36) infinite}
@keyframes fly{0%{transform:none}25%{transform:translate(5px,-4px)}50%{transform:translate(9px,1px)}
75%{transform:translate(3px,5px)}100%{transform:none}}
.blink{animation:twinkle 1.8s step-end infinite}
"""
    )
    # Corners are cut in steps, so the banner sits well on a light or a dark page.
    clip = f"M3 0H{W - 3}v1h2v2h1V{H - 3}h-1v2h-2v1H3v-1H1v-2H0V3h1V1h2z"
    body = (
        f'<defs>{PLANT_DEFS}<clipPath id="frame"><path d="{clip}"/></clipPath></defs>'
        '<g clip-path="url(#frame)">'
        + "".join(
            f'<g class="sky {name}">{sky(skies[name])}</g>'
            for name in ("day", "dusk", "night", "dawn")
        )
        + f'<g transform="translate(34 26)"><g class="sun">{disc(8.5, SUN, "#ffb84a").svg()}</g></g>'
        + f'<g transform="translate(0 40)"><g class="drift">{cloud.svg()}</g></g>'
        + f'<g transform="translate(0 8)"><g class="drift" style="animation-delay:-52s">{cloud.svg()}</g></g>'
        + hills(70, [(5, 23, 0.4), (3, 11, 1.9)], "#7fb87a", "#a3d08c")
        + hills(77, [(4, 31, 2.2), (2, 9, 0.3)], "#4f9458", "#76b868")
        + ground()
        + plants
        + laptop(105, row).svg()
        + signs
        + f'<g class="day"><g class="flutter">{butterfly}</g></g>'
        + f'<rect class="dark" width="{W}" height="{H}" fill="#071a2c" fill-opacity=".45"/>'
        + f'<g class="dark"><g class="twinkle">{stars[0].svg()}</g>'
        + f'<g class="twinkle late">{stars[1].svg()}</g>{glow}{flies}'
        + f'<g transform="translate(226 20)"><g class="moon">{moon.svg()}</g></g></g>'
        + f'<g transform="translate(0 4)">{Layer().rect(111, GROUND - 29, 34, 22, SCREEN).svg()}'
        + f'{lines.svg()}{screen.svg()}<g class="cursor">{cursor.svg()}</g></g>'
        + f'<g transform="translate({left} 14)">{title.svg()}{leaves}</g>'
        + "</g>"
    )
    picture(
        "banner.svg", W, H,
        "SpeiiHosting: mustard greens grow around a laptop, by day and by night", css, body,
    )  # fmt: skip


# --- How it works ----------------------------------------------------------------------

FOLDER = """
.kkkkkkkk...........
kyyyyyyyyk..........
kyYYYYYYYykkkkkkkkk.
kyYYYYYYYYyyyyyyyyyk
kYYYYYYYYYYYYYYYYYYk
kYYYYYYYYYYYYYYYYYYk
kYYYYkYYYkYYYkYYYYYk
kYYYkYYYYkYYYYkYYYYk
kYYkYYYYkYYYYYYkYYYk
kYYYkYYYkYYYYYkYYYYk
kYYYYkYkYYYYYkYYYYYk
kYYYYYYYYYYYYYYYYYYk
koooooooooooooooooOk
.kkkkkkkkkkkkkkkkkk.
""".split()
CLOUD = """
..........kkkkkk............
........kkwwwwwwkk..........
.......kwwwwwwwwwwk.........
...kkkkwwwwwwwwwwwwkkk......
..kwwwwwwwwwwwwwwwwwwwkk....
.kwwwwwwwwwwwwwwwwwwwwwwk...
kwwwwwwwwwwwwwwwwwwwwwwwwkk.
kwwwwwwwwwwwwwwwwwwwwwwwwwwk
kwwwwwwwwwwwwwwwwwwwwwwwwwwk
kcwwwwwwwwwwwwwwwwwwwwwwwwck
.kccccccccccccccccccccccccck
..kkkkkkkkkkkkkkkkkkkkkkkkk.
""".split()
LOCK = """
..kkkk..
.kyyyyk.
.kykkyk.
kkkkkkkk
kyyyyyyk
kyykkyyk
kyyykyyk
kooooook
kkkkkkkk
""".split()
PHONE = """
.kkkkkkkkkkk.
kssssssssssSk
ksgggggggggSk
ksggggggggGSk
ksggggggggGSk
ksggggggggGSk
ksggggggggGSk
ksggggggggGSk
ksggggggggGSk
ksggggggggGSk
ksggggggggGSk
ksggggggggGSk
ksggggggggGSk
ksggggggggGSk
ksggggggggGSk
ksggggggggGSk
ksGGGGGGGGGSk
ksssssksssssk
kSSSSSkSSSSSk
.kkkkkkkkkkk.
""".split()
MORE = LEAF | {
    "y": "#ffe08a", "Y": "#f5b94a", "o": "#c98f32", "O": "#c98f32", "c": "#c5d6d2", "w": "#ffffff",
    "s": STEEL, "S": SHADE, "g": "#eef6dc", "G": "#d5e6b4",
}  # fmt: skip


def how() -> None:
    w, h, base = 256, 70, 46
    places = ((31, "Your project"), (98, "Your computer"), (163, "Cloudflare"), (226, "Visitors"))
    still = Layer()
    for x, words in places:
        still.text(words, x - width(words) // 2, 56, CREAM)
    still.sprite(FOLDER, 21, base - 18, MORE)
    still.sprite(CLOUD, 149, base - 20, MORE)
    still.sprite(PHONE, 220, base - 23, MORE)
    still.sprite(LOCK, 159, base - 15, MORE)
    # The visitor's phone shows a page: a picture with two lines of text.
    still.rect(223, base - 20, 7, 5, "#8fd2da").rect(223, base - 17, 7, 2, MOSS)
    still.rect(224, base - 18, 3, 1, MOSS).rect(228, base - 19, 1, 1, SUN)
    still.rect(223, base - 13, 7, 1, PINE).rect(223, base - 11, 6, 1, SHADE).rect(
        223, base - 9, 4, 1, SHADE
    )
    machine = laptop(75, base + 1)
    dots = Layer()
    for start, end in ((44, 73), (123, 147), (179, 218)):
        for x in range(start, end, 3):
            dots.rect(x, base - 8, 1, 1, MOSS)
    leaf = Layer().sprite([".kkk.", "khhlk", "khllk", ".kkk."], -2, -2).svg()
    ask = Layer().rect(-1, -1, 3, 2, SUN).outline(INK).svg()
    trips = "".join(
        f'<g transform="translate({x} {base - 8 + shift})"><g class="trip" style="animation-name:{name};'
        f'animation-delay:{delay}s">{what}</g></g>'
        for x, shift, name, delay, what in (
            (43, 0, "deploy", 0, leaf),
            (124, -2, "short", 0.6, leaf), (124, -2, "short", 2.1, leaf),
            (180, -2, "long", 1.4, leaf), (180, -2, "long", 2.9, leaf),
            (124, 3, "shortback", 1.2, ask), (124, 3, "shortback", 2.7, ask),
            (180, 3, "longback", 0.2, ask), (180, 3, "longback", 1.7, ask),
        )
    )  # fmt: skip
    css = """
.trip{opacity:0;animation:3s steps(24) infinite}
@keyframes deploy{0%{opacity:0;transform:none}6%{opacity:1}74%{opacity:1;transform:translateX(26px)}
80%,100%{opacity:0;transform:translateX(26px)}}
@keyframes short{0%{opacity:0;transform:none}5%{opacity:1}45%{opacity:1;transform:translateX(21px)}
50%,100%{opacity:0;transform:translateX(21px)}}
@keyframes shortback{0%{opacity:0;transform:translateX(21px)}5%{opacity:1}45%{opacity:1;transform:none}
50%,100%{opacity:0;transform:none}}
@keyframes long{0%{opacity:0;transform:none}5%{opacity:1}45%{opacity:1;transform:translateX(36px)}
50%,100%{opacity:0;transform:translateX(36px)}}
@keyframes longback{0%{opacity:0;transform:translateX(36px)}5%{opacity:1}45%{opacity:1;transform:none}
50%,100%{opacity:0;transform:none}}
.beat{animation:beat 1.5s step-end infinite}@keyframes beat{50%{transform:translateY(-1px)}}
.cursor{animation:cursor 1s step-end infinite}@keyframes cursor{50%{opacity:0}}
"""
    clip = f"M3 0H{w - 3}v1h2v2h1V{h - 3}h-1v2h-2v1H3v-1H1v-2H0V3h1V1h2z"
    body = (
        f'<path fill="{SCREEN}" d="{clip}"/>{dots.svg()}{trips}{still.svg()}{machine.svg()}'
        f'<g class="beat">{Layer().sprite(SMALL, 90, base - 24).svg()}</g>'
        f'<g class="cursor">{Layer().rect(109, base - 12, 3, 2, LIME).svg()}</g>'
    )
    picture(
        "how-it-works.svg", w, h,
        "Your project goes to your computer, and visitors reach it through Cloudflare", css, body,
    )  # fmt: skip


# --- Download button -------------------------------------------------------------------


def button() -> None:
    words = "Download for Windows"
    w, h = width(words) + 34, 24
    clip = f"M2 0H{w - 2}v1h1v1h1V{h - 2}h-1v1h-1v1H2v-1H1v-1H0V2h1V1h1z"
    face = Layer().rect(2, 2, w - 4, h - 6, PINE).rect(2, 2, w - 4, 1, MOSS)
    face.rect(2, h - 4, w - 4, 2, "#1f5224")
    face.text(words, 26, 8, CREAM)
    arrow = Layer()
    arrow.rect(12, 5, 3, 5, LIME).rect(10, 8, 7, 1, LIME).rect(11, 9, 5, 1, LIME)
    arrow.rect(12, 10, 3, 1, LIME).rect(13, 11, 1, 1, LIME)
    tray = Layer().rect(8, 14, 11, 2, LIME).rect(8, 12, 2, 2, LIME).rect(17, 12, 2, 2, LIME)
    css = """
.arrow{animation:arrow 1.6s step-end infinite}
@keyframes arrow{0%{transform:none}25%{transform:translateY(1px)}50%{transform:translateY(2px)}75%{transform:translateY(1px)}}
"""
    body = (
        f'<path fill="{INK}" d="{clip}"/>{face.svg()}{tray.svg()}<g class="arrow">{arrow.svg()}</g>'
    )
    picture("download.svg", w, h, words, css, body)


# --- What you can host -----------------------------------------------------------------


def kinds() -> None:
    window = Layer().rect(1, 2, 18, 16, INK).rect(2, 3, 16, 3, GREEN).rect(2, 7, 16, 10, "#eef6dc")
    for x, color in ((3, CREAM), (5, CREAM), (7, CREAM)):
        window.rect(x, 4, 1, 1, color)
    css = """
.a{animation:a 1.2s step-end infinite}@keyframes a{50%{opacity:0}}
.b{animation:b 1.6s step-end infinite}@keyframes b{25%{transform:translateX(1px)}50%{transform:translateX(2px)}75%{transform:translateX(1px)}}
.c{animation:c 3.2s step-end infinite}@keyframes c{0%{transform:none}90%{transform:scaleY(.34)}}
"""
    web = Layer().rect(4, 9, 7, 2, MOSS).rect(4, 12, 11, 1, SHADE).rect(4, 14, 8, 1, SHADE)
    app = Layer().rect(4, 9, 5, 6, GREEN).rect(11, 9, 5, 2, SHADE)
    code = Layer().rect(1, 2, 18, 16, INK).rect(2, 3, 16, 14, SCREEN)
    brace = ["..##", ".#..", ".#..", "#...", ".#..", ".#..", "..##"]
    for rows, x in ((brace, 4), ([row[::-1] for row in brace], 12)):
        for j, row in enumerate(rows):
            for i, key in enumerate(row):
                if key == "#":
                    code.rect(x + i, 7 + j, 1, 1, LIME)
    robot = Layer().rect(9, 1, 2, 3, INK).rect(3, 4, 14, 11, INK).rect(4, 5, 12, 9, GREEN)
    robot.rect(4, 5, 12, 1, LIME).rect(4, 13, 12, 1, MOSS).rect(1, 7, 2, 5, INK).rect(
        17, 7, 2, 5, INK
    )
    robot.rect(5, 7, 10, 4, INK).rect(8, 12, 4, 1, INK).rect(6, 15, 8, 3, INK).rect(
        7, 15, 6, 2, MOSS
    )
    eyes = Layer().rect(6, 8, 2, 2, SUN).rect(12, 8, 2, 2, SUN)
    for name, title, body in (
        ("website", "Website", window.svg() + web.svg() + f'<g class="a">{Layer().rect(13, 9, 2, 2, PINE).svg()}</g>'),
        ("app", "Web app", window.svg() + app.svg() + f'<g class="b">{Layer().rect(11, 13, 3, 2, "#ff9d5c").svg()}</g>'),
        ("api", "API", code.svg() + f'<g class="b">{Layer().rect(8, 10, 2, 1, SUN).svg()}</g>'),
        ("bot", "Bot", robot.svg() + f'<g class="a">{Layer().rect(9, 0, 2, 2, SUN).svg()}</g>{eyes.svg()}'),
    ):  # fmt: skip
        picture(f"{name}.svg", 20, 20, title, css, body)


# --- Footer ----------------------------------------------------------------------------


def garden() -> None:
    w, h, base = 256, 42, 36
    soil = Layer().rect(0, base - 2, w, h - base + 2, SOIL).rect(0, base - 2, w, 1, MOSS)
    rng = random.Random(9)
    for x in range(w):
        if rng.random() < 0.4:
            soil.rect(x, base - 3, 1, 1, GREEN)
        if rng.random() < 0.5:
            soil.rect(x, base + rng.randrange(1, 5), 2, 1, FURROW)
    snail = [
        "...kkkk......",
        "..kooook..k.k",
        ".koOkkook.k.k",
        ".kokookok.kkk",
        ".kookkook.kyk",
        ".kkoooookkyyk",
        "kyyyyyyyyyyk.",
        ".kkkkkkkkkk..",
    ]
    css = (
        PLANT_CSS
        + """
.season{animation:14s step-end infinite both}
@keyframes season8{0%{opacity:1}8%,100%{opacity:0}}
@keyframes season16{0%{opacity:0}8%{opacity:1}17%,100%{opacity:0}}
@keyframes season24{0%{opacity:0}17%{opacity:1}27%,100%{opacity:0}}
@keyframes season32{0%{opacity:0}27%{opacity:1}96%,100%{opacity:0}}
.snail{animation:snail 70s steps(280) infinite}
@keyframes snail{from{transform:translateX(-14px)}to{transform:translateX(258px)}}
"""
    )
    plants = "".join(
        plant(x, base, -14 + i * 0.7, "season") for i, x in enumerate(range(20, 250, 36))
    )
    crawl = Layer().sprite(
        snail, 0, base - 5, MORE | {"o": "#e58a5a", "O": "#ffd0a0", "y": "#f3e2b0"}
    )
    body = f'<defs>{PLANT_DEFS}</defs>{plants}{soil.svg()}<g class="snail">{crawl.svg()}</g>'
    picture(
        "garden.svg", w, h, "A row of mustard greens growing, and a snail passing by", css, body
    )


if __name__ == "__main__":
    banner()
    how()
    button()
    kinds()
    garden()
