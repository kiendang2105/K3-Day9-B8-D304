"""Auditable runtime constants.

The model name deliberately lives in source code, as required by the assignment.
The API key is the only model setting loaded from ``.env``.
"""

MODEL_NAME = "meta-llama/llama-3.1-8b-instruct"
PARAMETER_SIZE_BILLION = 8.0
PARAMETER_SIZE_BASIS = "raw_parameters"
MODEL_TYPE = "large_language_model"
MODEL_PROVIDER = "OpenRouter"
MODEL_API_URL = "https://openrouter.ai/api/v1/chat/completions"
MODEL_API_KEY_ENV = "OPENROUTER_API_KEY"
MODEL_MAX_OUTPUT_TOKENS = 256
MODEL_TIMEOUT_SECONDS = 60
MODEL_CALLS_PER_CASE = 6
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

