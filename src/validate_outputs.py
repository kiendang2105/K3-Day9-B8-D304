from __future__ import annotations

import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
ISSUES = {
    "canceled_order_paid",
    "unavailable_order_paid",
    "late_delivery_seller",
    "late_delivery_logistics",
    "valid_split_payment",
    "unsupported_late_claim",
}
ACTIONS = {
    "issue_full_refund",
    "refund_freight",
    "explain_valid_split_payment",
    "reject_late_refund",
}
EVIDENCE_PATTERN = re.compile(
    r"^(order:[0-9a-f]+|item:[0-9a-f]+:\d+|payment:[0-9a-f]+:\d+|seller:[0-9a-f]+|policy:[A-Z_]+)$"
)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def load_refs() -> dict[str, Any]:
    orders = {row["order_id"] for row in read_csv(ROOT / "data" / "olist_orders_dataset.csv")}
    sellers = {row["seller_id"] for row in read_csv(ROOT / "data" / "olist_sellers_dataset.csv")}
    items: dict[str, set[str]] = defaultdict(set)
    payments: dict[str, set[str]] = defaultdict(set)
    for row in read_csv(ROOT / "data" / "olist_order_items_dataset.csv"):
        items[row["order_id"]].add(row["order_item_id"])
    for row in read_csv(ROOT / "data" / "olist_order_payments_dataset.csv"):
        payments[row["order_id"]].add(row["payment_sequential"])
    return {"orders": orders, "sellers": sellers, "items": items, "payments": payments}


def validate_one(path: Path, refs: dict[str, Any]) -> list[str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    errors: list[str] = []
    order_ids = data["affected_entities"]["order_ids"]
    if path.stem != data["case_id"]:
        errors.append("case_id_filename_mismatch")
    if len(order_ids) != 1 or order_ids[0] not in refs["orders"]:
        errors.append("invalid_order_id")
    if data["assessment"]["primary_issue"] not in ISSUES:
        errors.append("invalid_primary_issue")
    if data["assessment"]["case_status"] not in {"action_required", "no_action"}:
        errors.append("invalid_case_status")
    if not 0 <= data["assessment"]["confidence"] <= 1:
        errors.append("invalid_confidence")
    if len(data["affected_entities"]["item_ids"]) > 5:
        errors.append("too_many_item_ids")
    if len(data["affected_entities"]["seller_ids"]) > 5:
        errors.append("too_many_seller_ids")
    if len(data["affected_entities"]["payment_ids"]) > 5:
        errors.append("too_many_payment_ids")
    if len(data["evidence_ids"]) > 10:
        errors.append("too_many_evidence_ids")
    if len(data["root_cause_analysis"]["ranked_causes"]) > 3:
        errors.append("too_many_causes")
    if len(data["root_cause_analysis"]["responsible_parties"]) > 3:
        errors.append("too_many_responsible_parties")
    if len(data["resolution_actions"]) > 5:
        errors.append("too_many_actions")
    for action in data["resolution_actions"]:
        if action not in ACTIONS:
            errors.append(f"invalid_action:{action}")

    order_id = order_ids[0] if order_ids else ""
    for item_id in data["affected_entities"]["item_ids"]:
        item_order_id, _, seq = item_id.partition(":")
        if item_order_id != order_id or seq not in refs["items"].get(item_order_id, set()):
            errors.append(f"invalid_item:{item_id}")
    for seller_id in data["affected_entities"]["seller_ids"]:
        if seller_id not in refs["sellers"]:
            errors.append(f"invalid_seller:{seller_id}")
    for payment_id in data["affected_entities"]["payment_ids"]:
        payment_order_id, _, seq = payment_id.partition(":")
        if payment_order_id != order_id or seq not in refs["payments"].get(payment_order_id, set()):
            errors.append(f"invalid_payment:{payment_id}")
    for evidence_id in data["evidence_ids"]:
        if not EVIDENCE_PATTERN.match(evidence_id):
            errors.append(f"invalid_evidence_format:{evidence_id}")
    return errors


def main() -> None:
    refs = load_refs()
    output_files = sorted((ROOT / "output").glob("EC_*.json"))
    issue_counts: Counter[str] = Counter()
    errors: dict[str, list[str]] = {}
    for path in output_files:
        data = json.loads(path.read_text(encoding="utf-8"))
        issue_counts[data["assessment"]["primary_issue"]] += 1
        case_errors = validate_one(path, refs)
        if case_errors:
            errors[path.name] = case_errors

    summary = {
        "output_file_count": len(output_files),
        "issue_counts": dict(sorted(issue_counts.items())),
        "error_count": sum(len(v) for v in errors.values()),
        "errors": errors,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if errors or len(output_files) != 50:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
