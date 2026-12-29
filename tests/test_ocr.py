from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from intake.ocr import engine
from intake.ocr.engine import OcrResult, cer, levenshtein, normalize_for_cer
from intake.ocr.measure import measure_results

requires_tesseract = pytest.mark.skipif(
    shutil.which("tesseract") is None, reason="tesseract binary not installed"
)


def test_normalize_for_cer() -> None:
    assert normalize_for_cer("  Hallo   WELT\n\tStraße ") == "hallo welt strasse"


def test_levenshtein() -> None:
    assert levenshtein("kitten", "sitting") == 3
    assert levenshtein("abc", "abc") == 0
    assert levenshtein("", "abc") == 3
    assert levenshtein("abc", "") == 3
    assert levenshtein("abcdef", "abcxef") == 1
    assert levenshtein("Überwurfmutter", "Uberwurfmutter") == 1


def test_cer() -> None:
    assert cer("abc", "abc") == 0.0
    assert cer("AbC  def", "abc def") == 0.0
    assert cer("abcd", "abce") == 0.25
    assert cer("", "abc") == 1.0
    assert cer("", "") == 0.0


def test_text_tier_uses_pypdf_and_matches_reference(dev_dataset: dict) -> None:
    manifest = {d["id"]: d for d in dev_dataset["manifest"]["docs"]}
    row = next(r for r in dev_dataset["eval"] if r["tier"] == "text")
    path = dev_dataset["out"] / "evals" / row["file"]
    result = engine.ocr_document(path, "text")
    assert result.engine == "pypdf"
    assert result.version
    assert result.mean_conf is None
    assert result.lang is None
    assert result.psm is None
    assert normalize_for_cer(result.text) == normalize_for_cer(manifest[row["id"]]["reference_text"])
    assert cer(manifest[row["id"]]["reference_text"], result.text) == 0.0


@requires_tesseract
def test_scan_tier_tesseract_recognises_document_number(dev_dataset: dict) -> None:
    manifest = {d["id"]: d for d in dev_dataset["manifest"]["docs"]}
    row = next(
        r
        for r in dev_dataset["eval"]
        if r["tier"] == "scan"
        and r["doc_type"] == "invoice"
        and not r["flags"]["injection"]
        and not r["flags"]["expect_review"]
    )
    path = dev_dataset["out"] / "evals" / row["file"]
    result = engine.ocr_png_tesseract(path)
    assert result.engine == "tesseract"
    assert result.version
    assert result.lang == "deu+eng"
    assert result.psm == 4
    assert result.mean_conf is not None and 0 < result.mean_conf <= 100
    assert row["expected"]["invoice_no"].casefold() in normalize_for_cer(result.text)
    assert cer(manifest[row["id"]]["reference_text"], result.text) < 0.05


def test_heldout_ocr_cache_dir_matches_eval_lookup(tmp_path: Path) -> None:
    from evals.run import _ocr_cache_dir
    from intake.ocr.measure import load_split

    base = tmp_path / "heldout"
    (base / "docs").mkdir(parents=True)
    (base / "manifest.json").write_text(
        json.dumps(
            {
                "docs": [
                    {
                        "id": "heldout-inv-001",
                        "doc_type": "invoice",
                        "tier": "text",
                        "file": "docs/heldout-inv-001.pdf",
                        "sha256": "0" * 64,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    docs, base_dir, cache_dir = load_split("heldout", heldout_dir=base)
    assert base_dir == base.resolve()
    assert cache_dir == (base / "ocr" / "heldout").resolve()
    doc_path = base_dir / docs[0]["file"]
    assert _ocr_cache_dir(doc_path, "heldout") == cache_dir


def test_ocr_cache_roundtrip(dev_dataset: dict, tmp_path: Path) -> None:
    manifest = {d["id"]: d for d in dev_dataset["manifest"]["docs"]}
    row = next(r for r in dev_dataset["eval"] if r["tier"] == "text")
    path = dev_dataset["out"] / "evals" / row["file"]
    cache_dir = tmp_path / "ocr-cache"
    first = engine.ocr_cached(row["id"], path, row["tier"], row["sha256"], cache_dir)
    assert engine.cache_file(cache_dir, row["id"]).is_file()
    cached = engine.load_cached_ocr(cache_dir, row["id"], row["sha256"])
    assert cached == first
    assert engine.load_cached_ocr(cache_dir, row["id"], "other-sha") is None
    assert engine.load_cached_ocr(tmp_path / "empty", row["id"], row["sha256"]) is None
    assert first.text and manifest[row["id"]]["reference_text"]


def test_ocr_cache_requires_current_preprocessing_tag(tmp_path: Path) -> None:
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    (cache_dir / "doc-1.json").write_text(
        json.dumps({"doc_id": "doc-1", "sha256": "abc", "text": "old", "mean_conf": 1.0,
                    "engine": "tesseract", "version": "5", "lang": "deu+eng", "psm": 4}),
        encoding="utf-8",
    )
    assert engine.load_cached_ocr(cache_dir, "doc-1", "abc") is None


@requires_tesseract
def test_deskew_estimates_upright_and_rotated_pages(dev_dataset: dict) -> None:
    from PIL import Image

    row = next(r for r in dev_dataset["eval"] if r["tier"] == "scan")
    image = Image.open(dev_dataset["out"] / "evals" / row["file"]).convert("L")
    assert engine.estimate_skew_deg(image) == 0.0
    rotated = image.rotate(2.5, resample=Image.Resampling.BICUBIC, fillcolor=252)
    angle = engine.estimate_skew_deg(rotated)
    assert -3.0 <= angle <= -2.0, angle
    corrected = engine.deskew_image(rotated)
    assert corrected.size == rotated.size


def test_measure_results_aggregates_by_tier() -> None:
    docs = [
        {"id": "a", "doc_type": "invoice", "tier": "text", "reference_text": "abcd"},
        {"id": "b", "doc_type": "invoice", "tier": "scan", "reference_text": "abcd"},
        {"id": "c", "doc_type": "invoice", "tier": "scan", "reference_text": "abcd"},
    ]
    results = [
        (docs[0], OcrResult("abcd", None, "pypdf", "1.0", None, None)),
        (docs[1], OcrResult("abce", 90.0, "tesseract", "5.5", "deu+eng", 4)),
        (docs[2], OcrResult("abcd", 100.0, "tesseract", "5.5", "deu+eng", 4)),
    ]
    metrics = measure_results(results)
    assert metrics["by_tier"]["text"]["docs"] == 1
    assert metrics["by_tier"]["text"]["mean_cer"] == 0.0
    assert metrics["by_tier"]["text"]["mean_conf"] is None
    assert metrics["by_tier"]["scan"]["docs"] == 2
    assert metrics["by_tier"]["scan"]["mean_cer"] == pytest.approx(0.125)
    assert metrics["by_tier"]["scan"]["max_cer"] == pytest.approx(0.25)
    assert metrics["by_tier"]["scan"]["mean_conf"] == pytest.approx(95.0)
    assert metrics["by_tier"]["noisy"]["docs"] == 0
    assert metrics["overall"]["docs"] == 3
    with pytest.raises(ValueError):
        measure_results([({"id": "x", "doc_type": "invoice", "tier": "text"}, results[0][1])])


def test_default_ocr_langs_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INTAKE_OCR_LANGS", raising=False)
    assert engine.default_ocr_langs() == "deu+eng"
    monkeypatch.setenv("INTAKE_OCR_LANGS", "eng+fra")
    assert engine.default_ocr_langs() == "eng+fra"
    monkeypatch.setenv("INTAKE_OCR_LANGS", "   ")
    assert engine.default_ocr_langs() == "deu+eng"


def test_tesseract_cache_entry_invalidated_when_lang_differs(tmp_path: Path) -> None:
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    (cache_dir / "doc-2.json").write_text(
        json.dumps({"doc_id": "doc-2", "sha256": "abc", "preprocessing": engine.PREPROCESSING,
                    "text": "old", "mean_conf": 90.0, "engine": "tesseract", "version": "5",
                    "lang": "eng", "psm": 4}),
        encoding="utf-8",
    )
    assert engine.load_cached_ocr(cache_dir, "doc-2", "abc") is None  # default expects deu+eng
    assert engine.load_cached_ocr(cache_dir, "doc-2", "abc", expected_lang="eng") is not None
