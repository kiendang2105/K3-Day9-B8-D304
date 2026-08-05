from __future__ import annotations

from decimal import Decimal


MODEL_NAME = "Qwen/Qwen3-8B"
MODEL_PARAMETER_SIZE = "8.2B"
OLLAMA_MODEL_NAME = "qwen3:8b"
POLICY_VERSION = "EC_POLICY_V1"
MONEY_TOLERANCE = Decimal("0.10")
# The six policy branches are deterministic over complete CSV facts. A result is
# emitted only after the independent verifier reaches the same decision.
VERIFIED_CONFIDENCE = 1.0

ROOT_CAUSE = {
    "late_delivery_seller": "SELLER_HANDOFF_AFTER_LIMIT",
    "late_delivery_logistics": "CARRIER_DELIVERED_AFTER_ESTIMATE",
    "canceled_order_paid": "ORDER_CANCELED_AFTER_PAYMENT",
    "unavailable_order_paid": "ORDER_UNAVAILABLE_AFTER_PAYMENT",
    "valid_split_payment": "MULTIPLE_PAYMENTS_RECONCILED",
    "unsupported_late_claim": "DELIVERY_WITHIN_ESTIMATE",
}

ISSUE_ACTION = {
    "late_delivery_seller": "refund_freight",
    "late_delivery_logistics": "refund_freight",
    "canceled_order_paid": "issue_full_refund",
    "unavailable_order_paid": "issue_full_refund",
    "valid_split_payment": "explain_valid_split_payment",
    "unsupported_late_claim": "reject_late_refund",
}
