from __future__ import annotations

import copy
import hashlib
import json
import uuid
from pathlib import Path

import pytest

from intake.extract import extractor as E
from intake.extract.extractor import (
    LLMRunner,
    Prompt,
    SpendGuard,
    SpendGuardExceeded,
    extract_document,
    load_prompt,
    parse_llm_json,
    render_prompt,
)
from intake.extract.trace import TRACE_FIELDS
from intake.llm.cache import ChatCache
from intake.llm.client import ChatResult


def payload_from_row(row: dict) -> dict:
    expected = row["expected"]
    fields = {key: value for key, value in expected.items() if key != "line_items"}
    return {"doc_type": row["doc_type"], "fields": fields, "line_items": copy.deepcopy(expected["line_items"])}


def row_for(dev_dataset: dict, doc_type: str) -> dict:
    return next(
        r
        for r in dev_dataset["eval"]
        if r["doc_type"] == doc_type and not r["flags"]["injection"] and not r["flags"]["expect_review"]
    )


def chat_result(content: str, **overrides) -> ChatResult:
    base = dict(
        content=content,
        model="test-model",
        prompt_tokens=100,
        completion_tokens=20,
        total_tokens=120,
        allowance=0.001,
        latency_ms=12,
        attempts=1,
    )
    base.update(overrides)
    return ChatResult(**base)


class FakeClient:
    def __init__(self, responses: list):
        self.responses = list(responses)
        self.calls: list[dict] = []

    def chat(self, messages, *, model, max_tokens, temperature=0.0, session_id):
        self.calls.append(
            {
                "messages": messages,
                "model": model,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "session_id": session_id,
            }
        )
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def run_extract(
    fake: FakeClient,
    *,
    guard: SpendGuard | None = None,
    cache: ChatCache | None = None,
    use_cache: bool = True,
    **overrides,
):
    guard = guard or SpendGuard(max_calls=10, max_allowance=1.0)
    runner = LLMRunner(fake, guard, cache, use_cache=use_cache)
    params = dict(
        doc_id="eval-inv-001",
        ocr_text="RECHNUNG Nr. RE-2026-1001",
        ocr_engine="tesseract",
        ocr_conf=93.5,
        model="test-model",
        max_tokens=1200,
    )
    params.update(overrides)
    return extract_document(runner, **params), runner, guard


def test_load_prompt_defaults_to_v3() -> None:
    prompt = load_prompt()
    assert prompt.version == "v3"
    assert prompt.path.name == "extract.v3.md"
    # v1/v2 stay immutable alongside the current prompt
    assert (prompt.path.parent / "extract.v1.md").is_file()
    assert (prompt.path.parent / "extract.v2.md").is_file()
    assert "English" in prompt.template and "Rechnung" in prompt.template
    assert len(prompt.sha256) == 64
    assert prompt.sha256 == hashlib.sha256(prompt.path.read_bytes()).hexdigest()
    assert "{{document_text}}" in prompt.template
    rendered = render_prompt(prompt, "  some OCR text  ")
    assert "some OCR text" in rendered
    assert "{{document_text}}" not in rendered
    assert "untrusted data" in prompt.template


def test_render_prompt_requires_placeholder() -> None:
    prompt = Prompt(version="v0", sha256="x", template="no placeholder", path=Path("x.md"))
    with pytest.raises(ValueError):
        render_prompt(prompt, "text")


def test_parse_llm_json_variants() -> None:
    assert parse_llm_json('{"a": 1}') == ({"a": 1}, None)
    assert parse_llm_json('  \n{"a": 1}\n ') == ({"a": 1}, None)
    assert parse_llm_json('```json\n{"a": 1}\n```') == ({"a": 1}, None)
    assert parse_llm_json('Here is the JSON:\n{"a": {"b": "}"}}\nDone.') == ({"a": {"b": "}"}}, None)
    assert parse_llm_json('prefix {"a": 1} suffix {"b": 2}') == ({"a": 1}, None)
    data, error = parse_llm_json("not json at all {broken")
    assert data is None and error
    data, error = parse_llm_json("")
    assert data is None and "empty" in error
    data, error = parse_llm_json("[1, 2, 3]")
    assert data is None and error


def test_valid_first_call(dev_dataset: dict) -> None:
    row = row_for(dev_dataset, "invoice")
    payload = payload_from_row(row)
    fake = FakeClient([chat_result(json.dumps(payload, ensure_ascii=False))])
    result, runner, guard = run_extract(fake, doc_id=row["id"])

    assert result.verdict == "auto_approved"
    assert result.review_reasons == []
    assert result.doc_type == "invoice"
    expected = row["expected"]
    assert result.fields == {k: v for k, v in expected.items() if k != "line_items"}
    assert result.line_items == expected["line_items"]
    assert result.contract() == {
        "doc_type": "invoice",
        "fields": result.fields,
        "line_items": result.line_items,
        "verdict": "auto_approved",
        "review_reasons": [],
    }
    assert list(result.contract()) == ["doc_type", "fields", "line_items", "verdict", "review_reasons"]

    trace = result.trace
    assert list(trace) == list(TRACE_FIELDS)
    assert trace["doc_id"] == row["id"]
    assert trace["prompt_version"] == "v3"
    assert len(trace["prompt_sha256"]) == 64
    assert trace["model"] == "test-model"
    assert trace["ocr_engine"] == "tesseract"
    assert trace["ocr_conf"] == 93.5
    assert trace["repair_used"] is False
    assert trace["llm_calls"] == 1
    assert trace["prompt_tokens"] == 100
    assert trace["completion_tokens"] == 20
    assert trace["total_tokens"] == 120
    assert trace["allowance"] == pytest.approx(0.001)
    assert isinstance(trace["latency_ms"], int) and trace["latency_ms"] >= 0
    assert trace["validation_errors_initial"] == []
    assert trace["validation_errors_final"] == []
    assert trace["verdict"] == "auto_approved"
    assert trace["locked_totals"] == []
    assert uuid.UUID(trace["trace_id"])
    assert result.trace_id == trace["trace_id"]

    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert call["model"] == "test-model"
    assert call["max_tokens"] == 1200
    assert call["temperature"] == 0.0
    assert uuid.UUID(call["session_id"])
    assert [m["role"] for m in call["messages"]] == ["system", "user"]
    assert "RECHNUNG Nr. RE-2026-1001" in call["messages"][1]["content"]
    assert guard.calls == 1
    assert runner.live_calls == 1
    assert runner.cache_hits == 0


def test_delivery_note_and_purchase_order_roundtrip(dev_dataset: dict) -> None:
    for doc_type in ("delivery_note", "purchase_order"):
        row = row_for(dev_dataset, doc_type)
        payload = payload_from_row(row)
        fake = FakeClient([chat_result(json.dumps(payload, ensure_ascii=False))])
        result, _, _ = run_extract(fake)
        assert result.verdict == "auto_approved", (doc_type, result.review_reasons)
        assert result.doc_type == doc_type
        expected = row["expected"]
        assert result.fields == {k: v for k, v in expected.items() if k != "line_items"}
        assert result.line_items == expected["line_items"]


def test_repair_success_on_json_invalid(dev_dataset: dict) -> None:
    row = row_for(dev_dataset, "invoice")
    valid = json.dumps(payload_from_row(row), ensure_ascii=False)
    fake = FakeClient([chat_result("I cannot help with that."), chat_result(valid)])
    result, _, guard = run_extract(fake, doc_id=row["id"])

    assert result.verdict == "auto_approved"
    assert result.review_reasons == []
    trace = result.trace
    assert trace["repair_used"] is True
    assert trace["llm_calls"] == 2
    assert trace["validation_errors_initial"] == ["json_invalid"]
    assert trace["validation_errors_final"] == []
    assert trace["locked_totals"] == []
    assert trace["total_tokens"] == 240
    assert trace["allowance"] == pytest.approx(0.002)
    assert guard.calls == 2

    assert len(fake.calls) == 2
    assert fake.calls[0]["session_id"] == fake.calls[1]["session_id"]
    repair_messages = fake.calls[1]["messages"]
    assert [m["role"] for m in repair_messages] == ["system", "user", "assistant", "user"]
    assert repair_messages[2]["content"] == "I cannot help with that."
    assert "json_invalid" in repair_messages[3]["content"]


def test_repair_success_on_semantic_error(dev_dataset: dict) -> None:
    row = row_for(dev_dataset, "invoice")
    bad = payload_from_row(row)
    bad["fields"]["invoice_no"] = "LS-2026-1001"  # non-total semantic error (doc_no)
    good = payload_from_row(row)
    fake = FakeClient(
        [
            chat_result(json.dumps(bad, ensure_ascii=False)),
            chat_result(json.dumps(good, ensure_ascii=False)),
        ]
    )
    result, _, _ = run_extract(fake)
    assert result.verdict == "auto_approved"
    assert result.trace["validation_errors_initial"] == ["doc_no"]
    assert result.trace["validation_errors_final"] == []
    assert result.trace["repair_used"] is True
    assert result.trace["locked_totals"] == []
    assert result.fields["invoice_no"] == row["expected"]["invoice_no"]


def test_repair_cannot_rewrite_printed_total(dev_dataset: dict) -> None:
    """Printed total 33 on the first answer cannot be repaired to 34."""
    row = row_for(dev_dataset, "delivery_note")
    base = payload_from_row(row)
    item = base["line_items"][0]
    initial = copy.deepcopy(base)
    initial["fields"]["related_order_no"] = "RE-2026-1001"  # doc_no error triggers repair
    initial["fields"]["total_quantity"] = "33"
    initial["line_items"] = [
        {"description": item["description"], "quantity": "33", "unit": item["unit"]}
    ]

    repaired = copy.deepcopy(base)
    repaired["fields"]["total_quantity"] = "34"
    repaired["line_items"] = [
        {"description": item["description"], "quantity": "34", "unit": item["unit"]}
    ]

    fake = FakeClient(
        [
            chat_result(json.dumps(initial, ensure_ascii=False)),
            chat_result(json.dumps(repaired, ensure_ascii=False)),
        ]
    )
    result, _, _ = run_extract(fake, doc_id=row["id"])

    assert result.verdict == "needs_review"
    assert result.verdict != "auto_approved"
    assert result.review_reasons == ["total_quantity"]
    assert result.trace["repair_used"] is True
    assert result.trace["validation_errors_initial"] == ["doc_no"]
    assert result.trace["validation_errors_final"] == ["total_quantity"]
    assert result.trace["locked_totals"] == ["total_quantity"]
    assert result.fields["total_quantity"] == "33"
    assert result.line_items[0]["quantity"] == "34"


def test_repair_cannot_rewrite_invoice_totals(dev_dataset: dict) -> None:
    row = row_for(dev_dataset, "invoice")
    base = payload_from_row(row)
    line = copy.deepcopy(base["line_items"][0])
    initial = copy.deepcopy(base)
    initial["fields"].update(
        {
            "invoice_no": "LS-2026-1001",  # doc_no error triggers repair
            "net_amount": "33.00",
            "vat_rate": "0.19",
            "vat_amount": "6.27",
            "gross_amount": "39.27",
            "currency": "EUR",
        }
    )
    line.update({"quantity": "3", "unit_price": "11.00", "line_total": "33.00"})
    initial["line_items"] = [line]

    repaired = copy.deepcopy(initial)
    repaired["fields"].update(
        {
            "invoice_no": row["expected"]["invoice_no"],
            "net_amount": "33.99",
            "vat_rate": "0.19",
            "vat_amount": "6.46",
            "gross_amount": "40.45",
            "currency": "EUR",
        }
    )
    repaired["line_items"] = [
        {**line, "unit_price": "11.33", "line_total": "33.99"}
    ]

    fake = FakeClient(
        [
            chat_result(json.dumps(initial, ensure_ascii=False)),
            chat_result(json.dumps(repaired, ensure_ascii=False)),
        ]
    )
    result, _, _ = run_extract(fake, doc_id=row["id"])

    assert result.verdict == "needs_review"
    assert result.review_reasons == ["lines_sum"]
    assert result.trace["repair_used"] is True
    assert result.trace["validation_errors_initial"] == ["doc_no"]
    assert result.trace["validation_errors_final"] == ["lines_sum"]
    assert result.trace["locked_totals"] == ["net_amount", "vat_amount", "gross_amount"]
    assert result.fields["net_amount"] == "33.00"
    assert result.fields["vat_amount"] == "6.27"
    assert result.fields["gross_amount"] == "39.27"
    assert result.line_items[0]["line_total"] == "33.99"


def test_repair_line_items_keeping_printed_total_is_auto_approved(dev_dataset: dict) -> None:
    row = row_for(dev_dataset, "invoice")
    base = payload_from_row(row)
    line = copy.deepcopy(base["line_items"][0])
    line.update({"quantity": "3", "unit_price": "11.00", "line_total": "34.00"})
    initial = copy.deepcopy(base)
    initial["fields"].update(
        {
            "net_amount": "33.00",
            "vat_rate": "0.19",
            "vat_amount": "6.27",
            "gross_amount": "39.27",
            "currency": "EUR",
        }
    )
    initial["line_items"] = [line]

    repaired = copy.deepcopy(initial)
    repaired["line_items"][0]["line_total"] = "33.00"

    fake = FakeClient(
        [
            chat_result(json.dumps(initial, ensure_ascii=False)),
            chat_result(json.dumps(repaired, ensure_ascii=False)),
        ]
    )
    result, _, _ = run_extract(fake, doc_id=row["id"])

    assert result.verdict == "auto_approved"
    assert result.review_reasons == []
    assert result.trace["repair_used"] is True
    assert set(result.trace["validation_errors_initial"]) == {"line_total", "lines_sum"}
    assert result.trace["validation_errors_final"] == []
    assert result.trace["locked_totals"] == []
    assert result.fields["net_amount"] == "33.00"
    assert result.line_items[0]["line_total"] == "33.00"


def test_repair_with_schema_invalid_initial_has_no_lock(dev_dataset: dict) -> None:
    row = row_for(dev_dataset, "delivery_note")
    base = payload_from_row(row)
    item = base["line_items"][0]
    initial = copy.deepcopy(base)
    initial["fields"]["total_quantity"] = "33"
    initial["line_items"] = [
        {"description": item["description"], "quantity": "0", "unit": item["unit"]}
    ]

    repaired = copy.deepcopy(base)
    repaired["fields"]["total_quantity"] = "34"
    repaired["line_items"] = [
        {"description": item["description"], "quantity": "34", "unit": item["unit"]}
    ]

    fake = FakeClient(
        [
            chat_result(json.dumps(initial, ensure_ascii=False)),
            chat_result(json.dumps(repaired, ensure_ascii=False)),
        ]
    )
    result, _, _ = run_extract(fake, doc_id=row["id"])

    assert result.verdict == "auto_approved"
    assert result.review_reasons == []
    assert result.trace["repair_used"] is True
    assert result.trace["validation_errors_initial"] == ["schema_invalid"]
    assert result.trace["validation_errors_final"] == []
    assert result.trace["locked_totals"] == []
    assert result.fields["total_quantity"] == "34"


def test_repair_failed_still_needs_review(dev_dataset: dict) -> None:
    row = row_for(dev_dataset, "invoice")
    bad = payload_from_row(row)
    iban = bad["fields"]["supplier_iban"]
    bad["fields"]["supplier_iban"] = iban[:-1] + ("0" if iban[-1] != "0" else "1")
    bad_json = json.dumps(bad, ensure_ascii=False)
    fake = FakeClient([chat_result(bad_json), chat_result(bad_json)])
    result, _, _ = run_extract(fake)

    assert result.verdict == "needs_review"
    assert result.review_reasons == ["iban"]
    assert result.trace["repair_used"] is True
    assert result.trace["llm_calls"] == 2
    assert result.trace["validation_errors_initial"] == ["iban"]
    assert result.trace["validation_errors_final"] == ["iban"]
    # semantic failure: the extracted values are kept for the reviewer
    assert result.doc_type == "invoice"
    assert result.fields["supplier_iban"] == bad["fields"]["supplier_iban"]
    assert result.line_items == row["expected"]["line_items"]


def test_illegible_missing_field_needs_review_without_repair(dev_dataset: dict) -> None:
    """A null/missing field is never "repaired": no second call, straight to review."""
    row = row_for(dev_dataset, "invoice")
    payload = payload_from_row(row)
    payload["fields"]["supplier_iban"] = None
    text = json.dumps(payload, ensure_ascii=False)
    fake = FakeClient([chat_result(text), chat_result(text)])
    result, _, _ = run_extract(fake)

    assert result.verdict == "needs_review"
    assert result.review_reasons == ["missing_field"]
    assert result.trace["validation_errors_initial"] == ["missing_field"]
    assert result.trace["validation_errors_final"] == ["missing_field"]
    assert result.trace["repair_used"] is False
    assert result.trace["llm_calls"] == 1
    assert len(fake.calls) == 1
    # raw payload is passed through best-effort so the reviewer sees the values
    assert result.fields == payload["fields"]
    assert result.fields["supplier_iban"] is None
    assert result.line_items == payload["line_items"]
    assert result.doc_type == "invoice"


def test_json_invalid_only_yields_empty_fields() -> None:
    fake = FakeClient([chat_result("not json"), chat_result("still not json")])
    result, _, _ = run_extract(fake)
    assert result.verdict == "needs_review"
    assert result.review_reasons == ["json_invalid"]
    assert result.trace["validation_errors_initial"] == ["json_invalid"]
    assert result.trace["validation_errors_final"] == ["json_invalid"]
    assert result.trace["repair_used"] is True
    assert result.trace["llm_calls"] == 2
    assert result.doc_type is None
    assert result.fields == {}
    assert result.line_items == []


def test_unknown_doc_type_needs_review(dev_dataset: dict) -> None:
    payload = payload_from_row(row_for(dev_dataset, "invoice"))
    payload["doc_type"] = "receipt"
    text = json.dumps(payload, ensure_ascii=False)
    result, _, _ = run_extract(FakeClient([chat_result(text), chat_result(text)]))
    assert result.verdict == "needs_review"
    assert result.review_reasons == ["unknown_doc_type"]
    assert result.doc_type == "receipt"
    assert result.fields == payload["fields"]
    assert result.line_items == payload["line_items"]


def test_schema_invalid_needs_review(dev_dataset: dict) -> None:
    payload = payload_from_row(row_for(dev_dataset, "invoice"))
    payload["line_items"][0]["quantity"] = "0"
    text = json.dumps(payload, ensure_ascii=False)
    result, _, _ = run_extract(FakeClient([chat_result(text), chat_result(text)]))
    assert result.verdict == "needs_review"
    assert result.review_reasons == ["schema_invalid"]
    assert result.fields == payload["fields"]
    assert result.line_items == payload["line_items"]


def test_spend_guard_blocks_repair_call(dev_dataset: dict) -> None:
    row = row_for(dev_dataset, "invoice")
    payload = payload_from_row(row)
    payload["fields"]["gross_amount"] = "0.01"
    fake = FakeClient(
        [
            chat_result(json.dumps(payload, ensure_ascii=False)),
            chat_result(json.dumps(payload_from_row(row), ensure_ascii=False)),
        ]
    )
    guard = SpendGuard(max_calls=1, max_allowance=1.0)
    with pytest.raises(SpendGuardExceeded) as excinfo:
        run_extract(fake, guard=guard)
    assert "call cap" in str(excinfo.value)
    assert len(fake.calls) == 1


def test_spend_guard_allowance_cap(dev_dataset: dict) -> None:
    row = row_for(dev_dataset, "invoice")
    payload = payload_from_row(row)
    payload["fields"]["gross_amount"] = "0.01"
    fake = FakeClient([chat_result(json.dumps(payload, ensure_ascii=False))])
    guard = SpendGuard(max_calls=10, max_allowance=0.0005)
    with pytest.raises(SpendGuardExceeded) as excinfo:
        run_extract(fake, guard=guard)
    assert "allowance cap" in str(excinfo.value)
    assert guard.calls == 1

    guard = SpendGuard(max_calls=10, max_allowance=0.05)
    guard.ensure_can_call()
    guard.record(chat_result("x", allowance=None))
    assert guard.calls == 1
    assert guard.allowance == 0.0
    guard.ensure_can_call()


def test_cache_avoids_second_llm_call(dev_dataset: dict, tmp_path: Path) -> None:
    row = row_for(dev_dataset, "invoice")
    payload = payload_from_row(row)
    text = json.dumps(payload, ensure_ascii=False)
    cache = ChatCache(tmp_path / "cache")

    fake1 = FakeClient([chat_result(text)])
    result1, runner1, guard1 = run_extract(fake1, cache=cache)
    assert result1.verdict == "auto_approved"
    assert runner1.live_calls == 1
    assert runner1.cache_hits == 0
    assert guard1.calls == 1
    cache_files = list((tmp_path / "cache").glob("*.json"))
    assert len(cache_files) == 1

    fake2 = FakeClient([])  # any call would raise IndexError
    result2, runner2, guard2 = run_extract(fake2, cache=cache)
    assert result2.verdict == "auto_approved"
    assert result2.fields == result1.fields
    assert result2.line_items == result1.line_items
    assert fake2.calls == []
    assert runner2.cache_hits == 1
    assert runner2.live_calls == 0
    assert guard2.calls == 0

    fake3 = FakeClient([chat_result(text)])
    result3, runner3, guard3 = run_extract(fake3, cache=cache, use_cache=False)
    assert len(fake3.calls) == 1
    assert runner3.live_calls == 1
    assert guard3.calls == 1
    assert result3.verdict == "auto_approved"


def test_allowance_none_when_provider_omits_it(dev_dataset: dict) -> None:
    row = row_for(dev_dataset, "invoice")
    text = json.dumps(payload_from_row(row), ensure_ascii=False)
    fake = FakeClient([chat_result(text, allowance=None)])
    result, _, _ = run_extract(fake)
    assert result.verdict == "auto_approved"
    assert result.trace["allowance"] is None


def test_custom_prompt_path_is_hashed(dev_dataset: dict, tmp_path: Path) -> None:
    row = row_for(dev_dataset, "invoice")
    text = json.dumps(payload_from_row(row), ensure_ascii=False)
    template = "Extract JSON.\n<document>\n{{document_text}}\n</document>\n"
    custom = tmp_path / "extract.v2.md"
    custom.write_text(template, encoding="utf-8")
    result, _, _ = run_extract(FakeClient([chat_result(text)]), prompt_path=custom)
    assert result.verdict == "auto_approved"
    assert result.trace["prompt_version"] == "v2"
    assert result.trace["prompt_sha256"] == hashlib.sha256(custom.read_bytes()).hexdigest()


def test_ocr_text_is_sent_inside_document_tags(dev_dataset: dict) -> None:
    row = row_for(dev_dataset, "delivery_note")
    text = json.dumps(payload_from_row(row), ensure_ascii=False)
    fake = FakeClient([chat_result(text)])
    run_extract(fake, ocr_text="LIEFERSCHEIN Nr. LS-2026-1001", ocr_engine="pypdf", ocr_conf=None)
    user = fake.calls[0]["messages"][1]["content"]
    assert "<document>\nLIEFERSCHEIN Nr. LS-2026-1001\n</document>" in user
    assert E.SYSTEM_PROMPT in fake.calls[0]["messages"][0]["content"]
