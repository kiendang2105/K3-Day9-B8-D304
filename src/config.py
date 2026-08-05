"""Hằng số, roster model và các quyết định diễn giải spec (DECISIONS).

Tên model được khai báo TẠI ĐÂY (trong source code, đã commit) theo yêu cầu
README muc 9.4 — không đặt trong .env. metadata.json sinh tự động từ roster này.
"""
from decimal import Decimal

# --- Model roster: mọi agent <= 10B parameters -------------------------------
# Provider: NVIDIA NIM (endpoint OpenAI-compatible). Tên model khai báo TẠI ĐÂY
# trong source đã commit, KHÔNG đặt trong .env (README muc 9.4).
# max_tokens: nemotron-nano-9b-v2 là reasoning model, cần budget token cao hơn
# thì mới phát ra được chữ số đáp án cuối cùng.
MODEL_ROSTER = {
    "order_seller": {"model_id": "meta/llama-3.1-8b-instruct",
                     "params_b": 8.0, "max_tokens": 8},
    "delivery":     {"model_id": "meta/llama-3.1-8b-instruct",
                     "params_b": 8.0, "max_tokens": 8},
    "payment":      {"model_id": "meta/llama-3.1-8b-instruct",
                     "params_b": 8.0, "max_tokens": 8},
    "policy":       {"model_id": "nvidia/nvidia-nemotron-nano-9b-v2",
                     "params_b": 9.0, "max_tokens": 1536},
}
MAX_PARAMS_B = 10.0

FRAMEWORK = "custom-python-orchestrator (OpenAI-compatible client, NVIDIA NIM)"
POLICY_VERSION = "EC_POLICY_V1"

# --- Primary issues (thứ tự = thứ tự ưu tiên đánh giá) -----------------------
ISSUES = [
    "canceled_order_paid",
    "unavailable_order_paid",
    "late_delivery_seller",
    "late_delivery_logistics",
    "valid_split_payment",
    "unsupported_late_claim",
]

ROOT_CAUSE = {
    "canceled_order_paid":     "ORDER_CANCELED_AFTER_PAYMENT",
    "unavailable_order_paid":  "ORDER_UNAVAILABLE_AFTER_PAYMENT",
    "late_delivery_seller":    "SELLER_HANDOFF_AFTER_LIMIT",
    "late_delivery_logistics": "CARRIER_DELIVERED_AFTER_ESTIMATE",
    "valid_split_payment":     "MULTIPLE_PAYMENTS_RECONCILED",
    "unsupported_late_claim":  "DELIVERY_WITHIN_ESTIMATE",
}

ACTION = {
    "canceled_order_paid":     "issue_full_refund",
    "unavailable_order_paid":  "issue_full_refund",
    "late_delivery_seller":    "refund_freight",
    "late_delivery_logistics": "refund_freight",
    "valid_split_payment":     "explain_valid_split_payment",
    "unsupported_late_claim":  "reject_late_refund",
}

# party_type + party_id cố định; None = seller ID lấy từ dữ liệu
PARTY = {
    "canceled_order_paid":     ("platform", "OLIST_PLATFORM"),
    "unavailable_order_paid":  ("platform", "OLIST_PLATFORM"),
    "late_delivery_seller":    ("seller", None),
    "late_delivery_logistics": ("logistics_provider", "LOGISTICS_PROVIDER"),
    "valid_split_payment":     None,
    "unsupported_late_claim":  None,
}

# Refund basis: nguồn tiền dùng để tính recommended_refund_brl
REFUND_BASIS = {
    "canceled_order_paid":     "payment_total",
    "unavailable_order_paid":  "payment_total",
    "late_delivery_seller":    "freight_total",
    "late_delivery_logistics": "freight_total",
    "valid_split_payment":     "zero",
    "unsupported_late_claim":  "zero",
}

# --- DECISIONS: chốt mọi diễn giải spec chưa xác định (xem architecture.md) ---
PAYMENT_TOLERANCE = Decimal("0.10")   # inclusive: abs(diff) <= 0.10
# So sánh timestamp: strict '>' cho "sau estimated date"; '<=' cho "không muộn hơn
# shipping_limit_date". So sánh trực tiếp trên chuỗi CSV (README muc 2: không đổi timezone).

CAP_ENTITY = 5      # mỗi entity set
CAP_EVIDENCE = 10
CAP_CAUSES = 3
CAP_PARTIES = 3
CAP_ACTIONS = 5

CONF_HIGH = 0.95    # rule khớp duy nhất + đủ facts
CONF_MID = 0.85     # rule khớp nhưng có field non-load-bearing null / guard lệch
CONF_LOW = 0.60     # fallthrough / order thiếu / đường suy giảm

VALID_ACTIONS = set(ACTION.values())
VALID_CAUSES = set(ROOT_CAUSE.values())
VALID_STATUS = {"action_required", "no_action"}
VALID_PARTY_TYPES = {"platform", "seller", "logistics_provider"}
