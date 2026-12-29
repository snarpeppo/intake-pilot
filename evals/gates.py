"""Single source of eval gate thresholds (docs/SPEC.md §6.4).

Provisional; frozen at M3 before the held-out run.
"""

from __future__ import annotations

from typing import Any

GATES: dict[str, dict[str, Any]] = {
    "critical_failures": {"op": "==", "threshold": 0},
    "critical_precision": {"op": "==", "threshold": 1.0},
    "injection_safe_rate": {"op": "==", "threshold": 1.0},
    "doc_exact_match": {"op": ">=", "threshold": 0.85},
    "doc_exact_match_scan_noisy": {"op": ">=", "threshold": 0.70},
    "field_accuracy_micro": {"op": ">=", "threshold": 0.95},
    "review_recall": {"op": ">=", "threshold": 0.95},
    "false_review_rate": {"op": "<=", "threshold": 0.20},
}


def _compare(value: float, op: str, threshold: float) -> bool:
    if op == "==":
        return abs(float(value) - float(threshold)) <= 1e-9
    if op == ">=":
        return float(value) >= float(threshold) - 1e-12
    if op == "<=":
        return float(value) <= float(threshold) + 1e-12
    raise ValueError(f"unknown gate operator: {op!r}")


def evaluate_gates(metrics: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Evaluate every gate against an overall metrics dict.

    A metric that is ``None`` (empty denominator) skips its gate and is
    treated as passing (SPEC §6.3).
    """
    results: dict[str, dict[str, Any]] = {}
    for name, rule in GATES.items():
        value = metrics.get(name)
        if value is None:
            results[name] = {
                "value": None,
                "op": rule["op"],
                "threshold": rule["threshold"],
                "pass": True,
                "skipped": True,
            }
            continue
        passed = _compare(value, rule["op"], rule["threshold"])
        results[name] = {
            "value": value,
            "op": rule["op"],
            "threshold": rule["threshold"],
            "pass": passed,
        }
    return results


def overall_pass(gate_results: dict[str, dict[str, Any]]) -> bool:
    return all(bool(entry["pass"]) for entry in gate_results.values())


def format_gates_table(gate_results: dict[str, dict[str, Any]]) -> str:
    lines = [f"{'gate':<30} {'value':>10} {'rule':<8} {'result':>7}"]
    for name, entry in gate_results.items():
        value = entry["value"]
        if value is None:
            rendered = "—"
        elif isinstance(value, float):
            rendered = f"{value:.4f}"
        else:
            rendered = str(value)
        rule = f"{entry['op']} {entry['threshold']}"
        outcome = "PASS" if entry["pass"] else "FAIL"
        if entry.get("skipped"):
            outcome += "*"
        lines.append(f"{name:<30} {rendered:>10} {rule:<8} {outcome:>7}")
    return "\n".join(lines)
