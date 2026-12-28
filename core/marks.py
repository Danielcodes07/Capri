"""Candidate clickable regions and the numbered overlay.

Geometry only: OpenCV finds rectangles with a visible outline. Nothing here
reads text or knows what an element says; that is VisionPsy2's job.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

MIN_W, MIN_H = 28, 20
MAX_H_FRACTION = 0.20
MAX_W_FRACTION = 0.60
MIN_OUTLINE_COVERAGE = 0.80
MAX_PADDING_DENSITY = 0.12
CORNER_SKIP = 6
PADDING_INSET = 5
DEDUPE_IOU = 0.55
MAX_MARKS = 60
LABEL_FONT_PX = 18
BOX_COLOR = (230, 20, 120)
LABEL_TEXT = (255, 255, 255)


@dataclass(frozen=True)
class Box:
    x: int
    y: int
    w: int
    h: int

    @property
    def center(self) -> tuple[int, int]:
        return self.x + self.w // 2, self.y + self.h // 2

    @property
    def area(self) -> int:
        return self.w * self.h

    def iou(self, other: "Box") -> float:
        ix = max(0, min(self.x + self.w, other.x + other.w) - max(self.x, other.x))
        iy = max(0, min(self.y + self.h, other.y + other.h) - max(self.y, other.y))
        inter = ix * iy
        union = self.area + other.area - inter
        return inter / union if union else 0.0

    def contains(self, other: "Box") -> bool:
        return (
            self.x <= other.x and self.y <= other.y
            and self.x + self.w >= other.x + other.w and self.y + self.h >= other.y + other.h
        )

    def expanded(self, pad: int, limit_w: int, limit_h: int) -> "Box":
        x0, y0 = max(0, self.x - pad), max(0, self.y - pad)
        x1, y1 = min(limit_w, self.x + self.w + pad), min(limit_h, self.y + self.h + pad)
        return Box(x0, y0, x1 - x0, y1 - y0)

    def as_tuple(self) -> tuple[int, int, int, int]:
        return self.x, self.y, self.w, self.h


@dataclass(frozen=True)
class Mark:
    id: int
    box: Box


def _outline_coverage(edges: np.ndarray, box: Box) -> float:
    """Weakest side's share of pixels lying on an edge line (1.0 = closed outline)."""
    band = 2
    x0, y0, x1, y1 = box.x, box.y, box.x + box.w - 1, box.y + box.h - 1
    region = edges[max(0, y0 - band): y1 + band + 1, max(0, x0 - band): x1 + band + 1] > 0
    if region.size == 0:
        return 0.0
    corner = CORNER_SKIP
    top = region[: band * 2 + 1, corner:-corner or None].any(axis=0)
    bottom = region[-(band * 2 + 1):, corner:-corner or None].any(axis=0)
    left = region[corner:-corner or None, : band * 2 + 1].any(axis=1)
    right = region[corner:-corner or None, -(band * 2 + 1):].any(axis=1)
    sides = [side.mean() if side.size else 0.0 for side in (top, bottom, left, right)]
    return float(min(sides))


def _inner_padding_density(edges: np.ndarray, box: Box) -> float:
    """Share of edge pixels on a thin ring just inside the outline; padding keeps it low."""
    inset = PADDING_INSET
    if box.w <= inset * 2 + 4 or box.h <= inset * 2 + 4:
        return 1.0
    x0, y0, x1, y1 = box.x + inset, box.y + inset, box.x + box.w - inset, box.y + box.h - inset
    ring = np.concatenate([
        edges[y0, x0:x1], edges[y1 - 1, x0:x1], edges[y0:y1, x0], edges[y0:y1, x1 - 1],
    ])
    return float((ring > 0).mean())


def propose_boxes(image: Image.Image) -> list[Box]:
    gray = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2GRAY)
    height, width = gray.shape
    edges = cv2.Canny(gray, 40, 120)
    closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(closed, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    candidates: list[Box] = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if w < MIN_W or h < MIN_H or h > height * MAX_H_FRACTION or w > width * MAX_W_FRACTION:
            continue
        if w / h > 25 or h / w > 4:
            continue
        box = Box(x, y, w, h)
        if _outline_coverage(edges, box) < MIN_OUTLINE_COVERAGE:
            continue
        if _inner_padding_density(edges, box) > MAX_PADDING_DENSITY:
            continue
        candidates.append(box)
    return _dedupe(candidates)


def _dedupe(boxes: Sequence[Box]) -> list[Box]:
    kept: list[Box] = []
    for box in sorted(boxes, key=lambda b: b.area, reverse=True):
        if any(box.iou(other) > DEDUPE_IOU for other in kept):
            continue
        kept.append(box)
    kept = [b for b in kept if not any(o is not b and b.contains(o) and _nests_many(b, kept) for o in kept)]
    kept.sort(key=lambda b: (b.y // 12, b.x))
    return kept[:MAX_MARKS]


def _nests_many(outer: Box, boxes: Sequence[Box]) -> bool:
    return sum(1 for b in boxes if b is not outer and outer.contains(b)) >= 2


def number_boxes(boxes: Sequence[Box]) -> list[Mark]:
    return [Mark(id=index + 1, box=box) for index, box in enumerate(boxes)]


def _font(size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _overlaps(rect: tuple[int, int, int, int], taken: Sequence[tuple[int, int, int, int]]) -> bool:
    x0, y0, x1, y1 = rect
    return any(not (x1 <= a0 or x0 >= a1 or y1 <= b0 or y0 >= b1) for a0, b0, a1, b1 in taken)


def draw_marks(image: Image.Image, marks: Sequence[Mark]) -> Image.Image:
    canvas = image.convert("RGB").copy()
    draw = ImageDraw.Draw(canvas)
    font = _font(LABEL_FONT_PX)
    taken: list[tuple[int, int, int, int]] = []
    for mark in marks:
        b = mark.box
        draw.rectangle([b.x - 1, b.y - 1, b.x + b.w, b.y + b.h], outline=BOX_COLOR, width=2)
    for mark in marks:
        b = mark.box
        text = str(mark.id)
        tw, th = draw.textbbox((0, 0), text, font=font)[2:]
        tw, th = tw + 8, th + 6
        options = [
            (b.x, b.y - th - 1),
            (b.x + b.w - tw, b.y - th - 1),
            (b.x, b.y + b.h + 1),
            (b.x - tw - 2, b.y + (b.h - th) // 2),
        ]
        chosen = None
        for ox, oy in options:
            rect = (ox, oy, ox + tw, oy + th)
            if ox < 0 or oy < 0 or ox + tw > canvas.width or oy + th > canvas.height:
                continue
            if not _overlaps(rect, taken):
                chosen = rect
                break
        if chosen is None:
            ox, oy = max(0, b.x), max(0, b.y)
            chosen = (ox, oy, ox + tw, oy + th)
        taken.append(chosen)
        draw.rectangle(chosen, fill=BOX_COLOR)
        draw.text((chosen[0] + 4, chosen[1] + 2), text, fill=LABEL_TEXT, font=font)
    return canvas


ITEM_MIN_SIDE = 16
ITEM_MAX_FRACTION = 0.45
ITEM_JOIN_KERNEL = (9, 13)  # (width, height): joins letters into words, and an icon with the label under it
MAX_ITEMS_PER_TILE = 25


def propose_items(image: Image.Image, region: Box) -> list[Box]:
    """Borderless items inside `region` (icons with labels), as boxes in full-image coordinates."""
    piece = np.asarray(image.convert("RGB").crop((region.x, region.y, region.x + region.w, region.y + region.h)))
    gray = cv2.cvtColor(piece, cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(gray, 50, 150)
    joined = cv2.dilate(edges, cv2.getStructuringElement(cv2.MORPH_RECT, ITEM_JOIN_KERNEL))
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(joined, connectivity=8)
    found: list[Box] = []
    for index in range(1, count):
        x, y, w, h, _area = stats[index]
        if w < ITEM_MIN_SIDE or h < ITEM_MIN_SIDE:
            continue
        if w > region.w * ITEM_MAX_FRACTION or h > region.h * ITEM_MAX_FRACTION:
            continue
        found.append(Box(int(x) + region.x, int(y) + region.y, int(w), int(h)))
    found.sort(key=lambda b: b.area, reverse=True)
    return found[:MAX_ITEMS_PER_TILE]


def merge_items(boxes: Sequence[Box]) -> list[Box]:
    """Drop near-duplicates from overlapping tiles, then sort in reading order."""
    kept: list[Box] = []
    for box in sorted(boxes, key=lambda b: b.area, reverse=True):
        if any(box.iou(other) > DEDUPE_IOU or other.contains(box) for other in kept):
            continue
        kept.append(box)
    kept.sort(key=lambda b: (b.y // 12, b.x))
    return kept[:MAX_MARKS]


def tiles(width: int, height: int, grid: int = 3, overlap: float = 0.15) -> list[Box]:
    step_w, step_h = width / grid, height / grid
    pad_w, pad_h = int(step_w * overlap), int(step_h * overlap)
    result = []
    for row in range(grid):
        for col in range(grid):
            x0 = max(0, int(col * step_w) - pad_w)
            y0 = max(0, int(row * step_h) - pad_h)
            x1 = min(width, int((col + 1) * step_w) + pad_w)
            y1 = min(height, int((row + 1) * step_h) + pad_h)
            result.append(Box(x0, y0, x1 - x0, y1 - y0))
    return result


def crop(image: Image.Image, box: Box, pad: int = 0, zoom_to: int | None = None) -> Image.Image:
    region = box.expanded(pad, image.width, image.height)
    piece = image.crop((region.x, region.y, region.x + region.w, region.y + region.h))
    if zoom_to and max(piece.size) < zoom_to:
        factor = zoom_to / max(piece.size)
        piece = piece.resize((round(piece.width * factor), round(piece.height * factor)), Image.LANCZOS)
    return piece


SHEET_COLUMNS = 3
SHEET_CELL = (220, 96)     # (width, height) of one cell, number band included
SHEET_BAND = 24            # number band above each crop
SHEET_GAP = 6


def contact_sheet(pieces: Sequence[Image.Image], first_number: int = 1) -> Image.Image:
    """Crops in a numbered grid (white cells, number band above each), for asking about many elements at once."""
    cell_w, cell_h = SHEET_CELL
    rows = (len(pieces) + SHEET_COLUMNS - 1) // SHEET_COLUMNS
    cols = min(SHEET_COLUMNS, len(pieces))
    sheet = Image.new("RGB", (cols * (cell_w + SHEET_GAP) + SHEET_GAP, rows * (cell_h + SHEET_GAP) + SHEET_GAP),
                      (40, 40, 40))
    draw = ImageDraw.Draw(sheet)
    font = _font(LABEL_FONT_PX)
    for index, piece in enumerate(pieces):
        x0 = SHEET_GAP + (index % SHEET_COLUMNS) * (cell_w + SHEET_GAP)
        y0 = SHEET_GAP + (index // SHEET_COLUMNS) * (cell_h + SHEET_GAP)
        draw.rectangle((x0, y0, x0 + cell_w - 1, y0 + cell_h - 1), fill=(255, 255, 255))
        draw.rectangle((x0, y0, x0 + cell_w - 1, y0 + SHEET_BAND - 1), fill=BOX_COLOR)
        draw.text((x0 + 6, y0 + 2), str(first_number + index), fill=LABEL_TEXT, font=font)
        room_w, room_h = cell_w - 8, cell_h - SHEET_BAND - 6
        scale = min(room_w / piece.width, room_h / piece.height)
        fitted = piece.resize((max(1, round(piece.width * scale)), max(1, round(piece.height * scale))), Image.LANCZOS)
        sheet.paste(fitted, (x0 + (cell_w - fitted.width) // 2, y0 + SHEET_BAND + 3 + (room_h - fitted.height) // 2))
    return sheet


def row_strip(image: Image.Image, box: Box, pad_y: int = 10) -> Box:
    y0 = max(0, box.y - pad_y)
    y1 = min(image.height, box.y + box.h + pad_y)
    return Box(0, y0, image.width, y1 - y0)
