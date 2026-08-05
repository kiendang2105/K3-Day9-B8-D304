"""Domain agents and the EC_POLICY_V1 decision agent."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .config import PAYMENT_TOLERANCE_BRL, ROOT_CAUSE_BY_ISSUE
from .model_client import AgentModelClient
from .repository import CaseInput, OlistRepository, money, parse_timestamp
from .tracing import TraceWriter


def decimal_total(values) -> Decimal:
    return money(sum(values, start=Decimal("0.00")))


class OrderSellerAgent:
    name = "order_seller_agent"

    def __init__(
        self,
        repository: OlistRepository,
        trace: TraceWriter,
        model: AgentModelClient,
    ) -> None:
        self.repository = repository
        self.trace = trace
        self.model = model

    def analyze(self, case: CaseInput) -> dict[str, Any]:
        order = self.repository.get_order(case.order_id)
        items = self.repository.get_items(case.order_id)
        carrier_at = parse_timestamp(order["order_delivered_carrier_date"])
        violating_items = [
            item
            for item in items
            if carrier_at is not None
            and item["shipping_limit_date"] is not None
            and carrier_at > item["shipping_limit_date"]
        ]
        result = {
            "order": order,
            "items": items,
            "carrier_at": carrier_at,
            "item_total": decimal_total(item["price"] for item in items),
            "freight_total": decimal_total(item["freight_value"] for item in items),
            "seller_ids": list(dict.fromkeys(item["seller_id"] for item in items)),
            "violating_item_ids": [item["order_item_id"] for item in violating_items],
            "violating_seller_ids": list(
                dict.fromkeys(item["seller_id"] for item in violating_items)
            ),
        }
        result["ai_assessment"] = self.model.complete(
            agent=self.name,
            case_id=case.case_id,
            task="assess_order_seller",
            payload={
                "order_status": order["order_status"],
                "carrier_at": carrier_at,
                "items": [
                    {
                        "order_item_id": item["order_item_id"],
                        "seller_id": item["seller_id"],
                        "shipping_limit_date": item["shipping_limit_date"],
                        "handoff_after_limit": item["order_item_id"]
                        in result["violating_item_ids"],
                    }
                    for item in items
                ],
            },
        )
        self.trace.emit(
            event="analysis_completed",
            agent=self.name,
            case_id=case.case_id,
            payload={
                "order_status": order["order_status"],
                "item_count": len(items),
                "seller_ids": result["seller_ids"],
                "violating_item_ids": result["violating_item_ids"],
            },
        )
        return result


class PaymentAgent:
    name = "payment_agent"

    def __init__(
        self,
        repository: OlistRepository,
        trace: TraceWriter,
        model: AgentModelClient,
    ) -> None:
        self.repository = repository
        self.trace = trace
        self.model = model

    def analyze(
        self, case: CaseInput, item_total: Decimal, freight_total: Decimal
    ) -> dict[str, Any]:
        payments = self.repository.get_payments(case.order_id)
        payment_total = decimal_total(row["payment_value"] for row in payments)
        expected_total = money(item_total + freight_total)
        difference = money(abs(payment_total - expected_total))
        result = {
            "payments": payments,
            "payment_total": payment_total,
            "expected_total": expected_total,
            "difference": difference,
            "is_reconciled": difference <= Decimal(PAYMENT_TOLERANCE_BRL),
            "is_split": len(payments) >= 2,
        }
        result["ai_assessment"] = self.model.complete(
            agent=self.name,
            case_id=case.case_id,
            task="assess_payment",
            payload={
                "payment_rows": len(payments),
                "payment_total_brl": payment_total,
                "item_plus_freight_brl": expected_total,
                "difference_brl": difference,
                "tolerance_brl": PAYMENT_TOLERANCE_BRL,
                "is_split": result["is_split"],
                "is_reconciled": result["is_reconciled"],
            },
        )
        self.trace.emit(
            event="analysis_completed",
            agent=self.name,
            case_id=case.case_id,
            payload={
                "payment_rows": len(payments),
                "payment_total_brl": float(payment_total),
                "expected_total_brl": float(expected_total),
                "difference_brl": float(difference),
                "is_reconciled": result["is_reconciled"],
            },
        )
        return result


class DeliveryAgent:
    name = "delivery_agent"

    def __init__(self, trace: TraceWriter, model: AgentModelClient) -> None:
        self.trace = trace
        self.model = model

    def analyze(self, case: CaseInput, order: dict[str, str]) -> dict[str, Any]:
        delivered_at = parse_timestamp(order["order_delivered_customer_date"])
        estimated_at = parse_timestamp(order["order_estimated_delivery_date"])
        is_late = (
            delivered_at is not None
            and estimated_at is not None
            and delivered_at > estimated_at
        )
        is_within_estimate = (
            delivered_at is not None
            and estimated_at is not None
            and delivered_at <= estimated_at
        )
        result = {
            "delivered_at": delivered_at,
            "estimated_at": estimated_at,
            "is_late": is_late,
            "is_within_estimate": is_within_estimate,
        }
        result["ai_assessment"] = self.model.complete(
            agent=self.name,
            case_id=case.case_id,
            task="assess_delivery",
            payload={
                "delivered_at": delivered_at,
                "estimated_at": estimated_at,
                "is_late": is_late,
                "is_within_estimate": is_within_estimate,
            },
        )
        self.trace.emit(
            event="analysis_completed",
            agent=self.name,
            case_id=case.case_id,
            payload={
                "delivered_at": delivered_at.isoformat() if delivered_at else None,
                "estimated_at": estimated_at.isoformat() if estimated_at else None,
                "is_late": is_late,
                "is_within_estimate": is_within_estimate,
            },
        )
        return result


class PolicyAgent:
    name = "policy_agent"

    def __init__(self, trace: TraceWriter, model: AgentModelClient) -> None:
        self.trace = trace
        self.model = model

    @staticmethod
    def _normalize_ai_issue(value: Any) -> str:
        normalized = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
        aliases = {
            "canceled_paid": "canceled_order_paid",
            "cancelled_paid": "canceled_order_paid",
            "cancelled_order_paid": "canceled_order_paid",
            "unavailable_paid": "unavailable_order_paid",
            "late_seller": "late_delivery_seller",
            "seller_late": "late_delivery_seller",
            "late_logistics": "late_delivery_logistics",
            "logistics_late": "late_delivery_logistics",
            "valid_split": "valid_split_payment",
            "split_payment": "valid_split_payment",
            "unsupported_late": "unsupported_late_claim",
        }
        return aliases.get(normalized, normalized)

    def analyze(
        self,
        case: CaseInput,
        order_finding: dict[str, Any],
        payment_finding: dict[str, Any],
        delivery_finding: dict[str, Any],
    ) -> dict[str, Any]:
        status = order_finding["order"]["order_status"]
        paid = payment_finding["payment_total"] > Decimal("0.00")

        if status == "canceled" and paid:
            issue = "canceled_order_paid"
            parties = [{"party_type": "platform", "party_id": "OLIST_PLATFORM"}]
            refund = payment_finding["payment_total"]
            action = "issue_full_refund"
            confidence = 0.99
        elif status == "unavailable" and paid:
            issue = "unavailable_order_paid"
            parties = [{"party_type": "platform", "party_id": "OLIST_PLATFORM"}]
            refund = payment_finding["payment_total"]
            action = "issue_full_refund"
            confidence = 0.99
        elif delivery_finding["is_late"] and order_finding["violating_seller_ids"]:
            issue = "late_delivery_seller"
            parties = [
                {"party_type": "seller", "party_id": seller_id}
                for seller_id in order_finding["violating_seller_ids"][:3]
            ]
            refund = order_finding["freight_total"]
            action = "refund_freight"
            confidence = 0.98
        elif delivery_finding["is_late"] and not order_finding["violating_seller_ids"]:
            issue = "late_delivery_logistics"
            parties = [
                {
                    "party_type": "logistics_provider",
                    "party_id": "LOGISTICS_PROVIDER",
                }
            ]
            refund = order_finding["freight_total"]
            action = "refund_freight"
            confidence = 0.98
        elif payment_finding["is_split"] and payment_finding["is_reconciled"]:
            issue = "valid_split_payment"
            parties = []
            refund = Decimal("0.00")
            action = "explain_valid_split_payment"
            confidence = 0.99
        elif delivery_finding["is_within_estimate"] and payment_finding["is_reconciled"]:
            issue = "unsupported_late_claim"
            parties = []
            refund = Decimal("0.00")
            action = "reject_late_refund"
            confidence = 0.97
        else:
            raise ValueError(
                f"{case.case_id}: no EC_POLICY_V1 rule matched order {case.order_id}"
            )

        result = {
            "primary_issue": issue,
            "case_status": (
                "no_action"
                if issue in {"valid_split_payment", "unsupported_late_claim"}
                else "action_required"
            ),
            "confidence": confidence,
            "root_cause": ROOT_CAUSE_BY_ISSUE[issue],
            "responsible_parties": parties,
            "recommended_refund": money(refund),
            "action": action,
        }
        ai_decision = self.model.complete(
            agent=self.name,
            case_id=case.case_id,
            task="apply_policy",
            payload={
                "order_status": status,
                "paid": paid,
                "payment_total_brl": payment_finding["payment_total"],
                "is_late": delivery_finding["is_late"],
                "is_within_estimate": delivery_finding["is_within_estimate"],
                "violating_seller_ids": order_finding["violating_seller_ids"],
                "is_split": payment_finding["is_split"],
                "is_reconciled": payment_finding["is_reconciled"],
                "allowed_primary_issues": [
                    "canceled_order_paid",
                    "unavailable_order_paid",
                    "late_delivery_seller",
                    "late_delivery_logistics",
                    "valid_split_payment",
                    "unsupported_late_claim",
                ],
            },
        )
        normalized_ai_issue = self._normalize_ai_issue(
            ai_decision.get("primary_issue")
        )
        if normalized_ai_issue != issue:
            self.trace.emit(
                event="model_guardrail_override",
                agent=self.name,
                case_id=case.case_id,
                payload={
                    "model_primary_issue": ai_decision.get("primary_issue"),
                    "verified_primary_issue": issue,
                    "reason": "EC_POLICY_V1 deterministic priority check",
                },
            )
        ai_decision["normalized_primary_issue"] = normalized_ai_issue
        ai_decision["guardrail_override"] = normalized_ai_issue != issue
        result["ai_decision"] = ai_decision
        self.trace.emit(
            event="decision_completed",
            agent=self.name,
            case_id=case.case_id,
            payload={
                "primary_issue": issue,
                "root_cause": result["root_cause"],
                "responsible_parties": parties,
                "recommended_refund_brl": float(result["recommended_refund"]),
                "action": action,
            },
        )
        return result

