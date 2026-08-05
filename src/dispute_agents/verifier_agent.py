from __future__ import annotations

from decimal import Decimal
from typing import Any

from .config import POLICY_VERSION
from .data_hub import DataHub
from .models import (
    CaseContext,
    DeliveryFacts,
    LLMReview,
    OrderFacts,
    PaymentFacts,
    PolicyDecision,
)
from .trace import Trace
from .utils import as_float, cap, money


class VerifierAgent:
    name = "VerifierAgent"

    def run(
        self,
        ctx: CaseContext,
        hub: DataHub,
        order_facts: OrderFacts,
        payment_facts: PaymentFacts,
        delivery_facts: DeliveryFacts,
        decision: PolicyDecision,
        llm_review: LLMReview,
        trace: Trace,
    ) -> dict[str, Any]:
        result = self._build_result(ctx, order_facts, payment_facts, decision)
        errors = self._validate_semantics(
            ctx,
            hub,
            order_facts,
            payment_facts,
            delivery_facts,
            decision,
            result,
        )
        trace.add(
            self.name,
            "independent_semantic_and_schema_validation",
            {
                "errors": errors,
                "evidence_count": len(result["evidence_ids"]),
                "llm_review_status": llm_review.status,
                "llm_review_agrees": llm_review.agrees,
                "deterministic_verdict": "approved" if not errors else "rejected",
            },
            handoff_from="PolicyAgent+LLMReviewAgent",
        )
        if errors:
            raise ValueError(f"{ctx.case_id}: verifier failed: {errors}")
        return result

    def _build_result(
        self,
        ctx: CaseContext,
        order_facts: OrderFacts,
        payment_facts: PaymentFacts,
        decision: PolicyDecision,
    ) -> dict[str, Any]:
        item_ids = cap(order_facts.item_ids)
        seller_ids = cap(order_facts.seller_ids)
        payment_ids = cap(payment_facts.payment_ids)
        evidence = [f"order:{ctx.order_id}"]
        evidence.extend(f"item:{item_id}" for item_id in item_ids)
        evidence.extend(f"payment:{payment_id}" for payment_id in payment_ids)
        evidence.extend(f"seller:{seller_id}" for seller_id in seller_ids)
        policy_evidence = f"policy:{decision.cause_code}"
        evidence = evidence[:9]
        evidence.append(policy_evidence)

        return {
            "case_id": ctx.case_id,
            "assessment": {
                "primary_issue": decision.primary_issue,
                "case_status": decision.case_status,
                "confidence": decision.confidence,
            },
            "affected_entities": {
                "order_ids": [ctx.order_id],
                "item_ids": item_ids,
                "seller_ids": seller_ids,
                "payment_ids": payment_ids,
            },
            "root_cause_analysis": {
                "ranked_causes": [{"cause_code": decision.cause_code, "rank": 1}],
                "responsible_parties": list(decision.responsible_parties[:3]),
            },
            "evidence_ids": evidence,
            "financial_resolution": {
                "currency": "BRL",
                "item_total_brl": as_float(order_facts.item_total_brl),
                "freight_total_brl": as_float(order_facts.freight_total_brl),
                "payment_total_brl": as_float(payment_facts.payment_total_brl),
                "recommended_refund_brl": as_float(
                    decision.recommended_refund_brl
                ),
            },
            "resolution_actions": list(decision.actions[:5]),
        }

    def _validate_semantics(
        self,
        ctx: CaseContext,
        hub: DataHub,
        order_facts: OrderFacts,
        payment_facts: PaymentFacts,
        delivery_facts: DeliveryFacts,
        decision: PolicyDecision,
        result: dict[str, Any],
    ) -> list[str]:
        errors: list[str] = []
        expected = self._independent_policy_result(
            order_facts, payment_facts, delivery_facts
        )
        actual_semantics = {
            "primary_issue": decision.primary_issue,
            "cause_code": decision.cause_code,
            "responsible_parties": list(decision.responsible_parties),
            "action": decision.actions[0],
            "refund": money(decision.recommended_refund_brl),
        }
        if actual_semantics != expected:
            errors.append("policy_decision_mismatch")
        if ctx.policy_version != POLICY_VERSION:
            errors.append("unsupported_policy_version")
        if result["case_id"] != ctx.case_id:
            errors.append("case_id_mismatch")
        expected_assessment = {
            "primary_issue": expected["primary_issue"],
            "case_status": "action_required" if expected["refund"] > 0 else "no_action",
            "confidence": decision.confidence,
        }
        if result["assessment"] != expected_assessment:
            errors.append("assessment_mismatch")
        expected_root_cause = {
            "ranked_causes": [{"cause_code": expected["cause_code"], "rank": 1}],
            "responsible_parties": expected["responsible_parties"],
        }
        if result["root_cause_analysis"] != expected_root_cause:
            errors.append("root_cause_analysis_mismatch")
        if result["resolution_actions"] != [expected["action"]]:
            errors.append("resolution_actions_mismatch")
        if result["affected_entities"]["order_ids"] != [ctx.order_id]:
            errors.append("order_entity_mismatch")
        if result["affected_entities"]["item_ids"] != cap(order_facts.item_ids):
            errors.append("item_entities_mismatch")
        if result["affected_entities"]["seller_ids"] != cap(order_facts.seller_ids):
            errors.append("seller_entities_mismatch")
        if result["affected_entities"]["payment_ids"] != cap(payment_facts.payment_ids):
            errors.append("payment_entities_mismatch")
        if not 0 <= result["assessment"]["confidence"] <= 1:
            errors.append("confidence_out_of_range")
        if len(result["evidence_ids"]) > 10:
            errors.append("too_many_evidence_ids")
        if len(result["evidence_ids"]) != len(set(result["evidence_ids"])):
            errors.append("duplicate_evidence_ids")
        errors.extend(
            self._validate_evidence(
                result["evidence_ids"],
                hub,
                decision,
                ctx.order_id,
            )
        )

        financial = result["financial_resolution"]
        expected_money = {
            "item_total_brl": order_facts.item_total_brl,
            "freight_total_brl": order_facts.freight_total_brl,
            "payment_total_brl": payment_facts.payment_total_brl,
            "recommended_refund_brl": decision.recommended_refund_brl,
        }
        for field, expected_value in expected_money.items():
            if money(financial[field]) != money(expected_value):
                errors.append(f"financial_mismatch:{field}")
        if financial["currency"] != "BRL":
            errors.append("invalid_currency")
        return errors

    @staticmethod
    def _independent_policy_result(
        order_facts: OrderFacts,
        payment_facts: PaymentFacts,
        delivery_facts: DeliveryFacts,
    ) -> dict[str, Any]:
        status = order_facts.order["order_status"]
        if status == "canceled" and payment_facts.payment_total_brl > 0:
            return {
                "primary_issue": "canceled_order_paid",
                "cause_code": "ORDER_CANCELED_AFTER_PAYMENT",
                "responsible_parties": [
                    {"party_type": "platform", "party_id": "OLIST_PLATFORM"}
                ],
                "action": "issue_full_refund",
                "refund": money(payment_facts.payment_total_brl),
            }
        if status == "unavailable" and payment_facts.payment_total_brl > 0:
            return {
                "primary_issue": "unavailable_order_paid",
                "cause_code": "ORDER_UNAVAILABLE_AFTER_PAYMENT",
                "responsible_parties": [
                    {"party_type": "platform", "party_id": "OLIST_PLATFORM"}
                ],
                "action": "issue_full_refund",
                "refund": money(payment_facts.payment_total_brl),
            }
        if delivery_facts.delivered_after_estimate and delivery_facts.late_seller_ids:
            return {
                "primary_issue": "late_delivery_seller",
                "cause_code": "SELLER_HANDOFF_AFTER_LIMIT",
                "responsible_parties": [
                    {"party_type": "seller", "party_id": seller_id}
                    for seller_id in delivery_facts.late_seller_ids[:3]
                ],
                "action": "refund_freight",
                "refund": money(order_facts.freight_total_brl),
            }
        if delivery_facts.delivered_after_estimate and delivery_facts.carrier_handoff_on_time:
            return {
                "primary_issue": "late_delivery_logistics",
                "cause_code": "CARRIER_DELIVERED_AFTER_ESTIMATE",
                "responsible_parties": [
                    {
                        "party_type": "logistics_provider",
                        "party_id": "LOGISTICS_PROVIDER",
                    }
                ],
                "action": "refund_freight",
                "refund": money(order_facts.freight_total_brl),
            }
        if payment_facts.payment_count >= 2 and payment_facts.payment_matches_items:
            return {
                "primary_issue": "valid_split_payment",
                "cause_code": "MULTIPLE_PAYMENTS_RECONCILED",
                "responsible_parties": [],
                "action": "explain_valid_split_payment",
                "refund": Decimal("0.00"),
            }
        if delivery_facts.delivered_within_estimate and payment_facts.payment_matches_items:
            return {
                "primary_issue": "unsupported_late_claim",
                "cause_code": "DELIVERY_WITHIN_ESTIMATE",
                "responsible_parties": [],
                "action": "reject_late_refund",
                "refund": Decimal("0.00"),
            }
        raise ValueError("verifier found no matching EC_POLICY_V1 rule")

    @staticmethod
    def _validate_evidence(
        evidence_ids: list[str],
        hub: DataHub,
        decision: PolicyDecision,
        expected_order_id: str,
    ) -> list[str]:
        errors: list[str] = []
        expected_policy = f"policy:{decision.cause_code}"
        if expected_policy not in evidence_ids:
            errors.append("missing_policy_evidence")
        for evidence_id in evidence_ids:
            parts = evidence_id.split(":")
            kind = parts[0]
            if kind == "order" and len(parts) == 2:
                if parts[1] != expected_order_id or parts[1] not in hub.orders_by_id:
                    errors.append(f"invalid_evidence:{evidence_id}")
            elif kind == "item" and len(parts) == 3:
                if parts[1] != expected_order_id or not any(
                    row["order_item_id"] == parts[2]
                    for row in hub.items_by_order.get(parts[1], [])
                ):
                    errors.append(f"invalid_evidence:{evidence_id}")
            elif kind == "payment" and len(parts) == 3:
                if parts[1] != expected_order_id or not any(
                    row["payment_sequential"] == parts[2]
                    for row in hub.payments_by_order.get(parts[1], [])
                ):
                    errors.append(f"invalid_evidence:{evidence_id}")
            elif kind == "seller" and len(parts) == 2:
                order_sellers = {
                    row["seller_id"]
                    for row in hub.items_by_order.get(expected_order_id, [])
                }
                if parts[1] not in order_sellers or parts[1] not in hub.sellers_by_id:
                    errors.append(f"invalid_evidence:{evidence_id}")
            elif kind == "policy" and len(parts) == 2:
                if evidence_id != expected_policy:
                    errors.append(f"invalid_evidence:{evidence_id}")
            else:
                errors.append(f"invalid_evidence:{evidence_id}")
        return errors
