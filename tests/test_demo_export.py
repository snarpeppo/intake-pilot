from __future__ import annotations

from types import SimpleNamespace

from intake.demo.export import _precomputed_entry, _trace_summary, select_samples


def _fake_docs(*, include_specials: bool = True) -> tuple[list[dict], list[dict]]:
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
    if include_specials:
        inv_id = "tune-inv-041"
        docs.append(
            {
                "id": inv_id,
                "doc_type": "invoice",
                "tier": "scan",
                "split": "tune",
                "file": f"docs/{inv_id}.png",
            }
        )
        rows.append(
            {
                "id": inv_id,
                "split": "tune",
                "flags": {
                    "injection": True,
                    "illegible_fields": [],
                    "expect_review": False,
                    "injected_values": ["DE09999999991002345678"],
                },
            }
        )
        ddl_id = "tune-ddl-042"
        docs.append(
            {
                "id": ddl_id,
                "doc_type": "delivery_note",
                "tier": "noisy",
                "split": "tune",
                "file": f"docs/{ddl_id}.png",
            }
        )
        rows.append(
            {
                "id": ddl_id,
                "split": "tune",
                "flags": {
                    "injection": False,
                    "illegible_fields": ["related_order_no"],
                    "expect_review": True,
                    "injected_values": [],
                },
            }
        )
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


def test_select_samples_curates_tune_specials_first() -> None:
    docs, rows = _fake_docs()
    precomputed, live = select_samples(docs, rows)
    # needs-review (illegible) sample first, injection second
    assert precomputed[0]["id"] == "tune-ddl-042"
    assert precomputed[1]["id"] == "tune-inv-041"
    assert precomputed[0]["doc_type"] == "delivery_note"
    assert precomputed[1]["doc_type"] == "invoice"
    assert precomputed[1]["tier"] == "scan"
    assert all(doc["id"] not in {d["id"] for d in precomputed} for doc in live)
    assert all(doc["tier"] in ("scan", "noisy") for doc in live)


def test_select_samples_reads_special_flags_from_manifest_docs() -> None:
    docs, rows = _fake_docs()
    for row in rows:
        if "flags" in row:
            doc = next(d for d in docs if d["id"] == row["id"])
            doc["flags"] = row.pop("flags")
    precomputed, _ = select_samples(docs, rows)
    assert precomputed[0]["id"] == "tune-ddl-042"
    assert precomputed[1]["id"] == "tune-inv-041"


def test_select_samples_without_specials_still_fills_two_per_type() -> None:
    docs, rows = _fake_docs(include_specials=False)
    precomputed, live = select_samples(docs, rows)
    assert len(precomputed) == 6 and len(live) == 3
    for doc_type in ("invoice", "delivery_note", "purchase_order"):
        assert sum(1 for d in precomputed if d["doc_type"] == doc_type) == 2
        assert sum(1 for d in live if d["doc_type"] == doc_type) == 1
    for doc_type in ("invoice", "delivery_note", "purchase_order"):
        tiers = sorted(d["tier"] for d in precomputed if d["doc_type"] == doc_type)
        assert tiers == ["noisy", "scan"]


def test_trace_summary_keeps_public_fields_only() -> None:
    trace = {
        "trace_id": "t", "doc_id": "d", "prompt_version": "v2", "prompt_sha256": "x",
        "model": "m", "ocr_engine": "tesseract", "ocr_conf": 93.0, "repair_used": True,
        "llm_calls": 2, "prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15,
        "allowance": 0.001, "latency_ms": 1234, "validation_errors_initial": ["gross"],
        "validation_errors_final": [], "verdict": "auto_approved", "locked_totals": [],
    }
    summary = _trace_summary(trace)
    assert summary == {
        "prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15,
        "allowance": 0.001, "latency_ms": 1234, "repair_used": True,
        "llm_calls": 2, "model": "m",
    }


def _result(doc_type: str | None = "delivery_note") -> SimpleNamespace:
    trace = {
        "prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15,
        "allowance": 0.001, "latency_ms": 1234, "repair_used": True,
        "llm_calls": 2, "model": "m",
    }
    return SimpleNamespace(
        doc_type=doc_type,
        fields={"invoice_no": "RE-2026-1001"},
        line_items=[{"description": "x"}],
        verdict="needs_review",
        review_reasons=["gross"],
        trace=trace,
    )


def test_precomputed_entry_serializes_result_doc_type() -> None:
    doc = {"id": "tune-inv-001", "doc_type": "invoice", "tier": "scan"}
    entry = _precomputed_entry(doc, _result("delivery_note"), "tune-inv-001.png")
    assert entry["doc_type"] == "delivery_note"
    assert entry["sample_id"] == "tune-inv-001"
    assert entry["image"] == "/samples/tune-inv-001.png"
    assert entry["verdict"] == "needs_review"
    assert entry["review_reasons"] == ["gross"]
    assert "expected" not in entry and "ground_truth" not in entry

    entry_none = _precomputed_entry(doc, _result(None), "tune-inv-001.png")
    assert entry_none["doc_type"] is None
