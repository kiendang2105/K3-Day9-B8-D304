from __future__ import annotations

from decimal import Decimal

from .config import ISSUE_ACTION, ROOT_CAUSE, VERIFIED_CONFIDENCE
from .models import (
    CaseContext,
    DeliveryFacts,
    OrderFacts,
    PaymentFacts,
    PolicyDecision,
)
from .trace import Trace
from .utils import as_float


class PolicyAgent:
    name = "PolicyAgent"

    def run(
        self,
        ctx: CaseContext,
        order_facts: OrderFacts,
        payment_facts: PaymentFacts,
        delivery_facts: DeliveryFacts,
        trace: Trace,
    ) -> PolicyDecision:
        status = order_facts.order["order_status"]
        payment_total = payment_facts.payment_total_brl
        issue: str
        parties: tuple[dict[str, str], ...]
        refund: Decimal
        priority: int

        if status == "canceled" and payment_total > 0:
            issue = "canceled_order_paid"
            parties = ({"party_type": "platform", "party_id": "OLIST_PLATFORM"},)
            refund = payment_total
            priority = 1
        elif status == "unavailable" and payment_total > 0:
            issue = "unavailable_order_paid"
            parties = ({"party_type": "platform", "party_id": "OLIST_PLATFORM"},)
            refund = payment_total
            priority = 2
        elif delivery_facts.delivered_after_estimate and delivery_facts.late_seller_ids:
            issue = "late_delivery_seller"
            parties = tuple(
                {"party_type": "seller", "party_id": seller_id}
                for seller_id in delivery_facts.late_seller_ids[:3]
            )
            refund = order_facts.freight_total_brl
            priority = 3
        elif (
            delivery_facts.delivered_after_estimate
            and delivery_facts.carrier_handoff_on_time
        ):
            issue = "late_delivery_logistics"
            parties = (
                {
                    "party_type": "logistics_provider",
                    "party_id": "LOGISTICS_PROVIDER",
                },
            )
            refund = order_facts.freight_total_brl
            priority = 4
        elif payment_facts.payment_count >= 2 and payment_facts.payment_matches_items:
            issue = "valid_split_payment"
            parties = ()
            refund = Decimal("0.00")
            priority = 5
        elif (
            delivery_facts.delivered_within_estimate
            and payment_facts.payment_matches_items
        ):
            issue = "unsupported_late_claim"
            parties = ()
            refund = Decimal("0.00")
            priority = 6
        else:
            raise ValueError(
                f"{ctx.case_id}: no EC_POLICY_V1 rule matched verified facts"
            )

        decision = PolicyDecision(
            primary_issue=issue,
            case_status="action_required" if refund > 0 else "no_action",
            confidence=VERIFIED_CONFIDENCE,
            cause_code=ROOT_CAUSE[issue],
            responsible_parties=parties,
            actions=(ISSUE_ACTION[issue],),
            recommended_refund_brl=refund,
            matched_rule_priority=priority,
        )
        trace.add(
            self.name,
            "apply_priority_policy",
            {
                "matched_rule_priority": priority,
                "primary_issue": issue,
                "case_status": decision.case_status,
                "confidence": decision.confidence,
                "cause_code": decision.cause_code,
                "responsible_parties": list(parties),
                "recommended_refund_brl": as_float(refund),
                "actions": list(decision.actions),
            },
            handoff_from="PaymentAgent+DeliveryAgent",
        )
        return decision
