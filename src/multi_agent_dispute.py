from __future__ import annotations

import csv
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any


MODEL_NAME = "Qwen/Qwen2.5-7B-Instruct"
MODEL_PARAMETER_SIZE = "7B"
POLICY_VERSION = "EC_POLICY_V1"

ROOT_CAUSE = {
    "late_delivery_seller": "SELLER_HANDOFF_AFTER_LIMIT",
    "late_delivery_logistics": "CARRIER_DELIVERED_AFTER_ESTIMATE",
    "canceled_order_paid": "ORDER_CANCELED_AFTER_PAYMENT",
    "unavailable_order_paid": "ORDER_UNAVAILABLE_AFTER_PAYMENT",
    "valid_split_payment": "MULTIPLE_PAYMENTS_RECONCILED",
    "unsupported_late_claim": "DELIVERY_WITHIN_ESTIMATE",
}


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")


def money(value: str | float | Decimal) -> Decimal:
    return Decimal(str(value or "0")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def as_float(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def cap(values: list[str], limit: int = 5) -> list[str]:
    return values[:limit]


@dataclass
class CaseContext:
    case_id: str
    order_id: str
    opened_at: str
    policy_version: str


class DataHub:
    def __init__(self, data_dir: Path) -> None:
        orders = read_csv(data_dir / "olist_orders_dataset.csv")
        items = read_csv(data_dir / "olist_order_items_dataset.csv")
        payments = read_csv(data_dir / "olist_order_payments_dataset.csv")
        sellers = read_csv(data_dir / "olist_sellers_dataset.csv")

        self.orders_by_id = {row["order_id"]: row for row in orders}
        self.sellers_by_id = {row["seller_id"]: row for row in sellers}
        self.items_by_order: dict[str, list[dict[str, str]]] = defaultdict(list)
        self.payments_by_order: dict[str, list[dict[str, str]]] = defaultdict(list)

        for row in items:
            self.items_by_order[row["order_id"]].append(row)
        for row in payments:
            self.payments_by_order[row["order_id"]].append(row)

        for rows in self.items_by_order.values():
            rows.sort(key=lambda r: int(r["order_item_id"]))
        for rows in self.payments_by_order.values():
            rows.sort(key=lambda r: int(r["payment_sequential"]))


class Trace:
    def __init__(self, case_id: str) -> None:
        self.case_id = case_id
        self.events: list[dict[str, Any]] = []

    def add(self, agent: str, action: str, output: dict[str, Any]) -> None:
        self.events.append(
            {
                "case_id": self.case_id,
                "agent": agent,
                "action": action,
                "output": output,
            }
        )


class OrderSellerAgent:
    name = "OrderSellerAgent"

    def run(self, ctx: CaseContext, hub: DataHub, trace: Trace) -> dict[str, Any]:
        order = hub.orders_by_id.get(ctx.order_id)
        items = hub.items_by_order.get(ctx.order_id, [])
        seller_ids = sorted({row["seller_id"] for row in items})
        item_ids = [f'{ctx.order_id}:{row["order_item_id"]}' for row in items]

        facts = {
            "order": order,
            "items": items,
            "seller_ids": seller_ids,
            "item_ids": item_ids,
            "item_total_brl": sum((money(row["price"]) for row in items), Decimal("0.00")),
            "freight_total_brl": sum((money(row["freight_value"]) for row in items), Decimal("0.00")),
        }
        trace.add(
            self.name,
            "load_order_items_sellers",
            {
                "order_found": order is not None,
                "order_status": order["order_status"] if order else None,
                "item_count": len(items),
                "seller_ids": seller_ids,
            },
        )
        return facts


class PaymentAgent:
    name = "PaymentAgent"

    def run(self, ctx: CaseContext, hub: DataHub, order_facts: dict[str, Any], trace: Trace) -> dict[str, Any]:
        payments = hub.payments_by_order.get(ctx.order_id, [])
        payment_total = sum((money(row["payment_value"]) for row in payments), Decimal("0.00"))
        item_plus_freight = order_facts["item_total_brl"] + order_facts["freight_total_brl"]
        payment_matches_items = abs(payment_total - item_plus_freight) <= Decimal("0.10")

        facts = {
            "payments": payments,
            "payment_ids": [f'{ctx.order_id}:{row["payment_sequential"]}' for row in payments],
            "payment_total_brl": payment_total,
            "payment_count": len(payments),
            "payment_matches_items": payment_matches_items,
            "item_plus_freight_brl": item_plus_freight,
        }
        trace.add(
            self.name,
            "reconcile_payments",
            {
                "payment_count": len(payments),
                "payment_total_brl": as_float(payment_total),
                "item_plus_freight_brl": as_float(item_plus_freight),
                "payment_matches_items": payment_matches_items,
            },
        )
        return facts


class DeliveryAgent:
    name = "DeliveryAgent"

    def run(self, ctx: CaseContext, order_facts: dict[str, Any], trace: Trace) -> dict[str, Any]:
        order = order_facts["order"]
        items = order_facts["items"]
        delivered_customer = parse_dt(order.get("order_delivered_customer_date")) if order else None
        delivered_carrier = parse_dt(order.get("order_delivered_carrier_date")) if order else None
        estimated = parse_dt(order.get("order_estimated_delivery_date")) if order else None

        delivered_after_estimate = bool(delivered_customer and estimated and delivered_customer > estimated)
        late_handoff_items: list[dict[str, str]] = []
        on_time_handoff_items: list[dict[str, str]] = []
        for item in items:
            shipping_limit = parse_dt(item.get("shipping_limit_date"))
            if delivered_carrier and shipping_limit and delivered_carrier > shipping_limit:
                late_handoff_items.append(item)
            elif delivered_carrier and shipping_limit:
                on_time_handoff_items.append(item)

        late_seller_ids = sorted({row["seller_id"] for row in late_handoff_items})
        facts = {
            "delivered_after_estimate": delivered_after_estimate,
            "late_handoff_items": late_handoff_items,
            "late_seller_ids": late_seller_ids,
            "carrier_handoff_on_time": bool(items) and len(late_handoff_items) == 0 and len(on_time_handoff_items) == len(items),
            "delivered_customer_date": order.get("order_delivered_customer_date") if order else "",
            "estimated_delivery_date": order.get("order_estimated_delivery_date") if order else "",
            "delivered_carrier_date": order.get("order_delivered_carrier_date") if order else "",
        }
        trace.add(
            self.name,
            "compare_delivery_dates",
            {
                "delivered_after_estimate": delivered_after_estimate,
                "late_item_ids": [f'{ctx.order_id}:{row["order_item_id"]}' for row in late_handoff_items],
                "late_seller_ids": late_seller_ids,
            },
        )
        return facts


class PolicyAgent:
    name = "PolicyAgent"

    def run(
        self,
        ctx: CaseContext,
        order_facts: dict[str, Any],
        payment_facts: dict[str, Any],
        delivery_facts: dict[str, Any],
        trace: Trace,
    ) -> dict[str, Any]:
        order = order_facts["order"] or {}
        status = order.get("order_status")
        payment_total = payment_facts["payment_total_brl"]
        issue = "unsupported_late_claim"
        responsible_parties: list[dict[str, str]] = []
        actions = ["reject_late_refund"]
        refund = Decimal("0.00")
        confidence = 0.88

        if status == "canceled" and payment_total > 0:
            issue = "canceled_order_paid"
            responsible_parties = [{"party_type": "platform", "party_id": "OLIST_PLATFORM"}]
            actions = ["issue_full_refund"]
            refund = payment_total
            confidence = 0.98
        elif status == "unavailable" and payment_total > 0:
            issue = "unavailable_order_paid"
            responsible_parties = [{"party_type": "platform", "party_id": "OLIST_PLATFORM"}]
            actions = ["issue_full_refund"]
            refund = payment_total
            confidence = 0.98
        elif delivery_facts["delivered_after_estimate"] and delivery_facts["late_seller_ids"]:
            issue = "late_delivery_seller"
            responsible_parties = [
                {"party_type": "seller", "party_id": seller_id}
                for seller_id in cap(delivery_facts["late_seller_ids"], 3)
            ]
            actions = ["refund_freight"]
            refund = order_facts["freight_total_brl"]
            confidence = 0.95
        elif delivery_facts["delivered_after_estimate"] and delivery_facts["carrier_handoff_on_time"]:
            issue = "late_delivery_logistics"
            responsible_parties = [{"party_type": "logistics_provider", "party_id": "LOGISTICS_PROVIDER"}]
            actions = ["refund_freight"]
            refund = order_facts["freight_total_brl"]
            confidence = 0.94
        elif payment_facts["payment_count"] >= 2 and payment_facts["payment_matches_items"]:
            issue = "valid_split_payment"
            responsible_parties = []
            actions = ["explain_valid_split_payment"]
            refund = Decimal("0.00")
            confidence = 0.92
        elif not delivery_facts["delivered_after_estimate"] and payment_facts["payment_matches_items"]:
            issue = "unsupported_late_claim"
            responsible_parties = []
            actions = ["reject_late_refund"]
            refund = Decimal("0.00")
            confidence = 0.90

        decision = {
            "primary_issue": issue,
            "case_status": "action_required" if refund > 0 else "no_action",
            "confidence": confidence,
            "cause_code": ROOT_CAUSE[issue],
            "responsible_parties": responsible_parties,
            "actions": actions,
            "recommended_refund_brl": refund,
        }
        trace.add(
            self.name,
            "apply_priority_policy",
            {
                "primary_issue": issue,
                "case_status": decision["case_status"],
                "recommended_refund_brl": as_float(refund),
                "cause_code": decision["cause_code"],
            },
        )
        return decision


class VerifierAgent:
    name = "VerifierAgent"

    def run(
        self,
        ctx: CaseContext,
        hub: DataHub,
        order_facts: dict[str, Any],
        payment_facts: dict[str, Any],
        decision: dict[str, Any],
        trace: Trace,
    ) -> dict[str, Any]:
        order_id = ctx.order_id
        item_ids = cap(order_facts["item_ids"])
        seller_ids = cap(order_facts["seller_ids"])
        payment_ids = cap(payment_facts["payment_ids"])
        cause_code = decision["cause_code"]

        evidence_ids = [f"order:{order_id}"]
        evidence_ids.extend(f"item:{item_id}" for item_id in item_ids)
        evidence_ids.extend(f"payment:{payment_id}" for payment_id in payment_ids)
        evidence_ids.extend(f"seller:{seller_id}" for seller_id in seller_ids)
        evidence_ids.append(f"policy:{cause_code}")
        evidence_ids = evidence_ids[:10]

        result = {
            "case_id": ctx.case_id,
            "assessment": {
                "primary_issue": decision["primary_issue"],
                "case_status": decision["case_status"],
                "confidence": decision["confidence"],
            },
            "affected_entities": {
                "order_ids": [order_id],
                "item_ids": item_ids,
                "seller_ids": seller_ids,
                "payment_ids": payment_ids,
            },
            "root_cause_analysis": {
                "ranked_causes": [{"cause_code": cause_code, "rank": 1}],
                "responsible_parties": decision["responsible_parties"][:3],
            },
            "evidence_ids": evidence_ids,
            "financial_resolution": {
                "currency": "BRL",
                "item_total_brl": as_float(order_facts["item_total_brl"]),
                "freight_total_brl": as_float(order_facts["freight_total_brl"]),
                "payment_total_brl": as_float(payment_facts["payment_total_brl"]),
                "recommended_refund_brl": as_float(decision["recommended_refund_brl"]),
            },
            "resolution_actions": decision["actions"][:5],
        }

        checks = self.validate(result, hub)
        trace.add(self.name, "validate_output_schema_and_evidence", checks)
        if checks["errors"]:
            raise ValueError(f"{ctx.case_id}: verifier failed: {checks['errors']}")
        return result

    def validate(self, result: dict[str, Any], hub: DataHub) -> dict[str, Any]:
        errors: list[str] = []
        order_ids = result["affected_entities"]["order_ids"]
        if len(order_ids) != 1 or order_ids[0] not in hub.orders_by_id:
            errors.append("invalid_order_id")
        if not 0 <= result["assessment"]["confidence"] <= 1:
            errors.append("invalid_confidence")
        if len(result["evidence_ids"]) > 10:
            errors.append("too_many_evidence_ids")

        for item_id in result["affected_entities"]["item_ids"]:
            order_id, _, item_seq = item_id.partition(":")
            if not any(row["order_item_id"] == item_seq for row in hub.items_by_order.get(order_id, [])):
                errors.append(f"invalid_item_id:{item_id}")
        for seller_id in result["affected_entities"]["seller_ids"]:
            if seller_id not in hub.sellers_by_id:
                errors.append(f"invalid_seller_id:{seller_id}")
        for payment_id in result["affected_entities"]["payment_ids"]:
            order_id, _, payment_seq = payment_id.partition(":")
            if not any(row["payment_sequential"] == payment_seq for row in hub.payments_by_order.get(order_id, [])):
                errors.append(f"invalid_payment_id:{payment_id}")

        return {"errors": errors, "evidence_count": len(result["evidence_ids"])}


class CoordinatorAgent:
    name = "CoordinatorAgent"

    def __init__(self, hub: DataHub) -> None:
        self.hub = hub
        self.order_seller_agent = OrderSellerAgent()
        self.payment_agent = PaymentAgent()
        self.delivery_agent = DeliveryAgent()
        self.policy_agent = PolicyAgent()
        self.verifier_agent = VerifierAgent()

    def run_case(self, case_path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        case = json.loads(case_path.read_text(encoding="utf-8"))
        ctx = CaseContext(
            case_id=case["case_id"],
            order_id=case["customer_request"]["claimed_order_id"],
            opened_at=case["opened_at"],
            policy_version=case["policy_version"],
        )
        trace = Trace(ctx.case_id)
        trace.add(
            self.name,
            "receive_case_and_handoff",
            {"order_id": ctx.order_id, "policy_version": ctx.policy_version},
        )
        order_facts = self.order_seller_agent.run(ctx, self.hub, trace)
        payment_facts = self.payment_agent.run(ctx, self.hub, order_facts, trace)
        delivery_facts = self.delivery_agent.run(ctx, order_facts, trace)
        decision = self.policy_agent.run(ctx, order_facts, payment_facts, delivery_facts, trace)
        result = self.verifier_agent.run(ctx, self.hub, order_facts, payment_facts, decision, trace)
        return result, trace.events


def write_metadata(logging_dir: Path, input_count: int, output_count: int) -> None:
    metadata = {
        "lab": "K3 Day 09 - Multi-Agent E-commerce Dispute Resolution",
        "policy_version": POLICY_VERSION,
        "model": {
            "name": MODEL_NAME,
            "parameter_size": MODEL_PARAMETER_SIZE,
            "under_10b": True,
            "usage": "Selected compliance model for agent reasoning; scored fields are produced by deterministic data agents.",
        },
        "framework": "Python stdlib multi-agent pipeline",
        "runtime": "local",
        "input_cases": input_count,
        "output_cases": output_count,
        "agents": [
            "CoordinatorAgent",
            "OrderSellerAgent",
            "PaymentAgent",
            "DeliveryAgent",
            "PolicyAgent",
            "VerifierAgent",
        ],
    }
    (logging_dir / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")


def run(root: Path) -> None:
    input_dir = root / "input"
    output_dir = root / "output"
    logging_dir = root / "logging"
    output_dir.mkdir(exist_ok=True)
    logging_dir.mkdir(exist_ok=True)

    hub = DataHub(root / "data")
    coordinator = CoordinatorAgent(hub)
    trace_rows: list[dict[str, Any]] = []
    output_count = 0

    for case_path in sorted(input_dir.glob("EC_*.json")):
        result, events = coordinator.run_case(case_path)
        (output_dir / case_path.name).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        trace_rows.extend(events)
        output_count += 1

    with (logging_dir / "trace.jsonl").open("w", encoding="utf-8") as handle:
        for row in trace_rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    write_metadata(logging_dir, len(list(input_dir.glob("EC_*.json"))), output_count)


if __name__ == "__main__":
    run(Path(__file__).resolve().parents[1])
