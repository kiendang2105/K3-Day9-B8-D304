from __future__ import annotations

from decimal import Decimal

from .data_hub import DataHub
from .models import CaseContext, OrderFacts
from .trace import Trace
from .utils import as_float, money


class OrderSellerAgent:
    name = "OrderSellerAgent"

    def run(self, ctx: CaseContext, hub: DataHub, trace: Trace) -> OrderFacts:
        order = hub.orders_by_id.get(ctx.order_id)
        if order is None:
            raise ValueError(f"{ctx.case_id}: claimed order does not exist: {ctx.order_id}")

        items = tuple(hub.items_by_order.get(ctx.order_id, []))
        item_ids = tuple(f'{ctx.order_id}:{row["order_item_id"]}' for row in items)
        seller_ids = tuple(sorted({row["seller_id"] for row in items}))
        item_total = sum((money(row["price"]) for row in items), Decimal("0.00"))
        freight_total = sum((money(row["freight_value"]) for row in items), Decimal("0.00"))

        facts = OrderFacts(
            order=order,
            items=items,
            item_ids=item_ids,
            seller_ids=seller_ids,
            item_total_brl=money(item_total),
            freight_total_brl=money(freight_total),
        )
        trace.add(
            self.name,
            "load_order_items_sellers",
            {
                "order_found": True,
                "order_status": order["order_status"],
                "item_count": len(items),
                "item_total_brl": as_float(facts.item_total_brl),
                "freight_total_brl": as_float(facts.freight_total_brl),
                "seller_ids": list(seller_ids),
            },
            handoff_from="CoordinatorAgent",
        )
        return facts
