"""Pages of an exam PDF on this machine: drawn as pictures, and the pictures
of its questions cut out and checked. Nothing is uploaded here.

Pages are drawn by pdfium, the library the server uses, at the scale and with
the margin the server cuts at. One thing is done better here: a box drawn a
little off is moved to the nearest empty line instead of cutting a frame.
Runs with the Python of `topik setup`.
"""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

import numpy as np
import pypdfium2
from PIL import Image

from pack import PackError

CROP_SCALE = 4  # 1 is 72 dpi
VIEW_SCALE = 2  # for reading a page
TEXT_SCALE = 3  # for reading a page by machine, 216 dpi
MARGIN = 8  # pixels kept around a box
MIN_SIDE = 40
# Ink is this much darker than the paper of the page: a grey scan has grey
# paper, and its noise is not ink.
INK = 60
BLANK_SHARE = 0.001  # less ink than this is an empty picture
EDGE_PIXELS = 3  # ink on the outermost line of a picture: something was cut
GROW = 40  # how far a side may move out to an empty line, 0.14 inch


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def page_count(pdf: Path) -> int:
    with pypdfium2.PdfDocument(pdf) as document:
        return len(document)


def render_page(pdf: Path, page: int, scale: float) -> Image.Image:
    """Page `page` (from 1) in colour."""
    with pypdfium2.PdfDocument(pdf) as document:
        if not 1 <= page <= len(document):
            raise PackError(f"{pdf.name} has {len(document)} pages, no page {page}")
        return document[page - 1].render(scale=scale).to_pil().convert("RGB")


def rectangle(size: tuple[int, int], box: list[int], margin: int) -> list[int]:
    """[left, top, right, bottom] in pixels of a box [y0, x0, y1, x1] on the
    page's 0-1000 scale."""
    y0, x0, y1, x1 = box
    if not (0 <= y0 < y1 <= 1000 and 0 <= x0 < x1 <= 1000):
        raise PackError(f"box {box} is not [y0, x0, y1, x1] within 0-1000")
    w, h = size
    return [max(0, x0 * w // 1000 - margin), max(0, y0 * h // 1000 - margin),
            min(w, x1 * w // 1000 + margin), min(h, y1 * h // 1000 + margin)]


def pages_tiff(pdf: Path, numbers: list[int]) -> bytes:
    """Pages as the server's text check takes them: grey, all in one TIFF."""
    first, *others = (render_page(pdf, n, TEXT_SCALE).convert("L") for n in numbers)
    data = io.BytesIO()
    first.save(data, "TIFF", save_all=True, append_images=others, compression="tiff_deflate")
    return data.getvalue()


def crop(image: Image.Image, box: list[int], margin: int = MARGIN) -> Image.Image:
    return image.crop(rectangle(image.size, box, margin))


def paper(image: Image.Image) -> float:
    """How light the paper of a page is (0-255)."""
    return float(np.median(np.asarray(image.convert("L"))))


def inked(image: Image.Image, paper_level: float) -> np.ndarray:
    return np.asarray(image.convert("L")).astype(np.int16) < paper_level - INK


def settle(ink: np.ndarray, rect: list[int]) -> list[int]:
    """The rectangle with every side that crosses ink moved to an empty line:
    in, when that is still in the margin (a neighbour reached into it), else
    out by at most GROW. A side with neither stays."""
    rect = list(rect)
    limits = (0, 0, ink.shape[1], ink.shape[0])

    def empty(side: int, at: int) -> bool:
        left, top, right, bottom = rect
        # The outermost line of pixels inside the side.
        line = at if side < 2 else at - 1
        pixels = ink[top:bottom, line] if side % 2 == 0 else ink[line, left:right]
        return pixels.sum() < EDGE_PIXELS

    for _ in range(2):  # moving one side out lengthens the others
        for side in range(4):
            outward = -1 if side < 2 else 1
            here = rect[side]
            if here == limits[side] or empty(side, here):
                continue
            steps = [-k for k in range(1, MARGIN + 1)] + list(range(1, GROW + 1))
            for step in steps:
                at = here + outward * step
                if at * outward <= limits[side] * outward and empty(side, at):
                    rect[side] = at
                    break
    return rect


def problems(ink: np.ndarray) -> list[str]:
    """What looks wrong with a cut picture: too_small, blank, ink_at_edge."""
    if min(ink.shape) < MIN_SIDE:
        return ["too_small"]
    if ink.mean() < BLANK_SHARE:
        return ["blank"]
    edges = (ink[0], ink[-1], ink[:, 0], ink[:, -1])
    return ["ink_at_edge"] if any(e.sum() >= EDGE_PIXELS for e in edges) else []


def join_parts(boxes: list[dict]) -> list[dict]:
    """The boxes of one material on one page as one box around them all: the
    server takes one picture per target, and joined them the same way."""
    joined: list[dict] = []
    for box in boxes:
        same = next((b for b in joined if box["target"]["what"] == "material"
                     and b["target"] == box["target"] and b["page"] == box["page"]), None)
        if not same:
            joined.append(dict(box))
            continue
        a, b = same["box_2d"], box["box_2d"]
        same["box_2d"] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
    return joined


def cut_boxes(boxes: list[dict], pdf: Path, out: Path) -> list[dict]:
    """Every box cut into a PNG of `out`, named by its content. Each cut is
    the box with `file` (its name), `sha256`, `size` and `problems`."""
    out.mkdir(parents=True, exist_ok=True)
    cuts = []
    page = image = None
    for box in sorted(join_parts(boxes), key=lambda b: b["page"]):
        if box["page"] != page:
            page, image = box["page"], render_page(pdf, box["page"], CROP_SCALE)
            ink = inked(image, paper(image))
        left, top, right, bottom = settle(ink, rectangle(image.size, box["box_2d"], MARGIN))
        picture = image.crop((left, top, right, bottom))
        draft = out / ".cut.png"
        picture.save(draft)
        digest = sha256(draft)
        target = out / f"{digest[:16]}.png"
        draft.replace(target)
        cuts.append({**box, "file": target.name, "sha256": digest, "size": list(picture.size),
                     "problems": problems(ink[top:bottom, left:right])})
    return cuts


def widen(box: list[int], by: int) -> list[int]:
    """The box with `by` (of 1000) more on each side."""
    return [max(0, box[0] - by), max(0, box[1] - by), min(1000, box[2] + by), min(1000, box[3] + by)]
