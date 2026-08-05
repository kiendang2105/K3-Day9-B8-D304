from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dispute_agents.models import (  # noqa: E402
    CaseContext,
    DeliveryFacts,
    OrderFacts,
    PaymentFacts,
)
from dispute_agents.delivery_agent import DeliveryAgent  # noqa: E402
from dispute_agents.payment_agent import PaymentAgent  # noqa: E402
from dispute_agents.policy_agent import PolicyAgent  # noqa: E402
from dispute_agents.trace import Trace  # noqa: E402
from dispute_agents.verifier_agent import VerifierAgent  # noqa: E402


ORDER_ID = "a" * 32
SELLER_ID = "b" * 32


def context() -> CaseContext:
    return CaseContext("EC_TEST", ORDER_ID, "2018-01-01", "EC_POLICY_V1")


def order_facts(status: str = "delivered", item_count: int = 1) -> OrderFacts:
    items = tuple(
        {
            "order_id": ORDER_ID,
            "order_item_id": str(index),
            "seller_id": SELLER_ID,
            "price": "100.00",
            "freight_value": "10.00",
            "shipping_limit_date": "2018-01-02 00:00:00",
        }
        for index in range(1, item_count + 1)
    )
    return OrderFacts(
        order={"order_id": ORDER_ID, "order_status": status},
        items=items,
        item_ids=tuple(f"{ORDER_ID}:{index}" for index in range(1, item_count + 1)),
        seller_ids=(SELLER_ID,) if items else (),
        item_total_brl=Decimal("100.00") * item_count,
        freight_total_brl=Decimal("10.00") * item_count,
    )


def payment_facts(count: int = 1, matches: bool = True) -> PaymentFacts:
    rows = tuple(
        {"order_id": ORDER_ID, "payment_sequential": str(index)}
        for index in range(1, count + 1)
    )
    return PaymentFacts(
        payments=rows,
        payment_ids=tuple(f"{ORDER_ID}:{index}" for index in range(1, count + 1)),
        payment_total_brl=Decimal("110.00"),
        item_plus_freight_brl=Decimal("110.00"),
        payment_delta_brl=Decimal("0.00"),
        payment_matches_items=matches,
    )


def delivery_facts(
    *,
    after: bool = False,
    within: bool = False,
    late_seller: bool = False,
    handoff_on_time: bool = False,
) -> DeliveryFacts:
    return DeliveryFacts(
        delivered_after_estimate=after,
        delivered_within_estimate=within,
        late_item_ids=(f"{ORDER_ID}:1",) if late_seller else (),
        late_seller_ids=(SELLER_ID,) if late_seller else (),
        carrier_handoff_on_time=handoff_on_time,
        delivered_customer_date="",
        estimated_delivery_date="",
        delivered_carrier_date="",
    )


class PolicyAgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.agent = PolicyAgent()

    def decide(
        self,
        order: OrderFacts,
        payments: PaymentFacts,
        delivery: DeliveryFacts,
    ):
        return self.agent.run(context(), order, payments, delivery, Trace("EC_TEST"))

    def test_all_six_policy_branches(self) -> None:
        cases = [
            (
                order_facts("canceled", 0),
                payment_facts(),
                delivery_facts(),
                "canceled_order_paid",
            ),
            (
                order_facts("unavailable", 0),
                payment_facts(),
                delivery_facts(),
                "unavailable_order_paid",
            ),
            (
                order_facts(),
                payment_facts(),
                delivery_facts(after=True, late_seller=True),
                "late_delivery_seller",
            ),
            (
                order_facts(),
                payment_facts(),
                delivery_facts(after=True, handoff_on_time=True),
                "late_delivery_logistics",
            ),
            (
                order_facts(),
                payment_facts(count=2),
                delivery_facts(within=True),
                "valid_split_payment",
            ),
            (
                order_facts(),
                payment_facts(),
                delivery_facts(within=True),
                "unsupported_late_claim",
            ),
        ]
        for order, payments, delivery, expected_issue in cases:
            with self.subTest(expected_issue=expected_issue):
                self.assertEqual(
                    self.decide(order, payments, delivery).primary_issue,
                    expected_issue,
                )

    def test_priority_prefers_canceled_over_late_delivery(self) -> None:
        decision = self.decide(
            order_facts("canceled"),
            payment_facts(count=2),
            delivery_facts(after=True, late_seller=True),
        )
        self.assertEqual(decision.primary_issue, "canceled_order_paid")
        self.assertEqual(decision.matched_rule_priority, 1)

    def test_missing_delivery_dates_do_not_become_within_estimate(self) -> None:
        with self.assertRaisesRegex(ValueError, "no EC_POLICY_V1 rule matched"):
            self.decide(order_facts(), payment_facts(), delivery_facts())

    def test_policy_evidence_is_never_truncated(self) -> None:
        order = order_facts(item_count=5)
        payments = payment_facts(count=5)
        decision = self.decide(
            order,
            payments,
            delivery_facts(after=True, late_seller=True),
        )
        result = VerifierAgent()._build_result(  # pylint: disable=protected-access
            context(), order, payments, decision
        )
        self.assertLessEqual(len(result["evidence_ids"]), 10)
        self.assertIn(
            "policy:SELLER_HANDOFF_AFTER_LIMIT",
            result["evidence_ids"],
        )

    def test_payment_tolerance_is_inclusive_at_ten_cents(self) -> None:
        order = order_facts()
        hub = SimpleNamespace(
            payments_by_order={
                ORDER_ID: [
                    {
                        "order_id": ORDER_ID,
                        "payment_sequential": "1",
                        "payment_value": "55.05",
                    },
                    {
                        "order_id": ORDER_ID,
                        "payment_sequential": "2",
                        "payment_value": "55.05",
                    },
                ]
            }
        )
        facts = PaymentAgent().run(context(), hub, order, Trace("EC_TEST"))
        self.assertEqual(facts.payment_delta_brl, Decimal("0.10"))
        self.assertTrue(facts.payment_matches_items)

        hub.payments_by_order[ORDER_ID][1]["payment_value"] = "55.06"
        facts = PaymentAgent().run(context(), hub, order, Trace("EC_TEST"))
        self.assertEqual(facts.payment_delta_brl, Decimal("0.11"))
        self.assertFalse(facts.payment_matches_items)

    def test_equal_delivery_deadlines_are_on_time(self) -> None:
        order = order_facts()
        order = replace(
            order,
            order={
                "order_id": ORDER_ID,
                "order_status": "delivered",
                "order_delivered_customer_date": "2018-01-03 00:00:00",
                "order_estimated_delivery_date": "2018-01-03 00:00:00",
                "order_delivered_carrier_date": "2018-01-02 00:00:00",
            },
        )
        facts = DeliveryAgent().run(context(), order, Trace("EC_TEST"))
        self.assertTrue(facts.delivered_within_estimate)
        self.assertFalse(facts.delivered_after_estimate)
        self.assertTrue(facts.carrier_handoff_on_time)

    def test_only_late_seller_is_responsible_in_multi_seller_order(self) -> None:
        late_seller = "c" * 32
        on_time_seller = "d" * 32
        items = (
            {
                "order_id": ORDER_ID,
                "order_item_id": "1",
                "seller_id": late_seller,
                "shipping_limit_date": "2018-01-01 00:00:00",
            },
            {
                "order_id": ORDER_ID,
                "order_item_id": "2",
                "seller_id": on_time_seller,
                "shipping_limit_date": "2018-01-03 00:00:00",
            },
        )
        order = OrderFacts(
            order={
                "order_id": ORDER_ID,
                "order_status": "delivered",
                "order_delivered_customer_date": "2018-01-05 00:00:00",
                "order_estimated_delivery_date": "2018-01-04 00:00:00",
                "order_delivered_carrier_date": "2018-01-02 00:00:00",
            },
            items=items,
            item_ids=(f"{ORDER_ID}:1", f"{ORDER_ID}:2"),
            seller_ids=(late_seller, on_time_seller),
            item_total_brl=Decimal("200.00"),
            freight_total_brl=Decimal("20.00"),
        )
        delivery = DeliveryAgent().run(context(), order, Trace("EC_TEST"))
        decision = self.decide(order, payment_facts(), delivery)
        self.assertEqual(decision.primary_issue, "late_delivery_seller")
        self.assertEqual(
            decision.responsible_parties,
            ({"party_type": "seller", "party_id": late_seller},),
        )
        self.assertEqual(decision.recommended_refund_brl, Decimal("20.00"))


if __name__ == "__main__":
    unittest.main()
