"""The sprite sheet of the web map: fill patterns, map symbols and road shields (ADR-0012).

The symbols are redrawn from Karta 1:50 000. For each point type, the raster was cut out around
every point (turned by its `rotation`) and the median taken, which leaves the symbol without its
surroundings. The shapes below trace that picture, in raster pixels (0.1 mm on paper) from the
point: x to the right, y down. They are painted in order, so a later shape covers an earlier one.

The dark sheet (`sprite-night`) has the same images in night colours, from the Garmin map's
`stylegen.night`: patterns as marks, light shapes and road shields as fills, the rest as inks.
"""

from __future__ import annotations

import json
import math
import struct
import zlib
from pathlib import Path

import numpy as np

from .stylegen import night as night_colour

SPRITE = "sprite"
NIGHT = "-night"  # the dark sheet: sprite-night.png and so on
NIGHT_LIGHT = 0.85  # shapes lighter than this are backgrounds and turn dark
SAMPLES = 4  # antialiasing: samples per pixel and axis

DARK = "#4E4E4E"
BLACK = "#323232"
GREY = "#7F7F7F"
MAGENTA = "#C44982"
REST = "#A92667"
WHITE = "#FFFFFF"
WATER = "#00A6FF"
SPORT = "#D0F2D0"


def disc(colour: str, x: float, y: float, r: float) -> tuple:
    return ("disc", colour, x, y, r)


def ring(colour: str, x: float, y: float, r: float, width: float) -> tuple:
    return ("ring", colour, x, y, r, width)


def line(colour: str, width: float, *points: tuple[float, float], cap: str = "round") -> tuple:
    return ("line", colour, width, points, cap)


def poly(colour: str, *points: tuple[float, float]) -> tuple:
    return ("poly", colour, points)


def rect(colour: str, x0: float, y0: float, x1: float, y1: float) -> tuple:
    return poly(colour, (x0, y0), (x1, y0), (x1, y1), (x0, y1))


def wave(colour: str, x0: float, x1: float, y: float, width: float) -> tuple:
    """A wavy line with three crests."""
    xs = [x0 + (x1 - x0) * i / 18 for i in range(19)]
    return line(
        colour, width, *((x, y + 0.5 * math.cos(i * math.pi / 3)) for i, x in enumerate(xs))
    )


def badge(colour: str, *letter: tuple) -> list[tuple]:
    """A white disc with a ring and a letter."""
    return [disc(WHITE, 0, 0, 13.5), ring(colour, 0, 0, 13.4, 1.2), *letter]


def box(colour: str, half: float, *inside: tuple) -> list[tuple]:
    """A square outline."""
    c = half - 0.6
    return [line(colour, 1.2, (-c, -c), (c, -c), (c, c), (-c, c), (-c, -c), cap="butt"), *inside]


def star(colour: str) -> list[tuple]:
    ends = [(6.4 * math.sin(a), 6.4 * math.cos(a)) for a in (0, math.pi / 3, 2 * math.pi / 3)]
    return [line(colour, 2.5, (x, y), (-x, -y)) for x, y in ends]


def pentagram(colour: str, outer: float, inner: float) -> list[tuple]:
    """A five-pointed star, one point up."""
    return [
        poly(
            colour,
            *(
                (r * math.sin(i * math.pi / 5), -r * math.cos(i * math.pi / 5))
                for i, r in enumerate((outer, inner) * 5)
            ),
        )
    ]


def field() -> list[tuple]:
    return [rect(DARK, -10.2, -7.3, 10.2, 7.3), rect(SPORT, -8.6, -5.7, 8.6, 5.7)]


SHOOTING_RANGE = [
    line(DARK, 1.9, (-19, 0), (-6, 0)),
    poly(DARK, (-6.6, -4.3), (-6.6, 4.3), (-1.4, 0)),
    line(DARK, 2, (0.5, -4), (0.5, 4)),
]

SYMBOLS: dict[str, list[tuple]] = {
    # Along lines: pylons of power lines and the leaning ticks of reindeer fences
    "route-dot": [disc(MAGENTA, 0, 0, 2.75)],
    "pole": [disc("#505050", 0, 0, 2)],
    "pylon": [disc("#505050", 0, 0, 3.5)],
    "pylon-large": [disc("#505050", 0, 0, 4.5)],
    "pylon-largest": [disc("#505050", 0, 0, 6)],
    "fence": [
        line("#464646", 1.4, (-5, -5.2), (-0.2, 5.2), cap="butt"),
        line("#464646", 1.4, (0.2, -5.2), (5, 5.2), cap="butt"),
    ],
    # Buildings
    "house": [rect(GREY, -2.6, -2.6, 2.6, 2.6)],
    "house-large": [rect(GREY, -4.7, -2.4, 4.7, 2.4)],
    "house-largest": [rect(GREY, -7.7, -2.4, 7.7, 2.4)],
    "cabin": [rect(GREY, -4, -4, 4, 4)],
    "church": [
        rect(DARK, -10, -2.3, 10.2, 2.3),
        rect(DARK, -4.4, -7.7, 0.2, 7.7),
    ],
    "temple": [
        disc(DARK, 0, -8.6, 2.1),
        poly(DARK, (-9.2, -1.5), (-1, -6.8), (1, -6.8), (9.2, -1.5), (9.2, 0.3), (-9.2, 0.3)),
        rect(DARK, -7, 0, -3.5, 9.7),
        rect(DARK, 3.5, 0, 7, 9.7),
    ],
    "belfry": [disc("#464646", 0, 0, 3.6)],
    "manor": [
        rect(DARK, -6.5, -2.2, 6.5, 2.8),
        rect(DARK, -6.5, 0, -3.8, 6.7),
        rect(DARK, 3.8, 0, 6.5, 6.7),
    ],
    "castle": [
        line(DARK, 3.7, (-7.2, -2.4), (-5.3, 0), (5.3, 0), (7.2, -2.4)),
        line(DARK, 3.6, (-5.3, 0), (-5.3, 6)),
        line(DARK, 3.6, (5.3, 0), (5.3, 6)),
    ],
    "tower": [
        disc(DARK, 0, 0, 4.2),
        line(DARK, 1.8, (-8.7, 0), (8.7, 0)),
        line(DARK, 1.8, (0, -8.7), (0, 8.7)),
    ],
    "mast": [
        disc(DARK, 0, 0, 4.9),
        line(DARK, 1.9, (-6.7, -6.7), (6.7, 6.7)),
        line(DARK, 1.9, (-6.7, 6.7), (6.7, -6.7)),
    ],
    "chimney": [disc(GREY, 0, 0, 6), disc(WHITE, 0, 0, 2.7)],
    "windmill": [
        line(DARK, 1.1, (-4.2, -9), (4.2, 9)),
        line(DARK, 1.1, (-4.2, 9), (4.2, -9)),
        disc(DARK, -1.4, 0, 1.9),
    ],
    "wind-turbine": [
        line(DARK, 2.2, (-6.3, 0), (-2, 0)),
        line(DARK, 2.2, (3.3, -3), (5.6, -7)),
        line(DARK, 2.2, (3.3, 3), (5.6, 7)),
        disc(DARK, 1.3, 0, 0.9),
    ],
    "nuclear": [
        disc(DARK, 0, 0, 10.2),
        disc("#FFFF73", 0, 0, 8.5),
        poly(DARK, (-5.2, -6), (-3.2, -6), (-1.7, -0.8), (-7, -0.8)),
        poly(DARK, (5.2, -6), (3.2, -6), (1.7, -0.8), (7, -0.8)),
        poly(DARK, (-1.7, 2.4), (1.7, 2.4), (3, 6.4), (-3, 6.4)),
        disc(DARK, 0, -0.2, 1.1),
    ],
    "lighthouse": [*pentagram(DARK, 11, 4.4), disc(WHITE, 0, 0, 3.8)],
    "fort": [
        line(DARK, 2.8, (-8.8, 5.8), (-5.5, -5), (5.5, -5), (8.8, 5.8), cap="butt"),
        poly(DARK, (-4, 5.8), (-4, 3.6), (-1.6, -0.8), (1.6, -0.8), (4, 3.6), (4, 5.8)),
    ],
    # Mountain huts and trails
    "goahti": [poly(DARK, (0, -6.5), (-4.2, 3.8), (4.2, 3.8))],
    "shelter": [line(MAGENTA, 1.8, (0, -8.8), (-4.6, 5.7), (4.6, 5.7), (0, -8.8))],
    "rest-hut": [poly(MAGENTA, (0, -13), (-6.5, 6.3), (6.5, 6.3))],
    "overnight-hut": [rect("#B800B8", -5.6, -5.6, 5.6, 5.6)],
    "mountain-station": box(MAGENTA, 9.5, rect(MAGENTA, -5.2, -5.2, 5.2, 5.2)),
    "footbridge": [
        line(MAGENTA, 3.1, (-11, -8.9), (-7.2, -4.2), (7.2, -4.2), (11, -8.9)),
        line(MAGENTA, 3.1, (-11, 8.9), (-7.2, 4.2), (7.2, 4.2), (11, 8.9)),
    ],
    "ford": [
        line(MAGENTA, 2, (-11.3, -6.7), (11.3, 6.7)),
        line(MAGENTA, 2, (-11.3, 6.7), (11.3, -6.7)),
    ],
    "trail-parking": box(
        MAGENTA,
        10,
        line(MAGENTA, 2.4, (-3, 7), (-3, -5.6), (1, -5.6), (3.3, -4.2), (3.6, -2.2), (3.3, -0.4)),
        line(MAGENTA, 2.4, (3.3, -0.4), (1, 1), (-3, 1)),
    ),
    "emergency-phone": [
        line(MAGENTA, 1.9, (-9.8, -9.8), (9.8, -9.8), (9.8, 9.8), (-9.8, 9.8), (-9.8, -9.8)),
        line(MAGENTA, 3, (-3.6, -6), (-1, -5.6), (2, -2.4), (4.2, 1.6), (4.2, 4.6), (3, 6)),
        disc(MAGENTA, -3.9, -5.4, 2.3),
        disc(MAGENTA, 2.5, 5.7, 2.3),
    ],
    "storm-bell": [disc(MAGENTA, 0, 0, 6)],
    "beacon": [*pentagram(MAGENTA, 8, 3.6), disc(WHITE, 0, 0, 2.4)],
    "snowmobile": [
        disc("#FFFFF2", 0, 0, 17.5),
        ring("#FF9600", 0, 0, 17.6, 2),
        poly(
            "#FF9600",
            *((-12.3, 1.1), (-5.3, -6.3), (-2.7, -6.2), (-3.5, -2.8), (0, 0.2), (6.1, -2.7)),
            *((11.4, -2.7), (11.8, 2.4), (13, 4.1), (12.2, 6.3), (0.5, 6.3), (-1.4, 4.1)),
            *((-7.3, 3.3), (-12, 2)),
        ),
        poly(
            "#FF9600",
            *((2.2, -11.4), (4.7, -10.9), (6.3, -5.9), (6.3, -0.5), (1.3, -0.5), (2, -7)),
        ),
        disc("#FF9600", 2.2, -13, 1.6),
        line("#FF9600", 1.4, (3, -8), (-2.8, -7)),
        line("#FF9600", 1, (-4.4, -6), (-3.4, -11)),
        line("#FF9600", 1.5, (4, -4.2), (-0.4, -3.8), (-1, -1)),
        line("#FF9600", 1.3, (-13.9, 4), (-12.7, 5.8), (-3, 5.8)),
    ],
    # Recreation and harbours
    "bathing": [
        disc(MAGENTA, 0, -7, 2.6),
        disc(MAGENTA, 0, -5.6, 2.4),
        poly(
            MAGENTA,
            *((-5.6, 1.6), (-2, -0.6), (-0.9, -1.4), (-0.9, -4), (0.9, -4), (0.9, -1.4)),
            *((2, -0.6), (5.6, 1.6)),
        ),
        wave(MAGENTA, -7.4, 7.4, 4.1, 1.8),
        wave(MAGENTA, -7.4, 7.4, 7.4, 1.8),
    ],
    "camping": [
        line(MAGENTA, 1.4, (-1.9, -7.2), (6.2, 6.6), (-6.2, 6.6), (1.9, -7.2)),
        poly(MAGENTA, (0, 1.6), (-2.4, 6.6), (2.4, 6.6)),
    ],
    "guest-harbour": [
        ring(MAGENTA, 0, -5.3, 2.4, 0.9),
        line(MAGENTA, 1.5, (-2.4, -2.1), (2.4, -2.1)),
        line(MAGENTA, 1.6, (0, -2.5), (0, 6.6)),
        line(MAGENTA, 1.5, (-6.4, 3.7), (-3.4, 5.9), (0, 6.6), (3.4, 5.9), (6.4, 3.7)),
        rect(MAGENTA, -7.5, 2.6, -5, 5),
        rect(MAGENTA, 5, 2.6, 7.5, 5),
    ],
    "boat-harbour": [
        poly(MAGENTA, (0, -9.1), (0, 4.7), (-6.1, 4.7)),
        poly(MAGENTA, (1.4, -4.9), (1.4, 4.7), (6.5, 4.7)),
        poly(MAGENTA, (-9.2, 5.5), (9.3, 5.5), (8.3, 8.4), (5.8, 9.4), (-4.2, 9.4), (-7.2, 7.9)),
    ],
    "sports": [
        *(disc(SPORT, x, y, 5) for x, y in ((-6.3, -3.2), (6.3, -3.2), (0, 3.2))),
        *(ring(MAGENTA, x, y, 5.2, 1.9) for x, y in ((-6.3, -3.2), (6.3, -3.2), (0, 3.2))),
    ],
    "pitch": field(),
    "shooting-range": SHOOTING_RANGE,
    "harbour": [
        rect("#5F5F5F", -10.1, 1.5, -5.8, 9.8),
        line("#5F5F5F", 0.9, (-6.2, 1.9), (-2.6, -0.6)),
        poly("#5F5F5F", (-3.9, -3.4), (2.4, -5.8), (8.9, -3.4), (6.3, 5), (-1.5, 5)),
        line(
            "#5F5F5F",
            1.2,
            (-2.2, -4),
            (-1.9, -6.6),
            (-0.6, -7.7),
            (5.4, -7.7),
            (6.8, -6.6),
            (7, -4),
        ),
        rect("#5F5F5F", 1.1, -10.2, 3.8, -7.4),
        wave("#5F5F5F", -4, 9, 5, 1.8),
        wave("#5F5F5F", -4, 9, 8.6, 1.8),
    ],
    "sea-rescue": [
        ring("#5F5F5F", 0, 0, 7.4, 5),
        *(
            rect(WHITE, x0, y0, -x0 if x0 == -2.3 else x0 + 2.8, y0 + 2.8 if x0 == -2.3 else 2.3)
            for x0, y0 in ((-2.3, -8.8), (-2.3, 6), (-8.8, -2.3), (6, -2.3))
        ),
    ],
    # Roads and railways
    "station": badge(
        "#666666",
        line(
            "#5F5F5F",
            3.1,
            *(
                (-0.6, -6.4),
                (3, -6.4),
                (3, 4),
                (1.9, 6.2),
                (-0.4, 7),
                (-2.7, 6.2),
                (-3.8, 4),
                (-3.8, 3),
            ),
            cap="butt",
        ),
    ),
    "heliport": badge(
        "#464646",
        rect("#464646", -6.6, -8, -3.5, 8.2),
        rect("#464646", 3.5, -8, 6.6, 8.2),
        rect("#464646", -4, -1.6, 4, 1.4),
    ),
    "barrier": [
        line(DARK, 1.2, (-5.9, 0), (5.9, 0)),
        disc(DARK, -5.9, 0, 2.2),
        disc(DARK, 5.9, 0, 2.2),
    ],
    "turning-place": [disc(WHITE, 0, 0, 5), ring("#464646", 0, 0, 5, 1.3)],
    "rest-area": [
        poly(REST, (3, -11.8), (6.6, -2.7), (7.2, -1.8), (-1.2, -1.8), (-0.6, -2.7)),
        rect(REST, 2.5, -2, 3.5, 3.5),
        rect(REST, -7.5, -0.5, -1.3, 0.9),
        rect(REST, -5.8, 0.5, -3, 3.5),
        rect(REST, -7.5, 2.7, 7.5, 4.2),
    ],
    "transformer": [disc(WHITE, 0, 0, 4), ring(DARK, 0, 0, 3.9, 1.4), disc(DARK, 0, 0, 1)],
    # Water
    "flow": [line(WATER, 1, (-2.4, -4), (2.6, 0), (-2.4, 4))],
    "flow-large": [
        line(WATER, 1.6, (-9, 0), (9, 0)),
        line(WATER, 1.6, (5.2, -3.4), (9, 0), (5.2, 3.4)),
    ],
    "lock": [
        line(BLACK, 1.5, (-5.5, -5.8), (-1.2, 0), (-5.5, 5.8)),
        line(BLACK, 1.5, (0.8, -5.8), (5.5, 0), (0.8, 5.8)),
    ],
    "dam": [
        poly(DARK, (-9.2, -7.4), (9.2, -7.4), (6.8, -0.4), (-6.8, -0.4)),
        poly(WHITE, (-6.8, -5.8), (6.8, -5.8), (5.5, -2), (-5.5, -2)),
    ],
    # Heritage, nature and heights
    "ancient-monument": [
        line(BLACK, 1.5, (-4.8, -16.6), (-4.8, -0.6)),
        line(BLACK, 1.5, (-4.8, -16.6), (3, -12.6), (-3.6, -9), (3.8, -0.6)),
    ],
    "ancient-monument-small": [disc(BLACK, 0, 0, 2.6)],
    "milestone": [disc(BLACK, 0, 0, 2.1), line(BLACK, 1.3, (0, 0), (13, 0))],
    "ruin": [
        line(
            BLACK,
            2.6,
            *(
                (-11.2, -4.4),
                (2, -4.4),
                (2, -14.7),
                (9.9, -14.7),
                (9.9, 3.4),
                (-11.2, 3.4),
                (-11.2, -5.7),
            ),
            cap="butt",
        )
    ],
    "mine": [line(BLACK, 2.7, (-6.2, -18.2), (0, -3), (6.2, -18.2), cap="butt")],
    "natural-monument": star("#87CE5A"),
    "natural-object": star("#969696"),
    "trig-point": [
        line(DARK, 1.3, (0, -8.3), (-7, 3.6), (7, 3.6), (0, -8.3)),
        disc(DARK, 0, 0, 1.4),
    ],
    "spot-height": [disc("#464646", 0, 0, 1.9)],
    "border-cairn": [disc(WHITE, 0, 0, 7), ring(DARK, 0, 0, 7, 2), disc(DARK, 0, 0, 1.9)],
    # Road shields; MapLibre stretches them to the number
    "shield": [rect("#40A8D9", -8, -6, 8, 6)],
    "shield-e": [rect("#419821", -8, -6, 8, 6)],
}

# Fill patterns: (width, height, colour, how). `line` is one horizontal line per tile, `blots`
# irregular spots covering a quarter of the area, `triangles` the outlines in BOULDERS and a
# number is the radius of a dot in the middle. MapLibre lets a pattern grow to twice its size
# between two whole zooms, so all but the thicket are drawn at 2/3 to 3/4 of the raster's size.
PATTERNS: dict[str, tuple[int, int, str, str | float]] = {
    "marsh": (16, 4, "#D06A08", "line"),
    "marsh-wet": (16, 3, "#00A6FF", "line"),
    "thicket": (64, 64, "#B6E7A5", "blots"),
    "boulders": (36, 36, DARK, "triangles"),
    "orchard": (8, 8, "#009240", 1.3),
}
# The triangles of Blockig mark, which the raster map repeats every 54 x 53 px
BOULDERS_SIZE = (54, 53)
BOULDERS = (
    ((8.8, 4.3), (16, 0.6), (18.5, 3.7)),
    ((3.7, 5.8), (0.6, 9), (6.3, 15.3)),
    ((13.6, 11.3), (17.5, 12.3), (17.3, 19)),
    ((25.5, 5.7), (30.8, 9.6), (27.6, 14)),
    ((33.3, 50.8), (31.7, 54.4), (39, 56.7)),
    ((38.6, 7.7), (43.3, 9.7), (42.3, 18.5)),
    ((49.6, 21.2), (53, 18.8), (53, 26.5)),
    ((11, 22.8), (5, 28.5), (10, 31)),
    ((20.5, 24.6), (25.4, 30.2), (21.5, 31.6)),
    ((35.2, 20.6), (38.8, 24.6), (31, 28.2)),
    ((46.4, 27.6), (48.4, 35.6), (43.8, 36.4)),
    ((52.4, 34), (53.6, 39.8), (59, 39.9)),
    ((16, 37.2), (15.5, 45.4), (11, 45)),
    ((22.8, 41.2), (23.6, 49.6), (28, 48.5)),
    ((30.8, 37), (38.3, 40.6), (35.5, 43.5)),
    ((43.3, 45.2), (46.2, 44.8), (45.3, 53)),
    ((53.7, 47.2), (59, 47.4), (51.8, 53.6)),
)
# Waves (cycles per tile in x and y, phase) whose sum makes the blots; whole cycles tile seamlessly.
WAVES = ((3, 5, 0.4), (-5, 4, 2.1), (7, 2, 4.4), (-2, 8, 1.3), (6, -7, 5.2), (9, 5, 3.0))
BLOT_LEVEL = 1.15  # sum of the waves above which a point is inside a blot


def _grid(x0: float, y0: float, width: int, height: int, ratio: int):
    """Sample positions of an image: arrays of x and y, `SAMPLES` per pixel."""
    step = ratio * SAMPLES
    xs = x0 + (np.arange(width * step) + 0.5) / step
    ys = y0 + (np.arange(height * step) + 0.5) / step
    return np.meshgrid(xs, ys)


def _inside_line(x, y, width: float, points, cap: str):
    inside = np.zeros(x.shape, bool)
    last = len(points) - 2
    for i, ((x0, y0), (x1, y1)) in enumerate(zip(points, points[1:], strict=False)):
        dx, dy = x1 - x0, y1 - y0
        along = ((x - x0) * dx + (y - y0) * dy) / (dx * dx + dy * dy)
        near = np.clip(along, 0, 1)
        hit = (x - x0 - near * dx) ** 2 + (y - y0 - near * dy) ** 2 <= (width / 2) ** 2
        if cap == "butt":  # joints stay round
            hit &= (along >= 0) | (i > 0)
            hit &= (along <= 1) | (i < last)
        inside |= hit
    return inside


def _inside_poly(x, y, points):
    inside = np.zeros(x.shape, bool)
    for (x0, y0), (x1, y1) in zip(points, (*points[1:], points[0]), strict=True):
        if y0 != y1:
            crosses = (y0 > y) != (y1 > y)
            inside ^= crosses & (x < (x1 - x0) * (y - y0) / (y1 - y0) + x0)
    return inside


def _inside(shape: tuple, x, y):
    kind, _, *args = shape
    if kind == "disc":
        return (x - args[0]) ** 2 + (y - args[1]) ** 2 <= args[2] ** 2
    if kind == "ring":
        return np.abs(np.hypot(x - args[0], y - args[1]) - args[2]) <= args[3] / 2
    if kind == "line":
        return _inside_line(x, y, *args)
    return _inside_poly(x, y, *args)


def _reach(shape: tuple) -> float:
    """The farthest the shape gets from the point, along x or y."""
    kind, _, *args = shape
    if kind == "disc":
        return max(abs(args[0]), abs(args[1])) + args[2]
    if kind == "ring":
        return max(abs(args[0]), abs(args[1])) + args[2] + args[3] / 2
    points, extra = (args[1], args[0] / 2) if kind == "line" else (args[0], 0)
    return max(max(abs(a), abs(b)) for a, b in points) + extra


def _rgb(colour: str) -> tuple[int, ...]:
    return tuple(bytes.fromhex(colour[1:]))


def _lightness(colour: str) -> float:
    rgb = _rgb(colour)
    return (max(rgb) + min(rgb)) / 510


def _symbol_night(name: str, colour: str) -> str:
    """Night colour of a shape: a shield or a light background turns dark, the rest turns light."""
    role = "fill" if name.startswith("shield") or _lightness(colour) > NIGHT_LIGHT else "ink"
    return night_colour(colour, role)


def _reduce(paint, filled, ratio_height: int, ratio_width: int):
    """Average the samples of each pixel; colours are weighted by coverage."""
    shape = (ratio_height, SAMPLES, ratio_width, SAMPLES)
    count = filled.reshape(shape).sum((1, 3))
    total = (paint * filled[..., None]).reshape(*shape, 3).sum((1, 3))
    rgb = np.where(count[..., None] > 0, total / np.maximum(count, 1)[..., None], 0)
    alpha = count * 255 / SAMPLES**2
    return np.concatenate([rgb, alpha[..., None]], 2).round().astype(np.uint8)


def symbol(name: str, ratio: int, night: bool = False):
    """RGBA pixels of a symbol; the point is in the middle of the image."""
    shapes = SYMBOLS[name]
    half = math.ceil(max(_reach(s) for s in shapes))
    if name.startswith("shield"):  # no transparent edge: the text is fitted to the whole image
        x, y = _grid(-8, -6, 16, 12, ratio)
        size = (12 * ratio, 16 * ratio)
    else:
        x, y = _grid(-half, -half, 2 * half, 2 * half, ratio)
        size = (2 * half * ratio, 2 * half * ratio)
    paint, filled = np.zeros((*x.shape, 3)), np.zeros(x.shape, bool)
    for shape in shapes:
        hit = _inside(shape, x, y)
        paint[hit] = _rgb(_symbol_night(name, shape[1]) if night else shape[1])
        filled |= hit
    return _reduce(paint, filled, *size)


def pattern(name: str, ratio: int, night: bool = False):
    """RGBA pixels of one tile of a fill pattern."""
    w, h, colour, how = PATTERNS[name]
    if night:
        colour = night_colour(colour, "mark")
    x, y = _grid(0, 0, w, h, ratio)
    if how == "line":
        filled = y < 0.75
    elif how == "blots":
        turn = 2 * np.pi
        filled = sum(np.sin(turn * (a * x / w + b * y / h) + p) for a, b, p in WAVES) > BLOT_LEVEL
    elif how == "triangles":
        filled = np.zeros(x.shape, bool)
        dw, dh = BOULDERS_SIZE
        x, y = x * dw / w, y * dh / h
        for corners in BOULDERS:  # those over the edge go on at the other side
            for dx, dy in ((0, 0), (dw, 0), (0, dh), (dw, dh)):
                filled |= _inside_line(x + dx, y + dy, 1.1, (*corners, corners[0]), "round")
    else:
        filled = (x - w / 2) ** 2 + (y - h / 2) ** 2 <= how**2
    paint = np.broadcast_to(np.array(_rgb(colour), float), (*x.shape, 3))
    return _reduce(paint, filled, h * ratio, w * ratio)


def sprite_sheet(ratio: int, night: bool = False) -> tuple[np.ndarray, dict]:
    """All images in rows: RGBA pixels and the MapLibre index; the night sheet has the same."""
    images = {name: pattern(name, ratio, night) for name in PATTERNS}
    images |= {name: symbol(name, ratio, night) for name in SYMBOLS}
    width, gap = 256 * ratio, ratio
    index, x, y, row = {}, 0, 0, 0
    for name, image in sorted(images.items(), key=lambda i: (-i[1].shape[0], i[0])):
        h, w = image.shape[:2]
        if x + w > width:
            x, y, row = 0, y + row + gap, 0
        index[name] = {"x": x, "y": y, "width": w, "height": h, "pixelRatio": ratio}
        x, row = x + w + gap, max(row, h)
    sheet = np.zeros((y + row, width, 4), np.uint8)
    for name, at in index.items():
        sheet[at["y"] : at["y"] + at["height"], at["x"] : at["x"] + at["width"]] = images[name]
    return sheet, dict(sorted(index.items()))


def png(rgba: np.ndarray) -> bytes:
    """A minimal RGBA PNG."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    height, width = rgba.shape[:2]
    rows = b"".join(b"\0" + rgba[y].tobytes() for y in range(height))
    head = struct.pack(">2I5B", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", head)
        + chunk(b"IDAT", zlib.compress(rows, 9))
        + chunk(b"IEND", b"")
    )


def write_sprites(dest: Path, night: bool = False) -> list[Path]:
    """Write `sprite.png`/`.json` and the `@2x` pair; MapLibre picks by screen density.
    With `night` the dark sheet, `sprite-night`."""
    out = []
    name = SPRITE + (NIGHT if night else "")
    for ratio, suffix in ((1, ""), (2, "@2x")):
        sheet, index = sprite_sheet(ratio, night)
        image, meta = dest / f"{name}{suffix}.png", dest / f"{name}{suffix}.json"
        image.write_bytes(png(sheet))
        meta.write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8")
        out += [image, meta]
    return out
