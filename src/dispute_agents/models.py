from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class CaseContext:
    case_id: str
    order_id: str
    opened_at: str
    policy_version: str


@dataclass(frozen=True)
class OrderFacts:
    order: dict[str, str]
    items: tuple[dict[str, str], ...]
    item_ids: tuple[str, ...]
    seller_ids: tuple[str, ...]
    item_total_brl: Decimal
    freight_total_brl: Decimal


@dataclass(frozen=True)
class PaymentFacts:
    payments: tuple[dict[str, str], ...]
    payment_ids: tuple[str, ...]
    payment_total_brl: Decimal
    item_plus_freight_brl: Decimal
    payment_delta_brl: Decimal
    payment_matches_items: bool

    @property
    def payment_count(self) -> int:
        return len(self.payments)


@dataclass(frozen=True)
class DeliveryFacts:
    delivered_after_estimate: bool
    delivered_within_estimate: bool
    late_item_ids: tuple[str, ...]
    late_seller_ids: tuple[str, ...]
    carrier_handoff_on_time: bool
    delivered_customer_date: str
    estimated_delivery_date: str
    delivered_carrier_date: str


@dataclass(frozen=True)
class PolicyDecision:
    primary_issue: str
    case_status: str
    confidence: float
    cause_code: str
    responsible_parties: tuple[dict[str, str], ...]
    actions: tuple[str, ...]
    recommended_refund_brl: Decimal
    matched_rule_priority: int


@dataclass(frozen=True)
class LLMReview:
    status: str
    model: str
    agrees: bool | None
    review: dict[str, Any]
    error: str | None = None
