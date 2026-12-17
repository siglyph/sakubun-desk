"""Reshape a captured text box into something the OCR model reads well.

manga-ocr squeezes whatever it is given into a small square. A manga speech bubble survives
that; a game's dialogue box (one or two very wide lines in a lot of empty space) does not: the
characters end up a few pixels wide and the model invents text. So before reading, this finds
the lines of text, trims the empty space around them and re-wraps long lines into short rows
stacked on top of each other, cutting between characters.

Text is told apart from the picture behind it by contrast: game text is near-white with a dark
outline or shadow, or sits on a dark box (or is dark on a light box). Pixels on such a sharp
light/dark edge mark the text; coloured artwork, even bright artwork, mostly has no such edges.
"""
from __future__ import annotations

import math

import numpy as np
from PIL import Image

MAX_CHARS = 12      # a line up to about this many characters wide is read as it is
ROW_CHARS = 9       # longer lines are cut into rows of about this many


def _grow(mask: np.ndarray, r: int) -> np.ndarray:
    """Every pixel within r pixels of a True pixel (a square neighbourhood), without wrapping at the edges."""
    h, w = mask.shape
    padded = np.pad(mask, r)
    out = np.zeros_like(mask)
    for dy in range(2 * r + 1):
        for dx in range(2 * r + 1):
            out |= padded[dy:dy + h, dx:dx + w]
    return out


def _edge_masks(rgb: np.ndarray) -> list[np.ndarray]:
    """Text found by contrast, ignoring coloured artwork: near-white pixels touching near-black ones
    (light text with an outline or on a dark box), then near-black pixels touching near-white ones
    (dark text on a light box)."""
    lo, hi = rgb.min(axis=2), rgb.max(axis=2)
    white, dark = lo > 185, hi < 80                        # pink or pale blue is not white: one channel stays low
    r = max(2, min(rgb.shape[0], rgb.shape[1]) // 150)
    masks = [white & _grow(dark, r), dark & _grow(white, r)]
    return [m for m in masks if m.mean() >= 0.002]


def _text_mask(gray: np.ndarray) -> np.ndarray | None:
    """Fallback for low-contrast text: near-white on something darker, or near-black on something lighter."""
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


def _main_span(cols: np.ndarray, h: int) -> tuple[int, int] | None:
    """Where along a line its characters are: the biggest group of ink, ignoring thin slivers at the ends
    (the edge of the box, a stray line of the picture) and anything far from the rest."""
    pieces = []
    for a, b in _runs(cols > 0):
        if pieces and a - pieces[-1][1] <= 0.25 * h:
            pieces[-1][1] = b
        else:
            pieces.append([a, b])
    while pieces and pieces[0][1] - pieces[0][0] < 0.2 * h:
        pieces.pop(0)
    while pieces and pieces[-1][1] - pieces[-1][0] < 0.2 * h:
        pieces.pop()
    if not pieces:
        return None
    clusters = [list(pieces[0])]
    for a, b in pieces[1:]:
        if a - clusters[-1][1] <= 2.5 * h:
            clusters[-1][1] = b
        else:
            clusters.append([a, b])
    a, b = max(clusters, key=lambda c: int(cols[c[0]:c[1]].sum()))
    return a, b


def _text_like(band: np.ndarray) -> bool:
    """Whether a horizontal strip of the mask looks like a line of characters rather than artwork.

    Characters fill a modest share of their strip and come in several separate pieces along it;
    a lit window or a patch of hair fills most of its area, a stray line of art barely any.
    """
    found = _main_span(band.sum(axis=0), band.shape[0])
    if not found:
        return False
    span = band[:, found[0]:found[1]]
    density = span.mean()
    pieces = len(_runs(span.any(axis=0)))
    return 0.06 <= density <= 0.6 and (pieces >= 2 or span.shape[1] <= 2.5 * band.shape[0])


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
    tall = [(y0, y1) for y0, y1 in merged
            if y1 - y0 >= 8 and y1 - y0 <= 0.6 * height and _text_like(mask[y0:y1])]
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
            cuts.append(lo + int(np.argmin(cols[lo:hi])) if hi > lo else ideal)
    return cuts


def _without_frame(mask: np.ndarray) -> np.ndarray:
    """The mask minus the box's own border: rows or columns that are marked almost end to end."""
    mask = mask.copy()
    mask[:, mask.mean(axis=0) > 0.9] = False
    mask[mask.mean(axis=1) > 0.9, :] = False
    return mask


def _row_boxes(image: Image.Image) -> tuple[list[tuple[int, int, int, int]], tuple[int, int, int]] | None:
    """The rows of text in `image` (left, top, right, bottom), in reading order, and the colour behind them."""
    rgb = np.asarray(image.convert("RGB"))
    lo, hi = rgb.min(axis=2), rgb.max(axis=2)
    mask = None
    for candidate in (*_edge_masks(rgb.astype(np.int16)), _text_mask(np.asarray(image.convert("L")))):
        if candidate is not None:
            candidate = _without_frame(candidate)
            if _lines(candidate):
                mask = candidate
                break
    if mask is None:
        return None
    height, width = mask.shape

    boxes = []
    for y0, y1 in _lines(mask):
        cols = mask[y0:y1].sum(axis=0)
        frame = _frame_columns(mask, y0, y1)
        cols[frame] = 0
        ink = np.flatnonzero(cols)
        if ink.size == 0:
            continue
        found = _main_span(cols, y1 - y0)
        if not found:
            continue
        x0, x1 = found
        # The edges found the line; its exact extent comes from the letters' own fill (light letters on a
        # dark ground, or dark on light). That keeps the crop as tight as the letters, and cuts between
        # characters land in real gaps: outlines of neighbouring characters touch, the fills don't.
        reach = max(2, (y1 - y0) // 10)
        ya, yb = max(0, y0 - reach), min(height, y1 + reach)
        white, dark = lo[ya:yb, x0:x1] > 185, hi[ya:yb, x0:x1] < 80
        fill = white if dark.sum() >= white.sum() else dark
        filled_rows = np.flatnonzero(fill.sum(axis=1) >= max(2, 0.004 * (x1 - x0)))
        if filled_rows.size and filled_rows[-1] + 1 - filled_rows[0] >= 0.6 * (y1 - y0):
            y0, y1 = ya + int(filled_rows[0]), ya + int(filled_rows[-1]) + 1
        h = y1 - y0
        glyphs = np.zeros(width, dtype=np.int64)
        glyphs[x0:x1] = fill[y0 - ya:y1 - ya].sum(axis=0)
        glyphs[frame] = 0
        edges = [x0, x1] if (x1 - x0) / h <= MAX_CHARS else [x0, *_cut_points(glyphs, x0, x1, h), x1]
        for a, b in zip(edges, edges[1:]):
            boxes.append((a, max(0, y0 - 2), b, min(height, y1 + 2)))
    if not boxes:
        return None
    kept = np.concatenate([rgb[y0:y1, x0:x1].reshape(-1, 3) for x0, y0, x1, y1 in boxes]).astype(np.int16)
    k_lo, k_hi = kept.min(axis=1), kept.max(axis=1)
    light_text = (k_hi < 80).sum() >= (k_lo > 185).sum()
    behind = kept[k_hi < 80] if light_text else kept[k_lo > 185]
    background = tuple(int(v) for v in np.median(behind if len(behind) else kept, axis=0))
    return boxes, background


def prepare(image: Image.Image) -> Image.Image:
    """Return the text of `image` trimmed and re-wrapped into one picture; the image itself if no text lines are found."""
    found = _row_boxes(image)
    if not found:
        return image
    boxes, background = found
    # Rows are cut exactly at the gaps (a sliver of the neighbouring character makes the model repeat
    # it) and laid out with plain background around them. The model reads several stacked rows better
    # than one short row at a time: on its own a short piece makes it invent text.
    margin = max(6, (boxes[0][3] - boxes[0][1]) // 4)
    size = (max(b[2] - b[0] for b in boxes) + 2 * margin, sum(b[3] - b[1] + margin for b in boxes) + margin)
    canvas = Image.new("RGB", size, background)
    y = margin
    for box in boxes:
        canvas.paste(image.crop(box), (margin, y))
        y += box[3] - box[1] + margin
    return canvas
