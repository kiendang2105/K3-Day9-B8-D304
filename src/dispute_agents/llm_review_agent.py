from __future__ import annotations

import json
import urllib.error
import urllib.request
from decimal import Decimal
from typing import Any

from .config import MODEL_NAME, OLLAMA_MODEL_NAME
from .models import (
    CaseContext,
    DeliveryFacts,
    LLMReview,
    OrderFacts,
    PaymentFacts,
    PolicyDecision,
)
from .trace import Trace
from .utils import as_float, money


class LLMReviewAgent:
    """Independent under-10B model review; it never invents scored fields."""

    name = "LLMReviewAgent"

    def __init__(
        self,
        mode: str = "auto",
        endpoint: str = "http://127.0.0.1:11434/api/chat",
        timeout_seconds: float = 8.0,
    ) -> None:
        if mode not in {"auto", "required", "off"}:
            raise ValueError("llm review mode must be auto, required, or off")
        self.mode = mode
        self.endpoint = endpoint
        self.timeout_seconds = timeout_seconds
        self.calls_attempted = 0
        self.reviews_completed = 0
        self._unavailable_error: str | None = None

    @property
    def model_invoked(self) -> bool:
        return self.reviews_completed > 0

    def run(
        self,
        ctx: CaseContext,
        order_facts: OrderFacts,
        payment_facts: PaymentFacts,
        delivery_facts: DeliveryFacts,
        decision: PolicyDecision,
        trace: Trace,
    ) -> LLMReview:
        if self.mode == "off":
            return self._skipped(trace, "disabled_by_cli")
        if self._unavailable_error is not None:
            return self._skipped(trace, self._unavailable_error)

        payload = self._build_payload(
            ctx,
            order_facts,
            payment_facts,
            delivery_facts,
            decision,
        )
        self.calls_attempted += 1
        try:
            request = urllib.request.Request(
                self.endpoint,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                body = json.loads(response.read().decode("utf-8"))
            review = self._parse_review(body)
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
            error = f"{type(exc).__name__}: {exc}"
            self._unavailable_error = error
            if self.mode == "required":
                raise RuntimeError(
                    f"{ctx.case_id}: required {MODEL_NAME} review failed: {error}"
                ) from exc
            return self._skipped(trace, error)

        agrees = self._agrees(review, decision)
        self.reviews_completed += 1
        outcome = LLMReview(
            status="reviewed",
            model=MODEL_NAME,
            agrees=agrees,
            review=review,
        )
        trace.add(
            self.name,
            "independent_policy_review",
            {
                "model": MODEL_NAME,
                "parameter_size": "8.2B",
                "status": outcome.status,
                "agrees_with_policy_agent": agrees,
                "review": review,
            },
            handoff_from="PolicyAgent",
        )
        return outcome

    def _skipped(self, trace: Trace, reason: str) -> LLMReview:
        outcome = LLMReview(
            status="skipped",
            model=MODEL_NAME,
            agrees=None,
            review={},
            error=reason,
        )
        trace.add(
            self.name,
            "independent_policy_review",
            {
                "model": MODEL_NAME,
                "status": "skipped",
                "reason": reason,
            },
            handoff_from="PolicyAgent",
        )
        return outcome

    def _build_payload(
        self,
        ctx: CaseContext,
        order_facts: OrderFacts,
        payment_facts: PaymentFacts,
        delivery_facts: DeliveryFacts,
        decision: PolicyDecision,
    ) -> dict[str, Any]:
        review_packet = {
            "case_id": ctx.case_id,
            "policy_version": ctx.policy_version,
            "facts": {
                "order_status": order_facts.order["order_status"],
                "item_count": len(order_facts.items),
                "payment_count": payment_facts.payment_count,
                "payment_total_brl": as_float(payment_facts.payment_total_brl),
                "item_plus_freight_brl": as_float(
                    payment_facts.item_plus_freight_brl
                ),
                "payment_matches_items": payment_facts.payment_matches_items,
                "delivered_after_estimate": delivery_facts.delivered_after_estimate,
                "delivered_within_estimate": delivery_facts.delivered_within_estimate,
                "carrier_handoff_on_time": delivery_facts.carrier_handoff_on_time,
                "late_seller_ids": list(delivery_facts.late_seller_ids),
            },
            "candidate": {
                "primary_issue": decision.primary_issue,
                "cause_code": decision.cause_code,
                "recommended_refund_brl": as_float(
                    decision.recommended_refund_brl
                ),
                "action": decision.actions[0],
            },
        }
        return {
            "model": OLLAMA_MODEL_NAME,
            "stream": False,
            "think": False,
            "format": "json",
            "options": {
                "temperature": 0.1,
                "seed": 9,
                "num_ctx": 2048,
                "num_predict": 128,
            },
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are an independent EC_POLICY_V1 auditor. Apply these rules "
                        "in priority order: (1) canceled+paid => canceled_order_paid, "
                        "full payment refund; (2) unavailable+paid => "
                        "unavailable_order_paid, full payment refund; (3) delivered "
                        "after estimate and seller handoff late => late_delivery_seller, "
                        "freight refund; (4) delivered after estimate and handoff on "
                        "time => late_delivery_logistics, freight refund; (5) two or "
                        "more payments reconciled within 0.10 BRL => "
                        "valid_split_payment, zero refund; (6) delivered within "
                        "estimate and payment reconciled => unsupported_late_claim, "
                        "zero refund. Review only the provided verified facts. Return "
                        "one JSON object with verdict exactly approve or reject, "
                        "primary_issue, cause_code, recommended_refund_brl, and a short "
                        "reason. Do not invent IDs."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(review_packet, ensure_ascii=False),
                },
            ],
        }

    @staticmethod
    def _parse_review(body: dict[str, Any]) -> dict[str, Any]:
        content = body["message"]["content"].strip()
        if content.startswith("```"):
            content = content.strip("`")
            if content.startswith("json"):
                content = content[4:].lstrip()
        review = json.loads(content)
        if not isinstance(review, dict):
            raise ValueError("model review is not a JSON object")
        return review

    @staticmethod
    def _agrees(review: dict[str, Any], decision: PolicyDecision) -> bool:
        try:
            refund = money(review["recommended_refund_brl"])
        except (KeyError, ValueError, TypeError, ArithmeticError):
            return False
        return bool(
            review.get("verdict") == "approve"
            and review.get("primary_issue") == decision.primary_issue
            and review.get("cause_code") == decision.cause_code
            and refund == money(decision.recommended_refund_brl)
        )
