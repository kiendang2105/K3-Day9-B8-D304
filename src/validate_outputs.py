from __future__ import annotations

import csv
import json
import math
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CENT = Decimal("0.01")
TOLERANCE = Decimal("0.10")
POLICY_VERSION = "EC_POLICY_V1"
ROOT_CAUSE = {
    "canceled_order_paid": "ORDER_CANCELED_AFTER_PAYMENT",
    "unavailable_order_paid": "ORDER_UNAVAILABLE_AFTER_PAYMENT",
    "late_delivery_seller": "SELLER_HANDOFF_AFTER_LIMIT",
    "late_delivery_logistics": "CARRIER_DELIVERED_AFTER_ESTIMATE",
    "valid_split_payment": "MULTIPLE_PAYMENTS_RECONCILED",
    "unsupported_late_claim": "DELIVERY_WITHIN_ESTIMATE",
}
TOP_LEVEL_KEYS = {
    "case_id",
    "assessment",
    "affected_entities",
    "root_cause_analysis",
    "evidence_ids",
    "financial_resolution",
    "resolution_actions",
}


def money(value: Any) -> Decimal:
    result = Decimal(str(value or "0"))
    if not result.is_finite():
        raise ValueError(f"non-finite monetary value: {value}")
    return result.quantize(CENT, rounding=ROUND_HALF_UP)


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def load_data() -> dict[str, Any]:
    orders = {
        row["order_id"]: row
        for row in read_csv(ROOT / "data" / "olist_orders_dataset.csv")
    }
    sellers = {
        row["seller_id"]
        for row in read_csv(ROOT / "data" / "olist_sellers_dataset.csv")
    }
    items: dict[str, list[dict[str, str]]] = defaultdict(list)
    payments: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in read_csv(ROOT / "data" / "olist_order_items_dataset.csv"):
        items[row["order_id"]].append(row)
    for row in read_csv(ROOT / "data" / "olist_order_payments_dataset.csv"):
        payments[row["order_id"]].append(row)
    for rows in items.values():
        rows.sort(key=lambda row: int(row["order_item_id"]))
    for rows in payments.values():
        rows.sort(key=lambda row: int(row["payment_sequential"]))
    return {
        "orders": orders,
        "sellers": sellers,
        "items": items,
        "payments": payments,
    }


def expected_for_case(case: dict[str, Any], refs: dict[str, Any]) -> dict[str, Any]:
    order_id = case["customer_request"]["claimed_order_id"]
    order = refs["orders"][order_id]
    items = refs["items"].get(order_id, [])
    payments = refs["payments"].get(order_id, [])
    item_total = money(sum((money(row["price"]) for row in items), Decimal("0")))
    freight_total = money(
        sum((money(row["freight_value"]) for row in items), Decimal("0"))
    )
    payment_total = money(
        sum((money(row["payment_value"]) for row in payments), Decimal("0"))
    )
    payment_matches = abs(payment_total - item_total - freight_total) <= TOLERANCE

    delivered_customer = parse_dt(order.get("order_delivered_customer_date"))
    estimated = parse_dt(order.get("order_estimated_delivery_date"))
    delivered_carrier = parse_dt(order.get("order_delivered_carrier_date"))
    delivered_after = bool(
        delivered_customer and estimated and delivered_customer > estimated
    )
    delivered_within = bool(
        delivered_customer and estimated and delivered_customer <= estimated
    )
    late_items = []
    comparable_items = 0
    for item in items:
        shipping_limit = parse_dt(item.get("shipping_limit_date"))
        if delivered_carrier is None or shipping_limit is None:
            continue
        comparable_items += 1
        if delivered_carrier > shipping_limit:
            late_items.append(item)
    late_sellers = sorted({row["seller_id"] for row in late_items})
    handoff_on_time = bool(
        items and comparable_items == len(items) and not late_items
    )

    status = order["order_status"]
    if status == "canceled" and payment_total > 0:
        issue = "canceled_order_paid"
        parties = [{"party_type": "platform", "party_id": "OLIST_PLATFORM"}]
        refund = payment_total
        action = "issue_full_refund"
    elif status == "unavailable" and payment_total > 0:
        issue = "unavailable_order_paid"
        parties = [{"party_type": "platform", "party_id": "OLIST_PLATFORM"}]
        refund = payment_total
        action = "issue_full_refund"
    elif delivered_after and late_sellers:
        issue = "late_delivery_seller"
        parties = [
            {"party_type": "seller", "party_id": seller_id}
            for seller_id in late_sellers[:3]
        ]
        refund = freight_total
        action = "refund_freight"
    elif delivered_after and handoff_on_time:
        issue = "late_delivery_logistics"
        parties = [
            {
                "party_type": "logistics_provider",
                "party_id": "LOGISTICS_PROVIDER",
            }
        ]
        refund = freight_total
        action = "refund_freight"
    elif len(payments) >= 2 and payment_matches:
        issue = "valid_split_payment"
        parties = []
        refund = Decimal("0.00")
        action = "explain_valid_split_payment"
    elif delivered_within and payment_matches:
        issue = "unsupported_late_claim"
        parties = []
        refund = Decimal("0.00")
        action = "reject_late_refund"
    else:
        raise ValueError(f"{case['case_id']}: no policy rule matched")

    item_ids = [f'{order_id}:{row["order_item_id"]}' for row in items[:5]]
    seller_ids = sorted({row["seller_id"] for row in items})[:5]
    payment_ids = [
        f'{order_id}:{row["payment_sequential"]}' for row in payments[:5]
    ]
    evidence = [f"order:{order_id}"]
    evidence.extend(f"item:{item_id}" for item_id in item_ids)
    evidence.extend(f"payment:{payment_id}" for payment_id in payment_ids)
    evidence.extend(f"seller:{seller_id}" for seller_id in seller_ids)
    evidence = evidence[:9] + [f"policy:{ROOT_CAUSE[issue]}"]

    return {
        "assessment": {
            "primary_issue": issue,
            "case_status": "action_required" if refund > 0 else "no_action",
        },
        "affected_entities": {
            "order_ids": [order_id],
            "item_ids": item_ids,
            "seller_ids": seller_ids,
            "payment_ids": payment_ids,
        },
        "root_cause_analysis": {
            "ranked_causes": [{"cause_code": ROOT_CAUSE[issue], "rank": 1}],
            "responsible_parties": parties,
        },
        "evidence_ids": evidence,
        "financial_resolution": {
            "currency": "BRL",
            "item_total_brl": item_total,
            "freight_total_brl": freight_total,
            "payment_total_brl": payment_total,
            "recommended_refund_brl": money(refund),
        },
        "resolution_actions": [action],
    }


def validate_evidence(evidence_ids: list[str], refs: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for evidence_id in evidence_ids:
        parts = evidence_id.split(":")
        if parts[0] == "order" and len(parts) == 2:
            valid = parts[1] in refs["orders"]
        elif parts[0] == "item" and len(parts) == 3:
            valid = any(
                row["order_item_id"] == parts[2]
                for row in refs["items"].get(parts[1], [])
            )
        elif parts[0] == "payment" and len(parts) == 3:
            valid = any(
                row["payment_sequential"] == parts[2]
                for row in refs["payments"].get(parts[1], [])
            )
        elif parts[0] == "seller" and len(parts) == 2:
            valid = parts[1] in refs["sellers"]
        elif parts[0] == "policy" and len(parts) == 2:
            valid = parts[1] in ROOT_CAUSE.values()
        else:
            valid = False
        if not valid:
            errors.append(f"invalid_evidence:{evidence_id}")
    return errors


def validate_one(
    path: Path,
    case: dict[str, Any],
    refs: dict[str, Any],
) -> tuple[list[str], dict[str, bool]]:
    errors: list[str] = []
    components = {
        "assessment": True,
        "affected_entities": True,
        "root_cause": True,
        "evidence": True,
        "financial": True,
        "actions": True,
    }
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"invalid_json:{exc}"], {key: False for key in components}

    if set(data) != TOP_LEVEL_KEYS:
        errors.append("top_level_schema_mismatch")
    if data.get("case_id") != case["case_id"] or path.stem != case["case_id"]:
        errors.append("case_id_mismatch")
    if case.get("policy_version") != POLICY_VERSION:
        errors.append("input_policy_version_mismatch")

    try:
        expected = expected_for_case(case, refs)
        assessment = data["assessment"]
        if assessment.get("primary_issue") != expected["assessment"]["primary_issue"]:
            errors.append("assessment:primary_issue")
            components["assessment"] = False
        if assessment.get("case_status") != expected["assessment"]["case_status"]:
            errors.append("assessment:case_status")
            components["assessment"] = False
        confidence = assessment.get("confidence")
        if (
            isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or not math.isfinite(confidence)
            or not 0 <= confidence <= 1
        ):
            errors.append("assessment:confidence")
            components["assessment"] = False

        if data["affected_entities"] != expected["affected_entities"]:
            errors.append("affected_entities:mismatch")
            components["affected_entities"] = False
        if data["root_cause_analysis"] != expected["root_cause_analysis"]:
            errors.append("root_cause:mismatch")
            components["root_cause"] = False
        if data["evidence_ids"] != expected["evidence_ids"]:
            errors.append("evidence:mismatch")
            components["evidence"] = False
        evidence_errors = validate_evidence(data["evidence_ids"], refs)
        if evidence_errors:
            errors.extend(evidence_errors)
            components["evidence"] = False
        if len(data["evidence_ids"]) > 10 or len(data["evidence_ids"]) != len(
            set(data["evidence_ids"])
        ):
            errors.append("evidence:limit_or_duplicate")
            components["evidence"] = False

        financial = data["financial_resolution"]
        if financial.get("currency") != "BRL":
            errors.append("financial:currency")
            components["financial"] = False
        for field, expected_value in expected["financial_resolution"].items():
            if field == "currency":
                continue
            if money(financial.get(field)) != expected_value:
                errors.append(f"financial:{field}")
                components["financial"] = False
        if data["resolution_actions"] != expected["resolution_actions"]:
            errors.append("actions:mismatch")
            components["actions"] = False
    except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
        errors.append(f"hard_gate_schema_or_semantic_error:{exc}")
        components = {key: False for key in components}
    return errors, components


def main() -> None:
    refs = load_data()
    input_files = sorted((ROOT / "input").glob("EC_*.json"))
    cases = {
        path.name: json.loads(path.read_text(encoding="utf-8"))
        for path in input_files
    }
    output_files = sorted((ROOT / "output").glob("*.json"))
    output_names = {path.name for path in output_files}
    expected_names = set(cases)
    errors: dict[str, list[str]] = {}
    issue_counts: Counter[str] = Counter()
    component_passes: Counter[str] = Counter()

    for missing in sorted(expected_names - output_names):
        errors[missing] = ["missing_output"]
    for extra in sorted(output_names - expected_names):
        errors[extra] = ["unexpected_output"]

    for path in output_files:
        if path.name not in cases:
            continue
        case_errors, components = validate_one(path, cases[path.name], refs)
        if case_errors:
            errors[path.name] = case_errors
        try:
            issue_counts[
                json.loads(path.read_text(encoding="utf-8"))["assessment"][
                    "primary_issue"
                ]
            ] += 1
        except (KeyError, OSError, json.JSONDecodeError):
            pass
        component_passes.update(
            key for key, passed in components.items() if passed
        )

    validated_count = len(expected_names & output_names)
    summary = {
        "input_file_count": len(input_files),
        "output_file_count": len(output_files),
        "semantic_cases_passed": validated_count - sum(
            1 for name in expected_names if name in errors
        ),
        "issue_counts": dict(sorted(issue_counts.items())),
        "component_pass_counts": {
            key: component_passes[key]
            for key in (
                "assessment",
                "affected_entities",
                "root_cause",
                "evidence",
                "financial",
                "actions",
            )
        },
        "hard_gate_risk_count": len(errors),
        "error_count": sum(len(value) for value in errors.values()),
        "errors": errors,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if errors or len(input_files) != 50 or len(output_files) != 50:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
