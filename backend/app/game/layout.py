"""Reshape a captured text box into something the OCR model reads well.

manga-ocr squeezes whatever it is given into a small square. A manga speech bubble survives
that; a game's dialogue box (one or two very wide lines in a lot of empty space) does not: the
characters end up a few pixels wide and the model invents text. So before reading, this finds
the lines of text, trims the empty space around them and re-wraps long lines into short rows
stacked on top of each other, cutting between characters.
"""
from __future__ import annotations

import math

import numpy as np
from PIL import Image

MAX_CHARS = 12      # a line up to about this many characters wide is read as it is
ROW_CHARS = 9       # longer lines are cut into rows of about this many


def _text_mask(gray: np.ndarray) -> np.ndarray | None:
    """Which pixels are text: game text is near-white on something darker, or near-black on something lighter."""
    bright, dark, n = gray > 190, gray < 60, gray.size
    nb, nd = int(bright.sum()), int(dark.sum())
    if 0.003 * n <= nb <= 0.35 * n:
        return bright
    if 0.003 * n <= nd <= 0.35 * n and nb > nd:
        return dark
    return None


def _runs(flags: np.ndarray) -> list[tuple[int, int]]:
    """[start, end) of each run of True."""
    padded = np.concatenate(([False], flags, [False]))
    edges = np.flatnonzero(padded[1:] != padded[:-1])
    return list(zip(edges[::2].tolist(), edges[1::2].tolist()))


def _lines(mask: np.ndarray) -> list[tuple[int, int]]:
    """Vertical extent of each line of text, top to bottom."""
    height, width = mask.shape
    rows = mask.sum(axis=1)
    bands = _runs(rows >= max(3, 0.008 * width))
    merged: list[list[int]] = []
    for y0, y1 in bands:                                   # a hairline gap inside a line is not a line break
        if merged and y0 - merged[-1][1] <= 3:
            merged[-1][1] = y1
        else:
            merged.append([y0, y1])
    tall = [(y0, y1) for y0, y1 in merged if y1 - y0 >= 10]
    if not tall:
        return []
    tallest = max(y1 - y0 for y0, y1 in tall)
    return [(y0, y1) for y0, y1 in tall if y1 - y0 >= 0.55 * tallest]  # drops furigana printed above the line


def _frame_columns(mask: np.ndarray, y0: int, y1: int) -> np.ndarray:
    """Columns that belong to the box's frame, not to the text of the line in rows y0..y1.

    Text stops at the top and bottom of its line; a frame edge carries on above and below it.
    """
    reach = max(6, (y1 - y0) // 2)
    above, below = mask[max(0, y0 - reach):y0], mask[y1:y1 + reach]
    sides = [part.mean(axis=0) > 0.4 for part in (above, below) if part.shape[0] >= 3]
    if not sides:
        return np.zeros(mask.shape[1], dtype=bool)
    frame = np.logical_and.reduce(sides)
    for shift in (1, 2):                                   # rounded corners thin the frame's outer edge
        frame = frame | np.roll(frame, shift) | np.roll(frame, -shift)
    return frame


def _cut_points(cols: np.ndarray, x0: int, x1: int, h: int) -> list[int]:
    """Where to cut a long line into rows: in a gap between characters, near each even division."""
    pieces = math.ceil((x1 - x0) / h / ROW_CHARS)
    gaps = [(a + b) // 2 + x0 for a, b in _runs(cols[x0:x1] == 0)]
    cuts = []
    for i in range(1, pieces):
        ideal = x0 + i * (x1 - x0) // pieces
        near = [g for g in gaps if abs(g - ideal) <= 0.7 * h]
        if near:
            cuts.append(min(near, key=lambda g: abs(g - ideal)))
        else:                                              # no clean gap (outlined or touching glyphs): thinnest column
            lo, hi = max(x0, ideal - h // 2), min(x1, ideal + h // 2)
            cuts.append(lo + int(np.argmin(cols[lo:hi])))
    return cuts


def prepare(image: Image.Image) -> Image.Image:
    """Return the text of `image` trimmed and re-wrapped; the image itself if no text lines are found."""
    rgb = np.asarray(image.convert("RGB"))
    mask = _text_mask(np.asarray(image.convert("L")))
    if mask is None:
        return image
    mask = mask.copy()
    height, width = mask.shape
    mask[:, mask.mean(axis=0) > 0.9] = False               # the box's own border is not text
    mask[mask.mean(axis=1) > 0.9, :] = False

    boxes = []
    for y0, y1 in _lines(mask):
        cols = mask[y0:y1].sum(axis=0)
        cols[_frame_columns(mask, y0, y1)] = 0
        ink = np.flatnonzero(cols)
        if ink.size == 0:
            continue
        x0, x1, h = int(ink[0]), int(ink[-1]) + 1, y1 - y0
        edges = [x0, x1] if (x1 - x0) / h <= MAX_CHARS else [x0, *_cut_points(cols, x0, x1, h), x1]
        for a, b in zip(edges, edges[1:]):
            boxes.append((a, max(0, y0 - 2), b, min(height, y1 + 2)))
    if not boxes:
        return image

    # Rows are cut exactly at the gaps (a sliver of the neighbouring character makes the model repeat
    # it) and laid out with plain background around them.
    margin = max(6, (boxes[0][3] - boxes[0][1]) // 4)
    background = tuple(int(v) for v in np.median(rgb[~mask][::7], axis=0)) if (~mask).any() else (0, 0, 0)
    size = (max(b[2] - b[0] for b in boxes) + 2 * margin, sum(b[3] - b[1] + margin for b in boxes) + margin)
    canvas = Image.new("RGB", size, background)
    y = margin
    for box in boxes:
        canvas.paste(image.crop(box), (margin, y))
        y += box[3] - box[1] + margin
    return canvas
