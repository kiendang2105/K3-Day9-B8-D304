from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from .utils import read_csv


class DataHub:
    """Read-only indexes over the four CSV tables needed by the policy."""

    def __init__(self, data_dir: Path) -> None:
        orders = read_csv(data_dir / "olist_orders_dataset.csv")
        items = read_csv(data_dir / "olist_order_items_dataset.csv")
        payments = read_csv(data_dir / "olist_order_payments_dataset.csv")
        sellers = read_csv(data_dir / "olist_sellers_dataset.csv")

        self.orders_by_id = {row["order_id"]: row for row in orders}
        self.sellers_by_id = {row["seller_id"]: row for row in sellers}
        self.items_by_order: dict[str, list[dict[str, str]]] = defaultdict(list)
        self.payments_by_order: dict[str, list[dict[str, str]]] = defaultdict(list)

        for row in items:
            self.items_by_order[row["order_id"]].append(row)
        for row in payments:
            self.payments_by_order[row["order_id"]].append(row)

        for rows in self.items_by_order.values():
            rows.sort(key=lambda row: int(row["order_item_id"]))
        for rows in self.payments_by_order.values():
            rows.sort(key=lambda row: int(row["payment_sequential"]))
