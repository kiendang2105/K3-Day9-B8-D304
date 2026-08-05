"""Golden tests: ranh giới từng rule + THỨ TỰ ƯU TIÊN CHÉO giữa các rule.

Bug thứ tự ưu tiên qua mặt được mọi golden đơn-rule nhưng làm hỏng nhiều cụm
case cùng lúc, nên phần cross-rule ở dưới là bắt buộc.

    python -m pytest tests/ -q
"""
import os
import sys
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.compiler import compile_output          # noqa: E402
from src.facts import CaseFacts                  # noqa: E402
from src.policy_engine import evaluate           # noqa: E402

OID = "a" * 32
SID = "b" * 32


def mk(**kw):
    """CaseFacts tổng hợp; mặc định = đơn delivered đúng hạn, 1 item, 1 payment."""
    f = CaseFacts(case_id="T", order_id=OID)
    f.order_found = True
    f.order_status = "delivered"
    f.item_total = Decimal("100.00")
    f.freight_total = Decimal("15.00")
    f.payment_total = Decimal("115.00")
    f.payment_diff = f.payment_total - (f.item_total + f.freight_total)
    f.paid = True
    f.payment_reconciled = abs(f.payment_diff) <= Decimal("0.10")
    f.payment_row_count = 1
    f.item_ids = ["1"]
    f.seller_ids = [SID]
    f.payment_seqs = ["1"]
    f.delivered_after_estimate = False
    f.carrier_after_limit = False
    for k, v in kw.items():
        setattr(f, k, v)
    if "payment_total" in kw or "item_total" in kw or "freight_total" in kw:
        f.payment_diff = f.payment_total - (f.item_total + f.freight_total)
        f.payment_reconciled = abs(f.payment_diff) <= Decimal("0.10")
        f.paid = f.payment_total > 0
    return f


# --- Ranh giới từng rule -----------------------------------------------------
def test_delivered_equals_estimated_is_not_late():
    """delivered == estimated -> KHÔNG trễ (dùng strict '>')."""
    f = mk(delivered_after_estimate=False)
    assert evaluate(f).primary_issue == "unsupported_late_claim"


def test_carrier_equals_limit_is_logistics_not_seller():
    """carrier == shipping_limit -> seller KHÔNG muộn -> lỗi thuộc logistics."""
    f = mk(delivered_after_estimate=True, carrier_after_limit=False)
    assert evaluate(f).primary_issue == "late_delivery_logistics"


def test_carrier_after_limit_is_seller():
    f = mk(delivered_after_estimate=True, carrier_after_limit=True,
           late_seller_ids=[SID], late_item_ids=["1"])
    v = evaluate(f)
    assert v.primary_issue == "late_delivery_seller"
    assert v.party_type == "seller" and v.party_ids == [SID]


def test_tolerance_exactly_010_is_reconciled():
    """|diff| == 0.10 -> KHỚP (inclusive)."""
    f = mk(payment_total=Decimal("115.10"), payment_row_count=2, payment_seqs=["1", "2"])
    assert f.payment_reconciled is True
    assert evaluate(f).primary_issue == "valid_split_payment"


def test_tolerance_011_is_not_reconciled():
    f = mk(payment_total=Decimal("115.11"), payment_row_count=2, payment_seqs=["1", "2"])
    assert f.payment_reconciled is False
    assert evaluate(f).primary_issue == "unsupported_late_claim" and evaluate(f).fallthrough


def test_canceled_with_zero_payment_does_not_fire():
    """canceled nhưng chưa trả tiền -> KHÔNG phải canceled_order_paid."""
    f = mk(order_status="canceled", payment_total=Decimal("0.00"),
           delivered_after_estimate=None)
    v = evaluate(f)
    assert v.primary_issue != "canceled_order_paid"
    assert v.fallthrough is True


# --- THỨ TỰ ƯU TIÊN CHÉO RULE (bắt bug ordering) -----------------------------
def test_priority_late_beats_split_payment():
    """Giao trễ + 2 payment khớp -> phải là late_*, KHÔNG phải valid_split_payment."""
    f = mk(delivered_after_estimate=True, carrier_after_limit=True,
           late_seller_ids=[SID], late_item_ids=["1"],
           payment_row_count=2, payment_seqs=["1", "2"])
    assert evaluate(f).primary_issue == "late_delivery_seller"


def test_priority_canceled_beats_late():
    """canceled + đã trả tiền + giao trễ -> canceled_order_paid thắng."""
    f = mk(order_status="canceled", delivered_after_estimate=True,
           carrier_after_limit=True, late_seller_ids=[SID])
    assert evaluate(f).primary_issue == "canceled_order_paid"


def test_priority_unavailable_beats_split_payment():
    f = mk(order_status="unavailable", payment_row_count=2, payment_seqs=["1", "2"],
           delivered_after_estimate=None, carrier_after_limit=None)
    assert evaluate(f).primary_issue == "unavailable_order_paid"


def test_priority_split_beats_unsupported_claim():
    """Đúng hạn + 2 payment khớp -> valid_split_payment, không phải unsupported."""
    f = mk(payment_row_count=2, payment_seqs=["1", "2"])
    assert evaluate(f).primary_issue == "valid_split_payment"


# --- Tiền + case_status ------------------------------------------------------
def test_refund_canceled_is_full_payment():
    f = mk(order_status="canceled", payment_total=Decimal("1191.50"),
           delivered_after_estimate=None)
    v = evaluate(f)
    assert v.refund == Decimal("1191.50") and v.case_status == "action_required"


def test_zero_freight_late_yields_no_action():
    """Nghịch lý zero-freight: late nhưng freight=0 -> refund 0 -> no_action."""
    f = mk(delivered_after_estimate=True, carrier_after_limit=True,
           late_seller_ids=[SID], freight_total=Decimal("0.00"))
    v = evaluate(f)
    assert v.refund == Decimal("0.00")
    assert v.case_status == "no_action"
    assert v.action == "refund_freight"     # action vẫn theo bảng quy tắc


def test_no_items_totals_zero_and_empty_entities():
    f = mk(order_status="unavailable", no_items=True, item_ids=[], seller_ids=[],
           item_total=Decimal("0"), freight_total=Decimal("0"),
           payment_total=Decimal("50.00"), delivered_after_estimate=None)
    out = compile_output("T", f, evaluate(f))
    assert out["affected_entities"]["item_ids"] == []
    assert out["affected_entities"]["seller_ids"] == []
    assert out["financial_resolution"]["item_total_brl"] == 0.0
    assert out["financial_resolution"]["freight_total_brl"] == 0.0


def test_engine_is_total_function():
    """Mọi shape kỳ quặc đều trả verdict hợp lệ, không raise."""
    for f in [CaseFacts(case_id="T", order_id=OID),                       # order không tồn tại
              mk(delivered_after_estimate=None, carrier_after_limit=None,
                 payment_total=Decimal("999.99")),                         # thiếu mốc + lệch tiền
              mk(order_status="shipped", delivered_after_estimate=None)]:
        v = evaluate(f)
        assert v.primary_issue and v.cause_code and v.action
        assert v.case_status in ("action_required", "no_action")


# --- Worked example muc 6 README: khoá chặt hình dạng output -----------------
def test_readme_worked_example_shape():
    f = mk(delivered_after_estimate=True, carrier_after_limit=True,
           late_seller_ids=[SID], late_item_ids=["1"])
    out = compile_output("EC_001", f, evaluate(f))

    assert list(out.keys()) == ["case_id", "assessment", "affected_entities",
                                "root_cause_analysis", "evidence_ids",
                                "financial_resolution", "resolution_actions"]
    # entity dùng dạng "<order_id>:1"; evidence dùng dạng "item:<order_id>:1"
    assert out["affected_entities"]["item_ids"] == ["%s:1" % OID]
    assert out["affected_entities"]["payment_ids"] == ["%s:1" % OID]
    assert out["evidence_ids"] == [
        "order:%s" % OID,
        "item:%s:1" % OID,
        "payment:%s:1" % OID,
        "seller:%s" % SID,
        "policy:SELLER_HANDOFF_AFTER_LIMIT",
    ]
    assert out["financial_resolution"] == {
        "currency": "BRL", "item_total_brl": 100.0, "freight_total_brl": 15.0,
        "payment_total_brl": 115.0, "recommended_refund_brl": 15.0,
    }
    assert out["resolution_actions"] == ["refund_freight"]
    assert out["root_cause_analysis"]["ranked_causes"] == [
        {"cause_code": "SELLER_HANDOFF_AFTER_LIMIT", "rank": 1}]


# --- Cap ---------------------------------------------------------------------
def test_caps_enforced():
    f = mk(item_ids=[str(i) for i in range(1, 9)],
           payment_seqs=[str(i) for i in range(1, 9)],
           seller_ids=[SID, "c" * 32, "d" * 32, "e" * 32, "f" * 32, "0" * 32],
           delivered_after_estimate=True, carrier_after_limit=False)
    out = compile_output("T", f, evaluate(f))
    assert len(out["affected_entities"]["item_ids"]) <= 5
    assert len(out["affected_entities"]["seller_ids"]) <= 5
    assert len(out["affected_entities"]["payment_ids"]) <= 5
    assert len(out["evidence_ids"]) <= 10
