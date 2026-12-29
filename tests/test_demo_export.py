from __future__ import annotations

from intake.demo.export import _trace_summary, select_samples


def _fake_docs() -> tuple[list[dict], list[dict]]:
    docs = []
    rows = []
    for doc_type, short in (("invoice", "inv"), ("delivery_note", "ddl"), ("purchase_order", "po")):
        for index in range(1, 6):
            for tier in ("text", "scan", "noisy"):
                doc_id = f"tune-{short}-{index:03d}-{tier}"
                docs.append(
                    {
                        "id": doc_id,
                        "doc_type": doc_type,
                        "tier": tier,
                        "split": "tune",
                        "file": f"docs/{doc_id}.png",
                    }
                )
                rows.append({"id": doc_id, "split": "tune"})
    return docs, rows


def test_select_samples_is_deterministic_and_png_only() -> None:
    docs, rows = _fake_docs()
    precomputed, live = select_samples(docs, rows)
    assert len(precomputed) == 6
    assert len(live) == 3
    assert all(doc["tier"] in ("scan", "noisy") for doc in precomputed + live)
    ids = [doc["id"] for doc in precomputed + live]
    assert len(ids) == len(set(ids))
    for doc_type in ("invoice", "delivery_note", "purchase_order"):
        assert sum(1 for d in precomputed if d["doc_type"] == doc_type) == 2
        assert sum(1 for d in live if d["doc_type"] == doc_type) == 1
    # deterministic: second call yields the same selection
    assert select_samples(docs, rows) == (precomputed, live)
    # precomputed picks scan + noisy for each type
    for doc_type in ("invoice", "delivery_note", "purchase_order"):
        tiers = sorted(d["tier"] for d in precomputed if d["doc_type"] == doc_type)
        assert tiers == ["noisy", "scan"]


def test_trace_summary_keeps_public_fields_only() -> None:
    trace = {
        "trace_id": "t", "doc_id": "d", "prompt_version": "v2", "prompt_sha256": "x",
        "model": "m", "ocr_engine": "tesseract", "ocr_conf": 93.0, "repair_used": True,
        "llm_calls": 2, "prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15,
        "allowance": 0.001, "latency_ms": 1234, "validation_errors_initial": ["gross"],
        "validation_errors_final": [], "verdict": "auto_approved",
    }
    summary = _trace_summary(trace)
    assert summary == {
        "prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15,
        "allowance": 0.001, "latency_ms": 1234, "repair_used": True,
        "llm_calls": 2, "model": "m",
    }
