"""Coordinator agent that routes domain findings and assembles final outputs."""

from __future__ import annotations

from typing import Any

from .agents import DeliveryAgent, OrderSellerAgent, PaymentAgent, PolicyAgent
from .model_client import AgentModelClient
from .repository import CaseInput, OlistRepository
from .tracing import TraceWriter
from .verifier import VerifierAgent


class CoordinatorAgent:
    name = "coordinator_agent"

    def __init__(
        self,
        repository: OlistRepository,
        trace: TraceWriter,
        model: AgentModelClient,
    ) -> None:
        self.trace = trace
        self.model = model
        self.order_seller = OrderSellerAgent(repository, trace, model)
        self.payment = PaymentAgent(repository, trace, model)
        self.delivery = DeliveryAgent(trace, model)
        self.policy = PolicyAgent(trace, model)
        self.verifier = VerifierAgent(trace, model)

    @staticmethod
    def _money_as_float(value) -> float:
        return float(value)

    @staticmethod
    def _evidence_ids(
        case: CaseInput,
        order_finding: dict[str, Any],
        payment_finding: dict[str, Any],
        root_cause: str,
    ) -> list[str]:
        candidates = [f"order:{case.order_id}"]
        candidates.extend(
            f"item:{case.order_id}:{item['order_item_id']}"
            for item in order_finding["items"]
        )
        candidates.extend(
            f"payment:{case.order_id}:{row['payment_sequential']}"
            for row in payment_finding["payments"]
        )
        candidates.extend(
            f"seller:{seller_id}" for seller_id in order_finding["seller_ids"]
        )
        policy_id = f"policy:{root_cause}"
        # Reserve one evidence slot for the policy rule and retain stable CSV order.
        return list(dict.fromkeys(candidates))[:9] + [policy_id]

    def process(self, case: CaseInput) -> dict[str, Any]:
        self.trace.emit(
            event="case_received",
            agent=self.name,
            case_id=case.case_id,
            payload={"order_id": case.order_id, "policy_version": case.policy_version},
        )
        route_plan = self.model.complete(
            agent=self.name,
            case_id=case.case_id,
            task="route_case",
            payload={
                "case_id": case.case_id,
                "order_id": case.order_id,
                "policy_version": case.policy_version,
            },
        )
        expected_route = [
            "order_seller_agent",
            "payment_agent",
            "delivery_agent",
            "policy_agent",
            "verifier_agent",
        ]
        if route_plan.get("route") != expected_route:
            self.trace.emit(
                event="model_guardrail_override",
                agent=self.name,
                case_id=case.case_id,
                payload={
                    "model_route": route_plan.get("route"),
                    "verified_route": expected_route,
                    "reason": "all required domain agents must run",
                },
            )

        order_finding = self.order_seller.analyze(case)
        self.trace.handoff(
            case_id=case.case_id,
            from_agent=self.order_seller.name,
            to_agent=self.name,
            artifact="order_seller_finding",
        )
        payment_finding = self.payment.analyze(
            case, order_finding["item_total"], order_finding["freight_total"]
        )
        self.trace.handoff(
            case_id=case.case_id,
            from_agent=self.payment.name,
            to_agent=self.name,
            artifact="payment_finding",
        )
        delivery_finding = self.delivery.analyze(case, order_finding["order"])
        self.trace.handoff(
            case_id=case.case_id,
            from_agent=self.delivery.name,
            to_agent=self.name,
            artifact="delivery_finding",
        )
        self.trace.handoff(
            case_id=case.case_id,
            from_agent=self.name,
            to_agent=self.policy.name,
            artifact="normalized_domain_findings",
        )
        policy_finding = self.policy.analyze(
            case, order_finding, payment_finding, delivery_finding
        )
        self.trace.handoff(
            case_id=case.case_id,
            from_agent=self.policy.name,
            to_agent=self.name,
            artifact="policy_decision",
        )

        item_ids = [
            f"{case.order_id}:{item['order_item_id']}"
            for item in order_finding["items"][:5]
        ]
        payment_ids = [
            f"{case.order_id}:{row['payment_sequential']}"
            for row in payment_finding["payments"][:5]
        ]
        output = {
            "case_id": case.case_id,
            "assessment": {
                "primary_issue": policy_finding["primary_issue"],
                "case_status": policy_finding["case_status"],
                "confidence": policy_finding["confidence"],
            },
            "affected_entities": {
                "order_ids": [case.order_id],
                "item_ids": item_ids,
                "seller_ids": order_finding["seller_ids"][:5],
                "payment_ids": payment_ids,
            },
            "root_cause_analysis": {
                "ranked_causes": [
                    {"cause_code": policy_finding["root_cause"], "rank": 1}
                ],
                "responsible_parties": policy_finding["responsible_parties"],
            },
            "evidence_ids": self._evidence_ids(
                case,
                order_finding,
                payment_finding,
                policy_finding["root_cause"],
            ),
            "financial_resolution": {
                "currency": "BRL",
                "item_total_brl": self._money_as_float(order_finding["item_total"]),
                "freight_total_brl": self._money_as_float(
                    order_finding["freight_total"]
                ),
                "payment_total_brl": self._money_as_float(
                    payment_finding["payment_total"]
                ),
                "recommended_refund_brl": self._money_as_float(
                    policy_finding["recommended_refund"]
                ),
            },
            "resolution_actions": [policy_finding["action"]],
        }
        self.trace.handoff(
            case_id=case.case_id,
            from_agent=self.name,
            to_agent=self.verifier.name,
            artifact="candidate_resolution",
        )
        self.verifier.analyze(
            output, case, order_finding, payment_finding, delivery_finding
        )
        self.trace.handoff(
            case_id=case.case_id,
            from_agent=self.verifier.name,
            to_agent=self.name,
            artifact="verified_resolution",
        )
        return output
