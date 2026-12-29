"""OCR engine: pypdf text layer for text PDFs, Tesseract ``deu+eng`` for PNGs.

Tesseract is used only locally and in CI, never in production. Results are
cached per document under ``data/ocr/<split>/<doc_id>.json`` (gitignored).
"""

from __future__ import annotations

import json
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path

OCR_LANG = "deu+eng"
OCR_PSM = 4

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


def ocr_png_tesseract(path: Path) -> OcrResult:
    """Run Tesseract ``deu+eng`` with ``--psm 4`` on a page image."""
    _require_tesseract()
    import pytesseract
    from PIL import Image

    with Image.open(path) as image:
        data = pytesseract.image_to_data(
            image.convert("L"),
            lang=OCR_LANG,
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
        lang=OCR_LANG,
        psm=OCR_PSM,
    )


def ocr_document(path: Path, tier: str) -> OcrResult:
    """Dispatch by tier: ``text`` → PDF text layer; ``scan``/``noisy`` → Tesseract."""
    if tier == "text":
        return ocr_pdf_text(path)
    if tier in ("scan", "noisy"):
        return ocr_png_tesseract(path)
    raise ValueError(f"unknown tier: {tier!r}")


def cache_file(cache_dir: Path, doc_id: str) -> Path:
    return cache_dir / f"{doc_id}.json"


def load_cached_ocr(cache_dir: Path, doc_id: str, sha256: str) -> OcrResult | None:
    path = cache_file(cache_dir, doc_id)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if data.get("sha256") != sha256:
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
) -> OcrResult:
    """Return cached OCR for this document sha, or run OCR and cache it."""
    if not force:
        cached = load_cached_ocr(cache_dir, doc_id, sha256)
        if cached is not None:
            return cached
    result = ocr_document(path, tier)
    cache_dir.mkdir(parents=True, exist_ok=True)
    payload = {"doc_id": doc_id, "sha256": sha256, **asdict(result)}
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
