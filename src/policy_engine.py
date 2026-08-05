"""PolicyEngine — HÀM TOÀN PHẦN áp dụng bảng 6 rule EC_POLICY_V1 theo đúng
thứ tự ưu tiên README muc 4.

Toàn phần nghĩa là: mọi shape đầu vào (kể cả order không tồn tại, thiếu
timestamp bắt buộc, hay không rule nào khớp) đều trả về một verdict hợp lệ —
không bao giờ raise. Hàng fallthrough được định nghĩa tường minh ở cuối.
"""
from dataclasses import dataclass, field

from . import money
from .config import (ACTION, CONF_HIGH, CONF_LOW, CONF_MID, PARTY, REFUND_BASIS,
                     ROOT_CAUSE)


@dataclass
class Verdict:
    primary_issue: str
    cause_code: str
    action: str
    refund: object                      # Decimal
    case_status: str
    party_type: str = None
    party_ids: list = field(default_factory=list)
    confidence: float = CONF_HIGH
    fallthrough: bool = False
    rule_evaluations: list = field(default_factory=list)


def _refund_for(issue, f):
    basis = REFUND_BASIS[issue]
    if basis == "payment_total":
        return f.payment_total
    if basis == "freight_total":
        return f.freight_total
    return money.ZERO


def evaluate(f):
    """f: CaseFacts -> Verdict. Không bao giờ raise."""
    ev = []

    def note(rule, matched, why=""):
        ev.append({"rule": rule, "matched": bool(matched), "why": why})

    if not f.order_found:
        return _fallthrough(f, ev, reason="order_not_found")

    # --- Ưu tiên 1 & 2: trạng thái đơn + đã thanh toán -----------------------
    m = f.order_status == "canceled" and f.paid
    note("canceled_order_paid", m, "status=%s paid=%s" % (f.order_status, f.paid))
    if m:
        return _build("canceled_order_paid", f, ev)

    m = f.order_status == "unavailable" and f.paid
    note("unavailable_order_paid", m, "status=%s paid=%s" % (f.order_status, f.paid))
    if m:
        return _build("unavailable_order_paid", f, ev)

    # --- Ưu tiên 3 & 4: giao trễ ---------------------------------------------
    late = f.delivered_after_estimate is True
    if late and f.carrier_after_limit is True:
        note("late_delivery_seller", True, "delivered>estimated & carrier>shipping_limit")
        return _build("late_delivery_seller", f, ev)
    note("late_delivery_seller", False,
         "late=%s carrier_after_limit=%s" % (late, f.carrier_after_limit))

    if late and f.carrier_after_limit is False:
        note("late_delivery_logistics", True, "delivered>estimated & carrier<=shipping_limit")
        return _build("late_delivery_logistics", f, ev)
    note("late_delivery_logistics", False,
         "late=%s carrier_after_limit=%s" % (late, f.carrier_after_limit))

    # --- Ưu tiên 5: split payment hợp lệ -------------------------------------
    m = f.payment_row_count >= 2 and f.payment_reconciled
    note("valid_split_payment", m,
         "rows=%d diff=%s" % (f.payment_row_count, f.payment_diff))
    if m:
        return _build("valid_split_payment", f, ev)

    # --- Ưu tiên 6: claim trễ không có cơ sở ---------------------------------
    on_time = f.delivered_after_estimate is False
    m = on_time and f.payment_reconciled
    note("unsupported_late_claim", m,
         "on_time=%s reconciled=%s" % (on_time, f.payment_reconciled))
    if m:
        return _build("unsupported_late_claim", f, ev)

    # --- Fallthrough (không rule nào khớp) -----------------------------------
    return _fallthrough(f, ev, reason="no_rule_matched")


# Field mà TỪNG rule thực sự đọc. Confidence chỉ bị hạ khi field LOAD-BEARING
# của rule thắng bị null — không hạ vì field mà rule đó không hề dùng.
# (Ví dụ: đơn unavailable không có mốc giao hàng là chuyện bình thường,
#  rule chỉ đọc order_status + payment_total nên vẫn là 0.95.)
RULE_NEEDS = {
    "canceled_order_paid":     (),
    "unavailable_order_paid":  (),
    "late_delivery_seller":    ("delivered", "carrier"),
    "late_delivery_logistics": ("delivered", "carrier"),
    "valid_split_payment":     (),
    "unsupported_late_claim":  ("delivered",),
}


def _load_bearing_complete(issue, f):
    needs = RULE_NEEDS[issue]
    if "delivered" in needs and f.null_delivered:
        return False
    if "carrier" in needs and f.null_carrier:
        return False
    # guard so-chuỗi vs so-datetime chỉ liên quan khi rule có dùng so sánh thời gian
    if needs and not f.guard_ok:
        return False
    return True


def _build(issue, f, ev):
    refund = _refund_for(issue, f)
    party = PARTY[issue]
    ptype, pids = None, []
    if party is not None:
        ptype, fixed_id = party
        if fixed_id is None:
            pids = list(f.late_seller_ids) or list(f.seller_ids)
        else:
            pids = [fixed_id]

    # DECISION: case_status = action_required KHI VÀ CHỈ KHI refund > 0.
    # Xử lý nghịch lý zero-freight (late nhưng freight_total = 0 -> no_action).
    status = "action_required" if refund > money.ZERO else "no_action"

    conf = CONF_HIGH if _load_bearing_complete(issue, f) else CONF_MID

    return Verdict(
        primary_issue=issue,
        cause_code=ROOT_CAUSE[issue],
        action=ACTION[issue],
        refund=refund,
        case_status=status,
        party_type=ptype,
        party_ids=pids,
        confidence=conf,
        fallthrough=False,
        rule_evaluations=ev,
    )


def _fallthrough(f, ev, reason):
    """Hàng mặc định: shape unsupported_late_claim, no_action, refund 0, tier thấp."""
    ev.append({"rule": "__fallthrough__", "matched": True, "why": reason})
    return Verdict(
        primary_issue="unsupported_late_claim",
        cause_code=ROOT_CAUSE["unsupported_late_claim"],
        action=ACTION["unsupported_late_claim"],
        refund=money.ZERO,
        case_status="no_action",
        party_type=None,
        party_ids=[],
        confidence=CONF_LOW,
        fallthrough=True,
        rule_evaluations=ev,
    )
