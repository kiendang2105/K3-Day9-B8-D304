"""Auditable runtime constants.

The model name deliberately lives in source code, as required by the assignment.
The agents use deterministic rules rather than a parameterized language model.
"""

MODEL_NAME = "deterministic-policy-engine-v1"
PARAMETER_SIZE_BILLION = 0.0
MODEL_TYPE = "rule_based"
POLICY_VERSION = "EC_POLICY_V1"
PAYMENT_TOLERANCE_BRL = "0.10"

ROOT_CAUSE_BY_ISSUE = {
    "canceled_order_paid": "ORDER_CANCELED_AFTER_PAYMENT",
    "unavailable_order_paid": "ORDER_UNAVAILABLE_AFTER_PAYMENT",
    "late_delivery_seller": "SELLER_HANDOFF_AFTER_LIMIT",
    "late_delivery_logistics": "CARRIER_DELIVERED_AFTER_ESTIMATE",
    "valid_split_payment": "MULTIPLE_PAYMENTS_RECONCILED",
    "unsupported_late_claim": "DELIVERY_WITHIN_ESTIMATE",
}

