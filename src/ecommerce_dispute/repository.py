"""Read-only access to the Olist records needed by the policy agents."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable


def parse_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")


def money(value: str | Decimal | int | float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"))


@dataclass(frozen=True)
class CaseInput:
    case_id: str
    opened_at: str
    language: str
    message: str
    order_id: str
    policy_version: str


def load_cases(input_dir: Path) -> list[CaseInput]:
    cases: list[CaseInput] = []
    for path in sorted(input_dir.glob("EC_*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        request = raw["customer_request"]
        case = CaseInput(
            case_id=raw["case_id"],
            opened_at=raw["opened_at"],
            language=request["language"],
            message=request["message"],
            order_id=request["claimed_order_id"],
            policy_version=raw["policy_version"],
        )
        if path.stem != case.case_id:
            raise ValueError(f"Input filename {path.name} does not match {case.case_id}")
        cases.append(case)

    expected = {f"EC_{index:03d}" for index in range(1, 51)}
    actual = {case.case_id for case in cases}
    if actual != expected:
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        raise ValueError(f"Expected EC_001..EC_050; missing={missing}, extra={extra}")
    if len({case.order_id for case in cases}) != len(cases):
        raise ValueError("Each official case must reference a distinct order")
    return cases


class OlistRepository:
    """Indexes only the 50 orders in scope while scanning the source CSVs once."""

    def __init__(self, data_dir: Path, order_ids: Iterable[str]) -> None:
        self.data_dir = data_dir
        self.order_ids = set(order_ids)
        self.orders: dict[str, dict[str, str]] = {}
        self.items: dict[str, list[dict[str, Any]]] = {
            order_id: [] for order_id in self.order_ids
        }
        self.payments: dict[str, list[dict[str, Any]]] = {
            order_id: [] for order_id in self.order_ids
        }
        self.seller_ids: set[str] = set()
        self._load()

    @staticmethod
    def _rows(path: Path):
        with path.open("r", encoding="utf-8", newline="") as handle:
            yield from csv.DictReader(handle)

    def _load(self) -> None:
        for row in self._rows(self.data_dir / "olist_orders_dataset.csv"):
            if row["order_id"] in self.order_ids:
                self.orders[row["order_id"]] = row

        for row in self._rows(self.data_dir / "olist_order_items_dataset.csv"):
            order_id = row["order_id"]
            if order_id in self.order_ids:
                self.items[order_id].append(
                    {
                        **row,
                        "order_item_id": int(row["order_item_id"]),
                        "shipping_limit_date": parse_timestamp(row["shipping_limit_date"]),
                        "price": money(row["price"]),
                        "freight_value": money(row["freight_value"]),
                    }
                )

        for row in self._rows(self.data_dir / "olist_order_payments_dataset.csv"):
            order_id = row["order_id"]
            if order_id in self.order_ids:
                self.payments[order_id].append(
                    {
                        **row,
                        "payment_sequential": int(row["payment_sequential"]),
                        "payment_installments": int(row["payment_installments"]),
                        "payment_value": money(row["payment_value"]),
                    }
                )

        for row in self._rows(self.data_dir / "olist_sellers_dataset.csv"):
            self.seller_ids.add(row["seller_id"])

        for rows in self.items.values():
            rows.sort(key=lambda row: row["order_item_id"])
        for rows in self.payments.values():
            rows.sort(key=lambda row: row["payment_sequential"])

        missing_orders = sorted(self.order_ids - self.orders.keys())
        if missing_orders:
            raise ValueError(f"Orders absent from CSV: {missing_orders}")

        unknown_sellers = sorted(
            {
                item["seller_id"]
                for rows in self.items.values()
                for item in rows
                if item["seller_id"] not in self.seller_ids
            }
        )
        if unknown_sellers:
            raise ValueError(f"Items reference unknown sellers: {unknown_sellers}")

    def get_order(self, order_id: str) -> dict[str, str]:
        try:
            return self.orders[order_id]
        except KeyError as exc:
            raise ValueError(f"Order not found: {order_id}") from exc

    def get_items(self, order_id: str) -> list[dict[str, Any]]:
        return list(self.items.get(order_id, []))

    def get_payments(self, order_id: str) -> list[dict[str, Any]]:
        return list(self.payments.get(order_id, []))

