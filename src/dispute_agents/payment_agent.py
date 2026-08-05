from __future__ import annotations

from decimal import Decimal

from .config import MONEY_TOLERANCE
from .data_hub import DataHub
from .models import CaseContext, OrderFacts, PaymentFacts
from .trace import Trace
from .utils import as_float, money


class PaymentAgent:
    name = "PaymentAgent"

    def run(
        self,
        ctx: CaseContext,
        hub: DataHub,
        order_facts: OrderFacts,
        trace: Trace,
    ) -> PaymentFacts:
        payments = tuple(hub.payments_by_order.get(ctx.order_id, []))
        payment_total = sum(
            (money(row["payment_value"]) for row in payments),
            Decimal("0.00"),
        )
        payment_total = money(payment_total)
        item_plus_freight = money(order_facts.item_total_brl + order_facts.freight_total_brl)
        payment_delta = money(payment_total - item_plus_freight)

        facts = PaymentFacts(
            payments=payments,
            payment_ids=tuple(
                f'{ctx.order_id}:{row["payment_sequential"]}' for row in payments
            ),
            payment_total_brl=payment_total,
            item_plus_freight_brl=item_plus_freight,
            payment_delta_brl=payment_delta,
            payment_matches_items=abs(payment_delta) <= MONEY_TOLERANCE,
        )
        trace.add(
            self.name,
            "reconcile_payments",
            {
                "payment_count": facts.payment_count,
                "payment_total_brl": as_float(payment_total),
                "item_plus_freight_brl": as_float(item_plus_freight),
                "payment_delta_brl": as_float(payment_delta),
                "tolerance_brl": as_float(MONEY_TOLERANCE),
                "payment_matches_items": facts.payment_matches_items,
            },
            handoff_from="OrderSellerAgent",
        )
        return facts
