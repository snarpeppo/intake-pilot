"""OCR engine: pypdf text layer for text PDFs, Tesseract ``deu+eng`` for PNGs.

Tesseract is used only locally and in CI, never in production. Scan/noisy
images are deskewed first (projection-profile skew estimate over ±3.5°);
the text tier uses the PDF text layer via pypdf. Results are cached per
document under ``data/ocr/<split>/<doc_id>.json`` (gitignored).
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path

OCR_LANG = "deu+eng"


def default_ocr_langs() -> str:
    """Tesseract language list: ``INTAKE_OCR_LANGS`` or the ``deu+eng`` default."""
    value = os.environ.get("INTAKE_OCR_LANGS", "").strip()
    return value or OCR_LANG
OCR_PSM = 4

# Bump when preprocessing changes so old cache entries are invalidated.
PREPROCESSING = "deskew-v1"
DESKEW_MAX_ANGLE_DEG = 3.5
DESKEW_STEP_DEG = 0.25
DESKEW_MIN_APPLY_DEG = 0.5

TESSERACT_HINT = (
    "tesseract binary not found; install Tesseract 5.x with deu+eng "
    "(macOS: brew install tesseract tesseract-lang; "
    "Debian/Ubuntu: apt-get install -y tesseract-ocr tesseract-ocr-deu tesseract-ocr-eng)"
)


@dataclass(frozen=True)
class OcrResult:
    text: str
    mean_conf: float | None
    engine: str
    version: str
    lang: str | None
    psm: int | None


def _pypdf_version() -> str:
    import pypdf

    return str(getattr(pypdf, "__version__", "unknown"))


def has_tesseract() -> bool:
    return shutil.which("tesseract") is not None


def _require_tesseract() -> None:
    if not has_tesseract():
        raise RuntimeError(TESSERACT_HINT)


def _tesseract_version() -> str:
    import pytesseract

    return str(pytesseract.get_tesseract_version())


def ocr_pdf_text(path: Path) -> OcrResult:
    """Extract the embedded text layer with pypdf (text tier)."""
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    pages = [page.extract_text() or "" for page in reader.pages]
    return OcrResult(
        text="\n".join(pages).strip("\n"),
        mean_conf=None,
        engine="pypdf",
        version=_pypdf_version(),
        lang=None,
        psm=None,
    )


def estimate_skew_deg(
    image: "object",
    *,
    max_angle: float = DESKEW_MAX_ANGLE_DEG,
    step: float = DESKEW_STEP_DEG,
) -> float:
    """Estimate the rotation (degrees) that makes text rows horizontal.

    Projection-profile search: the corrective angle maximizes the sum of
    squared dark-pixel counts per row on a downscaled binarized copy.
    Returns 0.0 for upright pages.
    """
    from PIL import Image

    if not isinstance(image, Image.Image):
        raise TypeError("image must be a PIL.Image.Image")
    small = image.convert("L").copy()
    small.thumbnail((600, 850), Image.Resampling.BILINEAR)
    width, height = small.size
    table = bytes(1 if value < 140 else 0 for value in range(256))
    steps = int(round(max_angle / step))
    best_angle, best_score = 0.0, -1
    for index in range(-steps, steps + 1):
        angle = index * step
        rotated = small.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=255)
        raw = rotated.point(table).tobytes()
        score = 0
        for y in range(height):
            row_sum = sum(raw[y * width : (y + 1) * width])
            score += row_sum * row_sum
        if score > best_score:
            best_angle, best_score = angle, score
    return best_angle


def deskew_image(image: "object") -> "object":
    """Rotate the page by the estimated skew; small angles (<0.5°) are left alone."""
    from PIL import Image

    if not isinstance(image, Image.Image):
        raise TypeError("image must be a PIL.Image.Image")
    angle = estimate_skew_deg(image)
    if abs(angle) < DESKEW_MIN_APPLY_DEG:
        return image
    return image.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=252)


def ocr_png_tesseract(path: Path, lang: str | None = None) -> OcrResult:
    """Deskew the page image, then run Tesseract (default ``deu+eng``) with ``--psm 4``."""
    _require_tesseract()
    import pytesseract
    from PIL import Image

    ocr_lang = lang or default_ocr_langs()
    with Image.open(path) as image:
        prepared = deskew_image(image.convert("L"))
        data = pytesseract.image_to_data(
            prepared,
            lang=ocr_lang,
            config=f"--psm {OCR_PSM}",
            output_type=pytesseract.Output.DICT,
        )

    lines: list[list[str]] = []
    confidences: list[float] = []
    last_key: tuple[int, int, int] | None = None
    for index, raw_word in enumerate(data["text"]):
        word = (raw_word or "").strip()
        try:
            conf = float(data["conf"][index])
        except (TypeError, ValueError):
            conf = -1.0
        if conf >= 0:
            confidences.append(conf)
        if not word:
            continue
        key = (int(data["block_num"][index]), int(data["par_num"][index]), int(data["line_num"][index]))
        if key != last_key:
            lines.append([])
            last_key = key
        lines[-1].append(word)
    text = "\n".join(" ".join(words) for words in lines)
    mean_conf = round(sum(confidences) / len(confidences), 2) if confidences else None
    return OcrResult(
        text=text,
        mean_conf=mean_conf,
        engine="tesseract",
        version=_tesseract_version(),
        lang=ocr_lang,
        psm=OCR_PSM,
    )


def ocr_document(path: Path, tier: str, lang: str | None = None) -> OcrResult:
    """Dispatch by tier: ``text`` → PDF text layer; ``scan``/``noisy`` → Tesseract."""
    if tier == "text":
        return ocr_pdf_text(path)
    if tier in ("scan", "noisy"):
        return ocr_png_tesseract(path, lang=lang)
    raise ValueError(f"unknown tier: {tier!r}")


def cache_file(cache_dir: Path, doc_id: str) -> Path:
    return cache_dir / f"{doc_id}.json"


def load_cached_ocr(
    cache_dir: Path, doc_id: str, sha256: str, expected_lang: str | None = None
) -> OcrResult | None:
    path = cache_file(cache_dir, doc_id)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if data.get("sha256") != sha256:
        return None
    if data.get("preprocessing") != PREPROCESSING:
        return None
    if data.get("engine") == "tesseract":
        if data.get("lang") != (expected_lang or default_ocr_langs()):
            return None
    return OcrResult(
        text=data.get("text", ""),
        mean_conf=data.get("mean_conf"),
        engine=data.get("engine", ""),
        version=data.get("version", ""),
        lang=data.get("lang"),
        psm=data.get("psm"),
    )


def ocr_cached(
    doc_id: str,
    path: Path,
    tier: str,
    sha256: str,
    cache_dir: Path,
    *,
    force: bool = False,
    lang: str | None = None,
) -> OcrResult:
    """Return cached OCR for this document sha, or run OCR and cache it."""
    if not force:
        cached = load_cached_ocr(cache_dir, doc_id, sha256, expected_lang=lang)
        if cached is not None:
            return cached
    result = ocr_document(path, tier, lang=lang)
    cache_dir.mkdir(parents=True, exist_ok=True)
    payload = {"doc_id": doc_id, "sha256": sha256, "preprocessing": PREPROCESSING, **asdict(result)}
    cache_file(cache_dir, doc_id).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return result


# -- CER --------------------------------------------------------------------


def normalize_for_cer(text: str) -> str:
    """CER normalization from the brief: casefold + collapse whitespace."""
    return " ".join(text.casefold().split())


def levenshtein(a: str, b: str) -> int:
    """Edit distance (insert/delete/substitute, unit cost)."""
    if a == b:
        return 0
    # Trim common prefix/suffix to keep the DP small for sparse OCR errors.
    start = 0
    limit = min(len(a), len(b))
    while start < limit and a[start] == b[start]:
        start += 1
    end_a, end_b = len(a), len(b)
    while end_a > start and end_b > start and a[end_a - 1] == b[end_b - 1]:
        end_a -= 1
        end_b -= 1
    a2 = a[start:end_a]
    b2 = b[start:end_b]
    if not a2:
        return len(b2)
    if not b2:
        return len(a2)
    if len(a2) < len(b2):
        a2, b2 = b2, a2
    previous = list(range(len(b2) + 1))
    for i, char_a in enumerate(a2, start=1):
        current = [i]
        for j, char_b in enumerate(b2, start=1):
            cost = 0 if char_a == char_b else 1
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost))
        previous = current
    return previous[-1]


def cer(reference: str, hypothesis: str) -> float:
    """Character error rate after normalization: distance / len(reference)."""
    ref = normalize_for_cer(reference)
    hyp = normalize_for_cer(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    return levenshtein(ref, hyp) / len(ref)
