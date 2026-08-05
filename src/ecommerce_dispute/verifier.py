"""Independent structural, referential, financial and policy-output checks."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .config import ROOT_CAUSE_BY_ISSUE
from .model_client import AgentModelClient
from .repository import CaseInput, money
from .tracing import TraceWriter


REQUIRED_TOP_LEVEL_KEYS = {
    "case_id",
    "assessment",
    "affected_entities",
    "root_cause_analysis",
    "evidence_ids",
    "financial_resolution",
    "resolution_actions",
}

VALID_ISSUES = set(ROOT_CAUSE_BY_ISSUE)
VALID_CASE_STATUSES = {"action_required", "no_action"}
VALID_ACTIONS = {
    "issue_full_refund",
    "refund_freight",
    "explain_valid_split_payment",
    "reject_late_refund",
}

EXPECTED_NESTED_KEYS = {
    "assessment": {"primary_issue", "case_status", "confidence"},
    "affected_entities": {"order_ids", "item_ids", "seller_ids", "payment_ids"},
    "root_cause_analysis": {"ranked_causes", "responsible_parties"},
    "financial_resolution": {
        "currency",
        "item_total_brl",
        "freight_total_brl",
        "payment_total_brl",
        "recommended_refund_brl",
    },
}


class VerifierAgent:
    name = "verifier_agent"

    def __init__(self, trace: TraceWriter, model: AgentModelClient) -> None:
        self.trace = trace
        self.model = model

    @staticmethod
    def _expected_policy(
        order_finding: dict[str, Any],
        payment_finding: dict[str, Any],
        delivery_finding: dict[str, Any],
    ) -> dict[str, Any]:
        """Derive expected resolution independently of PolicyAgent."""
        status = order_finding["order"]["order_status"]
        paid = payment_finding["payment_total"] > Decimal("0.00")
        if status == "canceled" and paid:
            issue = "canceled_order_paid"
            parties = [{"party_type": "platform", "party_id": "OLIST_PLATFORM"}]
            refund = payment_finding["payment_total"]
            action = "issue_full_refund"
        elif status == "unavailable" and paid:
            issue = "unavailable_order_paid"
            parties = [{"party_type": "platform", "party_id": "OLIST_PLATFORM"}]
            refund = payment_finding["payment_total"]
            action = "issue_full_refund"
        elif delivery_finding["is_late"] and order_finding["violating_seller_ids"]:
            issue = "late_delivery_seller"
            parties = [
                {"party_type": "seller", "party_id": seller_id}
                for seller_id in order_finding["violating_seller_ids"][:3]
            ]
            refund = order_finding["freight_total"]
            action = "refund_freight"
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
        elif payment_finding["is_split"] and payment_finding["is_reconciled"]:
            issue = "valid_split_payment"
            parties = []
            refund = Decimal("0.00")
            action = "explain_valid_split_payment"
        elif delivery_finding["is_within_estimate"] and payment_finding[
            "is_reconciled"
        ]:
            issue = "unsupported_late_claim"
            parties = []
            refund = Decimal("0.00")
            action = "reject_late_refund"
        else:
            raise ValueError("No EC_POLICY_V1 rule matches source facts")
        return {
            "primary_issue": issue,
            "case_status": (
                "no_action"
                if issue in {"valid_split_payment", "unsupported_late_claim"}
                else "action_required"
            ),
            "responsible_parties": parties,
            "recommended_refund": money(refund),
            "action": action,
        }

    @staticmethod
    def validate(
        output: dict[str, Any],
        case: CaseInput,
        order_finding: dict[str, Any],
        payment_finding: dict[str, Any],
        delivery_finding: dict[str, Any],
    ) -> None:
        errors: list[str] = []
        expected_policy = VerifierAgent._expected_policy(
            order_finding, payment_finding, delivery_finding
        )
        if set(output) != REQUIRED_TOP_LEVEL_KEYS:
            errors.append("top-level keys do not exactly match the output contract")
        if output.get("case_id") != case.case_id:
            errors.append("case_id does not match input")

        for section, expected_keys in EXPECTED_NESTED_KEYS.items():
            value = output.get(section)
            if not isinstance(value, dict) or set(value) != expected_keys:
                errors.append(f"{section} keys do not exactly match the contract")

        assessment = output.get("assessment", {})
        issue = assessment.get("primary_issue")
        if issue not in VALID_ISSUES:
            errors.append(f"invalid primary_issue: {issue}")
        if issue != expected_policy["primary_issue"]:
            errors.append("primary_issue violates EC_POLICY_V1 priority")
        if assessment.get("case_status") not in VALID_CASE_STATUSES:
            errors.append("invalid case_status")
        elif assessment.get("case_status") != expected_policy["case_status"]:
            errors.append("case_status does not match the expected refund outcome")
        confidence = assessment.get("confidence")
        if not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
            errors.append("confidence must be numeric and in [0, 1]")

        entities = output.get("affected_entities", {})
        expected_order_ids = [case.order_id]
        expected_item_ids = [
            f"{case.order_id}:{item['order_item_id']}"
            for item in order_finding["items"][:5]
        ]
        expected_seller_ids = order_finding["seller_ids"][:5]
        expected_payment_ids = [
            f"{case.order_id}:{row['payment_sequential']}"
            for row in payment_finding["payments"][:5]
        ]
        expected_entities = {
            "order_ids": expected_order_ids,
            "item_ids": expected_item_ids,
            "seller_ids": expected_seller_ids,
            "payment_ids": expected_payment_ids,
        }
        if entities != expected_entities:
            errors.append("affected_entities do not match source rows")
        if any(not isinstance(entities.get(name), list) for name in expected_entities):
            errors.append("every affected entity set must be a list")
        if any(len(value) > 5 for value in entities.values() if isinstance(value, list)):
            errors.append("an entity set exceeds the limit of 5")

        financial = output.get("financial_resolution", {})
        expected_money = {
            "item_total_brl": order_finding["item_total"],
            "freight_total_brl": order_finding["freight_total"],
            "payment_total_brl": payment_finding["payment_total"],
        }
        if financial.get("currency") != "BRL":
            errors.append("currency must be BRL")
        for field, expected in expected_money.items():
            try:
                actual = money(financial.get(field))
            except Exception:
                errors.append(f"{field} is not a valid amount")
            else:
                if actual != expected:
                    errors.append(f"{field} does not match CSV total")

        causes = output.get("root_cause_analysis", {}).get("ranked_causes", [])
        if not isinstance(causes, list):
            errors.append("ranked_causes must be a list")
            causes = []
        if len(causes) < 1 or len(causes) > 3:
            errors.append("ranked_causes count must be in [1, 3]")
        elif issue in ROOT_CAUSE_BY_ISSUE and causes[0] != {
            "cause_code": ROOT_CAUSE_BY_ISSUE[issue],
            "rank": 1,
        }:
            errors.append("rank 1 root cause does not match primary issue")
        if any(not isinstance(cause, dict) or set(cause) != {"cause_code", "rank"} for cause in causes):
            errors.append("each ranked cause must contain only cause_code and rank")

        parties = output.get("root_cause_analysis", {}).get(
            "responsible_parties", []
        )
        if not isinstance(parties, list):
            errors.append("responsible_parties must be a list")
            parties = []
        if len(parties) > 3:
            errors.append("responsible_parties exceeds the limit of 3")
        if any(not isinstance(party, dict) or set(party) != {"party_type", "party_id"} for party in parties):
            errors.append("each responsible party must contain only party_type and party_id")
        if parties != expected_policy["responsible_parties"]:
            errors.append("responsible_parties do not match source facts and policy")
        try:
            refund = money(financial.get("recommended_refund_brl"))
        except Exception:
            errors.append("recommended_refund_brl is not a valid amount")
        else:
            if refund != expected_policy["recommended_refund"]:
                errors.append("recommended refund does not match source facts and policy")
        if output.get("resolution_actions") != [expected_policy["action"]]:
            errors.append("resolution action does not match source facts and policy")

        actions = output.get("resolution_actions", [])
        if not isinstance(actions, list):
            errors.append("resolution_actions must be a list")
            actions = []
        if len(actions) > 5 or any(action not in VALID_ACTIONS for action in actions):
            errors.append("resolution_actions is invalid")

        evidence = output.get("evidence_ids", [])
        if not isinstance(evidence, list) or any(not isinstance(item, str) for item in evidence):
            errors.append("evidence_ids must be a list of strings")
            evidence = []
        if len(evidence) > 10 or len(evidence) != len(set(evidence)):
            errors.append("evidence_ids must be unique and contain at most 10 IDs")
        valid_evidence = {
            f"order:{case.order_id}",
            *(
                f"item:{case.order_id}:{item['order_item_id']}"
                for item in order_finding["items"]
            ),
            *(
                f"payment:{case.order_id}:{row['payment_sequential']}"
                for row in payment_finding["payments"]
            ),
            *(f"seller:{seller_id}" for seller_id in order_finding["seller_ids"]),
            f"policy:{ROOT_CAUSE_BY_ISSUE[issue]}" if issue in VALID_ISSUES else "",
        }
        invalid_evidence = sorted(set(evidence) - valid_evidence)
        if invalid_evidence:
            errors.append(f"invalid evidence IDs: {invalid_evidence}")
        expected_policy_evidence = (
            f"policy:{ROOT_CAUSE_BY_ISSUE[issue]}" if issue in VALID_ISSUES else None
        )
        if expected_policy_evidence not in evidence:
            errors.append("policy evidence for the selected issue is missing")
        required_evidence = {
            f"order:{case.order_id}",
            *(f"item:{item_id}" for item_id in entities.get("item_ids", [])),
            *(f"payment:{payment_id}" for payment_id in entities.get("payment_ids", [])),
            *(f"seller:{seller_id}" for seller_id in entities.get("seller_ids", [])),
        }
        missing_evidence = sorted(required_evidence - set(evidence))
        if missing_evidence:
            errors.append(f"affected entities missing evidence IDs: {missing_evidence}")

        if errors:
            raise ValueError(f"{case.case_id}: " + "; ".join(errors))

    def analyze(
        self,
        output: dict[str, Any],
        case: CaseInput,
        order_finding: dict[str, Any],
        payment_finding: dict[str, Any],
        delivery_finding: dict[str, Any],
    ) -> None:
        self.validate(output, case, order_finding, payment_finding, delivery_finding)
        ai_verification = self.model.complete(
            agent=self.name,
            case_id=case.case_id,
            task="verify_resolution",
            payload={
                "deterministic_checks_passed": [
                    "schema",
                    "entity_references",
                    "financial_totals",
                    "policy_consistency",
                    "evidence_ids",
                ],
                "candidate_resolution": output,
            },
        )
        if ai_verification.get("approved") is not True:
            self.trace.emit(
                event="model_guardrail_override",
                agent=self.name,
                case_id=case.case_id,
                payload={
                    "model_approved": ai_verification.get("approved"),
                    "verified_approved": True,
                    "reason": "all deterministic verification checks passed",
                },
            )
        self.trace.emit(
            event="verification_passed",
            agent=self.name,
            case_id=case.case_id,
            payload={
                "checks": [
                    "schema",
                    "entity_references",
                    "financial_totals",
                    "policy_consistency",
                    "evidence_ids",
                ],
                "ai_approved": ai_verification.get("approved") is True,
                "deterministic_approved": True,
            },
        )
