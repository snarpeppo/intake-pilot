"""Page layout and rendering: PDF text layer (reportlab) and PNG (Pillow).

Both renderers consume the same placed-cell layout, so the text layer, the
scan image and the noisy variant show the same content at the same positions.
The font is Bitstream Vera Sans bundled with reportlab (same file on every
platform), and PDF output uses ``invariant=1`` for byte-stable generation.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Sequence

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont

PAGE_W_PX = 1654
PAGE_H_PX = 2339
PAGE_W_PT = 595.2756
PAGE_H_PT = 841.8898

LEFT_PX = 120
TOP_PX = 150

# style -> (font weight, pixel size at 200 dpi)
STYLES: dict[str, tuple[str, int]] = {
    "title": ("bold", 44),
    "h1": ("bold", 32),
    "bold": ("bold", 26),
    "body": ("regular", 26),
    "small": ("regular", 21),
}

# Fixed noisy-tier parameters (recorded in data/manifest.json).
NOISY_ANGLE_RANGE_DEG = (1.0, 3.0)
NOISY_AMP = 16
NOISY_CONTRAST = 0.62
NOISY_BLUR = 0.6
NOISY_FILL = 252


def _fonts_dir() -> Path:
    import reportlab

    return Path(reportlab.__file__).resolve().parent / "fonts"


@lru_cache(maxsize=None)
def _font_file(weight: str) -> Path:
    return _fonts_dir() / ("VeraBd.ttf" if weight == "bold" else "Vera.ttf")


@lru_cache(maxsize=None)
def _pil_font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(_font_file(weight)), size)


@dataclass(frozen=True)
class Cell:
    text: str
    x: int
    style: str = "body"
    field: str | None = None


@dataclass(frozen=True)
class Line:
    cells: tuple[Cell, ...]
    gap_before: int = 0


def line(
    text: str,
    x: int = LEFT_PX,
    style: str = "body",
    field: str | None = None,
    gap: int = 0,
) -> Line:
    """Convenience constructor for a single-cell line."""
    return Line((Cell(text, x, style, field),), gap_before=gap)


@dataclass(frozen=True)
class PlacedCell:
    text: str
    x: int
    baseline: int
    style: str
    masked: bool
    mask_width: int


PlacedLine = list[PlacedCell]


def place_lines(lines: Sequence[Line], masked_fields: frozenset[str] = frozenset()) -> list[PlacedLine]:
    """Assign baselines top-down; cells tagged with a masked field become masks."""
    placed: list[PlacedLine] = []
    cursor = TOP_PX
    for current in lines:
        cursor += current.gap_before
        max_size = max(STYLES[c.style][1] for c in current.cells)
        baseline = cursor + max_size
        row: list[PlacedCell] = []
        for cell in current.cells:
            weight, size = STYLES[cell.style]
            font = _pil_font(weight, size)
            masked = cell.field is not None and cell.field in masked_fields
            width = int(font.getlength(cell.text)) + 16 if masked else 0
            row.append(PlacedCell(cell.text, cell.x, baseline, cell.style, masked, width))
        placed.append(row)
        cursor = baseline + int(round(max_size * 0.58))
    return placed


def reference_text(placed: Sequence[PlacedLine]) -> str:
    """Canonical visible text in reading order (masked values omitted)."""
    out: list[str] = []
    for row in placed:
        parts = [cell.text for cell in row if not cell.masked and cell.text]
        if parts:
            out.append(" ".join(parts))
    return "\n".join(out)


# -- PDF (text layer) -------------------------------------------------------

_PDF_FONTS = {"regular": "IntakeSans", "bold": "IntakeSans-Bold"}


def _register_pdf_fonts() -> None:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    registered = set(pdfmetrics.getRegisteredFontNames())
    for weight, name in _PDF_FONTS.items():
        if name not in registered:
            pdfmetrics.registerFont(TTFont(name, str(_font_file(weight))))


def render_pdf(placed: Sequence[PlacedLine], path: Path) -> None:
    from reportlab.pdfgen import canvas

    _register_pdf_fonts()
    canvas_obj = canvas.Canvas(str(path), pagesize=(PAGE_W_PT, PAGE_H_PT), invariant=1)
    canvas_obj.setTitle("")
    canvas_obj.setAuthor("")
    canvas_obj.setSubject("")
    canvas_obj.setKeywords("")
    canvas_obj.setCreator("")
    canvas_obj.setProducer("")
    sx = PAGE_W_PT / PAGE_W_PX
    sy = PAGE_H_PT / PAGE_H_PX
    for row in placed:
        for cell in row:
            weight, size_px = STYLES[cell.style]
            size_pt = size_px * sy
            x_pt = cell.x * sx
            y_pt = PAGE_H_PT - cell.baseline * sy
            if cell.masked:
                canvas_obj.setFillColorRGB(0.08, 0.08, 0.08)
                canvas_obj.rect(
                    x_pt,
                    y_pt - 0.16 * size_pt,
                    cell.mask_width * sx,
                    0.95 * size_pt,
                    stroke=0,
                    fill=1,
                )
            else:
                canvas_obj.setFillColorRGB(0, 0, 0)
                canvas_obj.setFont(_PDF_FONTS[weight], round(size_pt, 2))
                canvas_obj.drawString(x_pt, y_pt, cell.text)
    canvas_obj.showPage()
    canvas_obj.save()


# -- PNG (scan / noisy) -----------------------------------------------------


def _draw_image(placed: Sequence[PlacedLine]) -> Image.Image:
    img = Image.new("L", (PAGE_W_PX, PAGE_H_PX), 255)
    draw = ImageDraw.Draw(img)
    for row in placed:
        for cell in row:
            weight, size_px = STYLES[cell.style]
            font = _pil_font(weight, size_px)
            if cell.masked:
                y0 = cell.baseline - int(size_px * 0.78)
                y1 = cell.baseline + int(size_px * 0.16)
                draw.rectangle((cell.x, y0, cell.x + cell.mask_width, y1), fill=25)
            else:
                draw.text((cell.x, cell.baseline), cell.text, font=font, fill=0, anchor="ls")
    return img


def noisy_transform(
    img: Image.Image,
    *,
    angle: float,
    seed: int,
    noise_amp: int = NOISY_AMP,
    contrast: float = NOISY_CONTRAST,
    blur: float = NOISY_BLUR,
    fill: int = NOISY_FILL,
) -> Image.Image:
    """Deterministic degradation: rotation, blur, contrast, additive noise."""
    out = img.rotate(angle, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=fill)
    if blur > 0:
        out = out.filter(ImageFilter.GaussianBlur(blur))
    if contrast != 1.0:
        out = ImageEnhance.Contrast(out).enhance(contrast)
    if noise_amp > 0:
        rng = random.Random(seed)
        span = 2 * noise_amp + 1
        table = bytes(
            min(255, max(0, 128 - noise_amp + (b * span) // 256)) for b in range(256)
        )
        raw = rng.randbytes(PAGE_W_PX * PAGE_H_PX).translate(table)
        noise = Image.frombytes("L", (PAGE_W_PX, PAGE_H_PX), raw)
        out = ImageChops.add(out, noise, scale=1.0, offset=-128)
    return out


def render_png(
    placed: Sequence[PlacedLine],
    path: Path,
    *,
    noisy: bool,
    angle: float = 0.0,
    seed: int = 0,
) -> None:
    img = _draw_image(placed)
    if noisy:
        img = noisy_transform(img, angle=angle, seed=seed)
    img.save(path, format="PNG")
