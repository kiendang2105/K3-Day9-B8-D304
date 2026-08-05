"""
Configuration constants for the multi-agent system
"""

# Model configuration - GHI RÕ TRONG CODE (yêu cầu của đề bài)
MODEL_NAME = "Qwen/Qwen2.5-7B-Instruct"  # Qwen3.5-9B chưa release, dùng 2.5-7B
MODEL_MAX_LENGTH = 2048
MODEL_TEMPERATURE = 0.1  # Low temperature for consistent outputs

# Paths
DATA_DIR = "data"
INPUT_DIR = "input"
OUTPUT_DIR = "output"
LOGGING_DIR = "logging"

# File names
ORDERS_FILE = "olist_orders_dataset.csv"
ITEMS_FILE = "olist_order_items_dataset.csv"
PAYMENTS_FILE = "olist_order_payments_dataset.csv"
CUSTOMERS_FILE = "olist_customers_dataset.csv"
SELLERS_FILE = "olist_sellers_dataset.csv"
PRODUCTS_FILE = "olist_products_dataset.csv"
REVIEWS_FILE = "olist_order_reviews_dataset.csv"
GEOLOCATION_FILE = "olist_geolocation_dataset.csv"
TRANSLATION_FILE = "product_category_name_translation.csv"

# Business rules
PAYMENT_TOLERANCE_BRL = 0.10  # Tolerance for payment matching

# Primary issues (in priority order)
PRIMARY_ISSUES = [
    "canceled_order_paid",
    "unavailable_order_paid", 
    "late_delivery_seller",
    "late_delivery_logistics",
    "valid_split_payment",
    "unsupported_late_claim"
]

# Root cause codes
ROOT_CAUSE_CODES = {
    "canceled_order_paid": "ORDER_CANCELED_AFTER_PAYMENT",
    "unavailable_order_paid": "ORDER_UNAVAILABLE_AFTER_PAYMENT",
    "late_delivery_seller": "SELLER_HANDOFF_AFTER_LIMIT",
    "late_delivery_logistics": "CARRIER_DELIVERED_AFTER_ESTIMATE",
    "valid_split_payment": "MULTIPLE_PAYMENTS_RECONCILED",
    "unsupported_late_claim": "DELIVERY_WITHIN_ESTIMATE"
}

# Resolution actions
RESOLUTION_ACTIONS = {
    "canceled_order_paid": ["issue_full_refund"],
    "unavailable_order_paid": ["issue_full_refund"],
    "late_delivery_seller": ["refund_freight"],
    "late_delivery_logistics": ["refund_freight"],
    "valid_split_payment": ["explain_valid_split_payment"],
    "unsupported_late_claim": ["reject_late_refund"]
}

# Responsible parties
PARTY_PLATFORM = "OLIST_PLATFORM"
PARTY_LOGISTICS = "LOGISTICS_PROVIDER"

# Output limits
MAX_ENTITY_IDS = 5
MAX_EVIDENCE_IDS = 10
MAX_ROOT_CAUSES = 3
MAX_RESPONSIBLE_PARTIES = 3
MAX_ACTIONS = 5

# Order statuses
STATUS_DELIVERED = "delivered"
STATUS_CANCELED = "canceled"
STATUS_UNAVAILABLE = "unavailable"

# Multi-agent collaboration settings
MAX_REFLECTION_ATTEMPTS = 2

