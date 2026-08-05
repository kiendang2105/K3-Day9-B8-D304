"""Comparator + shape classifier: mọi so sánh timestamp và mọi phép tiền đều
được CODE thực hiện tại đây. Agent chỉ nhận lại boolean + margin, không bao giờ
tự so chuỗi timestamp hay tự cộng tiền.

Xem architecture.md muc 4, check #8 (comparator) và #9 (NO_ITEMS).
"""
from dataclasses import dataclass, field
from datetime import datetime

from . import money
from .config import PAYMENT_TOLERANCE

TS_FMT = "%Y-%m-%d %H:%M:%S"


def _blank(s):
    return s is None or str(s).strip() == ""


def _parse_ts(s):
    """Parse timestamp CSV; trả None nếu rỗng hoặc format lạ."""
    if _blank(s):
        return None
    try:
        return datetime.strptime(str(s).strip(), TS_FMT)
    except ValueError:
        return None


def _cmp_strings(a, b):
    """So sánh trực tiếp trên chuỗi CSV (README muc 2: không đổi timezone).

    Trả (gt, guard_ok): gt = a > b theo chuỗi; guard_ok = kết quả so chuỗi trùng
    với kết quả so datetime đã parse. guard_ok=False -> hạ confidence xuống MID.
    """
    if _blank(a) or _blank(b):
        return None, True
    lex = str(a).strip() > str(b).strip()
    da, db = _parse_ts(a), _parse_ts(b)
    if da is None or db is None:
        return lex, False
    return lex, (lex == (da > db))


@dataclass
class CaseFacts:
    case_id: str
    order_id: str

    order_found: bool = False
    order_status: str = ""

    # shape flags
    no_items: bool = False
    multi_payment: bool = False
    multi_seller: bool = False
    null_delivered: bool = False
    null_carrier: bool = False
    guard_ok: bool = True

    # tiền (Decimal)
    item_total: object = money.ZERO
    freight_total: object = money.ZERO
    payment_total: object = money.ZERO
    payment_diff: object = money.ZERO     # payment_total - (item + freight)

    # boolean quyết định
    paid: bool = False
    delivered_after_estimate: bool = None      # None = không xác định (thiếu mốc)
    carrier_after_limit: bool = None
    payment_reconciled: bool = False
    payment_row_count: int = 0

    # entity thô
    item_ids: list = field(default_factory=list)        # ["1", "2"]
    seller_ids: list = field(default_factory=list)      # unique, giữ thứ tự item
    payment_seqs: list = field(default_factory=list)    # ["1", "2"]
    late_seller_ids: list = field(default_factory=list) # seller bàn giao quá hạn
    late_item_ids: list = field(default_factory=list)   # item của seller vi phạm

    # provenance / audit
    notes: list = field(default_factory=list)

    # chuỗi timestamp thô — CHỈ Delivery Agent được nhận (least privilege)
    _delivered_raw: str = ""
    _estimated_raw: str = ""
    _carrier_raw: str = ""
    _limit_raw: list = field(default_factory=list)

    # Ghi chú: tính "đủ facts" phụ thuộc rule nào thắng, nên nó nằm ở
    # policy_engine._load_bearing_complete() chứ không phải thuộc tính chung ở đây.


def build_facts(case_id, order_id, index):
    f = CaseFacts(case_id=case_id, order_id=order_id)
    o = index.order(order_id)
    if o is None:
        f.notes.append("order_not_found")
        return f

    f.order_found = True
    f.order_status = o["order_status"]

    items = index.order_items(order_id)
    pays = index.order_payments(order_id)

    f.no_items = len(items) == 0
    f.item_ids = [i["order_item_id"] for i in items]
    seen = []
    for i in items:
        if i["seller_id"] not in seen:
            seen.append(i["seller_id"])
    f.seller_ids = seen
    f.multi_seller = len(seen) > 1

    f.payment_seqs = [p["payment_sequential"] for p in pays]
    f.payment_row_count = len(pays)
    f.multi_payment = len(pays) >= 2

    f.item_total = money.total(money.parse(i["price"]) for i in items)
    f.freight_total = money.total(money.parse(i["freight_value"]) for i in items)
    f.payment_total = money.total(money.parse(p["payment_value"]) for p in pays)
    f.payment_diff = f.payment_total - (f.item_total + f.freight_total)
    f.paid = f.payment_total > money.ZERO
    f.payment_reconciled = abs(f.payment_diff) <= PAYMENT_TOLERANCE

    delivered = o["order_delivered_customer_date"]
    carrier = o["order_delivered_carrier_date"]
    estimated = o["order_estimated_delivery_date"]
    f.null_delivered = _blank(delivered)
    f.null_carrier = _blank(carrier)
    f._delivered_raw = "" if _blank(delivered) else str(delivered).strip()
    f._estimated_raw = "" if _blank(estimated) else str(estimated).strip()
    f._carrier_raw = "" if _blank(carrier) else str(carrier).strip()
    f._limit_raw = [i["shipping_limit_date"] for i in items]

    gt, guard = _cmp_strings(delivered, estimated)
    f.delivered_after_estimate = gt
    if not guard:
        f.guard_ok = False
        f.notes.append("guard_mismatch:delivered_vs_estimated")

    # Seller bàn giao muộn nếu carrier_date > shipping_limit_date của item seller đó.
    # DECISION: bằng nhau = KHÔNG muộn (dùng strict '>').
    if not f.null_carrier:
        late_sellers, late_items = [], []
        any_cmp = False
        for i in items:
            gt_i, guard_i = _cmp_strings(carrier, i["shipping_limit_date"])
            if gt_i is None:
                continue
            any_cmp = True
            if not guard_i:
                f.guard_ok = False
                f.notes.append("guard_mismatch:carrier_vs_limit:item_%s" % i["order_item_id"])
            if gt_i:
                late_items.append(i["order_item_id"])
                if i["seller_id"] not in late_sellers:
                    late_sellers.append(i["seller_id"])
        f.late_seller_ids = late_sellers
        f.late_item_ids = late_items
        f.carrier_after_limit = bool(late_sellers) if any_cmp else None
    else:
        f.carrier_after_limit = None

    return f
