"""AnswerCompiler — sinh TOÀN BỘ field được chấm điểm từ bảng tra cứu thuần code.

Không LLM nào được viết vào output. Entities / evidence / RCA / actions
(= 60% rubric) đều là tra bảng theo (primary_issue x shape). Model chỉ đóng góp
agreement bit dùng cho audit, không đổi nội dung.

Xem architecture.md muc 1.4 (bảng single-writer).
"""
from . import money
from .config import (CAP_ACTIONS, CAP_CAUSES, CAP_ENTITY, CAP_EVIDENCE,
                     CAP_PARTIES)


# --- ENTITY_TEMPLATE ---------------------------------------------------------
# DECISION: affected_entities mang nghĩa "bị ảnh hưởng" (mô tả), nên với mọi
# issue ta liệt kê item/seller của order nếu tồn tại. Riêng late_delivery_seller
# thu hẹp về đúng item/seller vi phạm (đó mới là bên chịu trách nhiệm).
def build_entities(issue, f):
    if issue == "late_delivery_seller":
        item_nos = f.late_item_ids or f.item_ids
        seller_ids = f.late_seller_ids or f.seller_ids
    else:
        item_nos = f.item_ids
        seller_ids = f.seller_ids

    return {
        "order_ids": [f.order_id][:CAP_ENTITY] if f.order_found else [],
        "item_ids": ["%s:%s" % (f.order_id, n) for n in item_nos][:CAP_ENTITY],
        "seller_ids": list(seller_ids)[:CAP_ENTITY],
        "payment_ids": ["%s:%s" % (f.order_id, s) for s in f.payment_seqs][:CAP_ENTITY],
    }


# --- EVIDENCE_RECIPE ---------------------------------------------------------
# DECISION: evidence = các dòng dữ liệu CHỐNG ĐỠ kết luận. seller: chỉ xuất hiện
# khi seller là bên chịu trách nhiệm (late_delivery_seller) — tránh false
# positive khi lỗi thuộc platform/logistics.
_SELLER_EVIDENCE_ISSUES = {"late_delivery_seller"}


def build_evidence(issue, f, verdict, entities):
    order_ev = ["order:%s" % f.order_id] if f.order_found else []
    policy_ev = ["policy:%s" % verdict.cause_code]

    seller_ev = []
    if issue in _SELLER_EVIDENCE_ISSUES:
        seller_ev = ["seller:%s" % s for s in entities["seller_ids"]][:CAP_PARTIES]

    item_ev = ["item:%s" % e for e in entities["item_ids"]]
    pay_ev = ["payment:%s" % e for e in entities["payment_ids"]]

    reserved = len(order_ev) + len(policy_ev) + len(seller_ev)
    budget = max(0, CAP_EVIDENCE - reserved)

    # chia đều budget cho item/payment, phần dư trả lại cho bên còn thiếu
    n_item = min(len(item_ev), (budget + 1) // 2)
    n_pay = min(len(pay_ev), budget - n_item)
    n_item = min(len(item_ev), budget - n_pay)

    ev = order_ev + item_ev[:n_item] + pay_ev[:n_pay] + seller_ev + policy_ev
    return ev[:CAP_EVIDENCE]


# --- Compile toàn bộ output --------------------------------------------------
def compile_output(case_id, f, verdict):
    entities = build_entities(verdict.primary_issue, f)
    evidence = build_evidence(verdict.primary_issue, f, verdict, entities)

    parties = []
    if verdict.party_type is not None:
        parties = [{"party_type": verdict.party_type, "party_id": pid}
                   for pid in verdict.party_ids][:CAP_PARTIES]

    return {
        "case_id": case_id,
        "assessment": {
            "primary_issue": verdict.primary_issue,
            "case_status": verdict.case_status,
            "confidence": verdict.confidence,
        },
        "affected_entities": entities,
        "root_cause_analysis": {
            "ranked_causes": [{"cause_code": verdict.cause_code, "rank": 1}][:CAP_CAUSES],
            "responsible_parties": parties,
        },
        "evidence_ids": evidence,
        "financial_resolution": {
            "currency": "BRL",
            "item_total_brl": money.to_brl(f.item_total),
            "freight_total_brl": money.to_brl(f.freight_total),
            "payment_total_brl": money.to_brl(f.payment_total),
            "recommended_refund_brl": money.to_brl(verdict.refund),
        },
        "resolution_actions": [verdict.action][:CAP_ACTIONS],
    }
