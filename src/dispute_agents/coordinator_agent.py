from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .config import POLICY_VERSION
from .data_hub import DataHub
from .delivery_agent import DeliveryAgent
from .llm_review_agent import LLMReviewAgent
from .models import CaseContext
from .order_seller_agent import OrderSellerAgent
from .payment_agent import PaymentAgent
from .policy_agent import PolicyAgent
from .trace import Trace
from .verifier_agent import VerifierAgent


class CoordinatorAgent:
    name = "CoordinatorAgent"

    def __init__(self, hub: DataHub, llm_review_mode: str = "auto") -> None:
        self.hub = hub
        self.order_seller_agent = OrderSellerAgent()
        self.payment_agent = PaymentAgent()
        self.delivery_agent = DeliveryAgent()
        self.policy_agent = PolicyAgent()
        self.llm_review_agent = LLMReviewAgent(mode=llm_review_mode)
        self.verifier_agent = VerifierAgent()

    def run_case(
        self,
        case_path: Path,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        case = json.loads(case_path.read_text(encoding="utf-8"))
        self._validate_input(case, case_path)
        ctx = CaseContext(
            case_id=case["case_id"],
            order_id=case["customer_request"]["claimed_order_id"],
            opened_at=case["opened_at"],
            policy_version=case["policy_version"],
        )
        trace = Trace(ctx.case_id)
        trace.add(
            self.name,
            "validate_case_and_dispatch",
            {
                "order_id": ctx.order_id,
                "policy_version": ctx.policy_version,
                "input_filename": case_path.name,
            },
        )

        order_facts = self.order_seller_agent.run(ctx, self.hub, trace)
        payment_facts = self.payment_agent.run(ctx, self.hub, order_facts, trace)
        delivery_facts = self.delivery_agent.run(ctx, order_facts, trace)
        decision = self.policy_agent.run(
            ctx,
            order_facts,
            payment_facts,
            delivery_facts,
            trace,
        )
        llm_review = self.llm_review_agent.run(
            ctx,
            order_facts,
            payment_facts,
            delivery_facts,
            decision,
            trace,
        )
        result = self.verifier_agent.run(
            ctx,
            self.hub,
            order_facts,
            payment_facts,
            delivery_facts,
            decision,
            llm_review,
            trace,
        )
        return result, trace.events

    @staticmethod
    def _validate_input(case: dict[str, Any], case_path: Path) -> None:
        case_id = case.get("case_id")
        if case_id != case_path.stem:
            raise ValueError(f"{case_path.name}: case_id does not match filename")
        if case.get("policy_version") != POLICY_VERSION:
            raise ValueError(
                f"{case_id}: expected {POLICY_VERSION}, got {case.get('policy_version')}"
            )
        customer_request = case.get("customer_request")
        if not isinstance(customer_request, dict) or not customer_request.get(
            "claimed_order_id"
        ):
            raise ValueError(f"{case_id}: missing claimed_order_id")
