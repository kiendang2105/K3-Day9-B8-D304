from __future__ import annotations

from .models import CaseContext, DeliveryFacts, OrderFacts
from .trace import Trace
from .utils import parse_dt


class DeliveryAgent:
    name = "DeliveryAgent"

    def run(
        self,
        ctx: CaseContext,
        order_facts: OrderFacts,
        trace: Trace,
    ) -> DeliveryFacts:
        order = order_facts.order
        delivered_customer = parse_dt(order.get("order_delivered_customer_date"))
        delivered_carrier = parse_dt(order.get("order_delivered_carrier_date"))
        estimated = parse_dt(order.get("order_estimated_delivery_date"))

        has_delivery_comparison = delivered_customer is not None and estimated is not None
        delivered_after_estimate = bool(
            has_delivery_comparison and delivered_customer > estimated
        )
        delivered_within_estimate = bool(
            has_delivery_comparison and delivered_customer <= estimated
        )

        late_items: list[dict[str, str]] = []
        comparable_items = 0
        for item in order_facts.items:
            shipping_limit = parse_dt(item.get("shipping_limit_date"))
            if delivered_carrier is None or shipping_limit is None:
                continue
            comparable_items += 1
            if delivered_carrier > shipping_limit:
                late_items.append(item)

        late_item_ids = tuple(
            f'{ctx.order_id}:{row["order_item_id"]}' for row in late_items
        )
        late_seller_ids = tuple(sorted({row["seller_id"] for row in late_items}))
        carrier_handoff_on_time = bool(
            order_facts.items
            and comparable_items == len(order_facts.items)
            and not late_items
        )

        facts = DeliveryFacts(
            delivered_after_estimate=delivered_after_estimate,
            delivered_within_estimate=delivered_within_estimate,
            late_item_ids=late_item_ids,
            late_seller_ids=late_seller_ids,
            carrier_handoff_on_time=carrier_handoff_on_time,
            delivered_customer_date=order.get("order_delivered_customer_date", ""),
            estimated_delivery_date=order.get("order_estimated_delivery_date", ""),
            delivered_carrier_date=order.get("order_delivered_carrier_date", ""),
        )
        trace.add(
            self.name,
            "compare_delivery_dates",
            {
                "delivered_after_estimate": delivered_after_estimate,
                "delivered_within_estimate": delivered_within_estimate,
                "carrier_handoff_on_time": carrier_handoff_on_time,
                "late_item_ids": list(late_item_ids),
                "late_seller_ids": list(late_seller_ids),
            },
            handoff_from="OrderSellerAgent",
        )
        return facts
