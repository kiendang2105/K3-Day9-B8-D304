"""SubmissionGate — tầng chặn hard-gate cuối cùng trước khi ghi file.

5 lớp kiểm tra, tất cả bằng code (architecture.md muc 4, check #3-#6):
  1. schema + kiểu dữ liệu + enum
  2. cardinality caps 5/10/3/3/5 và confidence trong [0,1]
  3. evidence grammar + TỒN TẠI THẬT trong CSV index
  4. ràng buộc chéo field (case_status <-> refund, policy evidence <-> cause)
  5. chuẩn hoá số tiền (2 chữ số)

Fail bất kỳ lớp nào -> trả về output tối thiểu hợp schema (never-empty), không
bao giờ để một case thiếu file.
"""
import re

from .config import (CAP_ACTIONS, CAP_CAUSES, CAP_ENTITY, CAP_EVIDENCE,
                     CAP_PARTIES, ISSUES, VALID_ACTIONS, VALID_CAUSES,
                     VALID_PARTY_TYPES, VALID_STATUS)

RE_ORDER = re.compile(r"^order:([0-9a-f]{32})$")
RE_ITEM = re.compile(r"^item:([0-9a-f]{32}):(\d+)$")
RE_PAYMENT = re.compile(r"^payment:([0-9a-f]{32}):(\d+)$")
RE_SELLER = re.compile(r"^seller:([0-9a-f]{32})$")
RE_POLICY = re.compile(r"^policy:([A-Z_]+)$")
RE_ENTITY_PAIR = re.compile(r"^([0-9a-f]{32}):(\d+)$")


def validate(out, index):
    """Trả list lỗi (rỗng = pass)."""
    e = []

    if not isinstance(out.get("case_id"), str) or not out["case_id"]:
        e.append("case_id missing")

    a = out.get("assessment") or {}
    if a.get("primary_issue") not in ISSUES:
        e.append("primary_issue invalid: %r" % a.get("primary_issue"))
    if a.get("case_status") not in VALID_STATUS:
        e.append("case_status invalid: %r" % a.get("case_status"))
    c = a.get("confidence")
    if not isinstance(c, (int, float)) or isinstance(c, bool) or not (0.0 <= c <= 1.0):
        e.append("confidence out of range: %r" % c)

    ent = out.get("affected_entities") or {}
    for k in ("order_ids", "item_ids", "seller_ids", "payment_ids"):
        v = ent.get(k)
        if not isinstance(v, list):
            e.append("%s not a list" % k)
            continue
        if len(v) > CAP_ENTITY:
            e.append("%s exceeds cap %d" % (k, CAP_ENTITY))

    for oid in ent.get("order_ids", []):
        if not index.has_order(oid):
            e.append("order_id not in CSV: %s" % oid)
    for pair in ent.get("item_ids", []):
        m = RE_ENTITY_PAIR.match(pair or "")
        if not m:
            e.append("item_id malformed: %r" % pair)
        elif not index.has_item(m.group(1), m.group(2)):
            e.append("item_id not in CSV: %s" % pair)
    for pair in ent.get("payment_ids", []):
        m = RE_ENTITY_PAIR.match(pair or "")
        if not m:
            e.append("payment_id malformed: %r" % pair)
        elif not index.has_payment(m.group(1), m.group(2)):
            e.append("payment_id not in CSV: %s" % pair)
    for sid in ent.get("seller_ids", []):
        if not index.has_seller(sid):
            e.append("seller_id not in CSV: %s" % sid)

    rca = out.get("root_cause_analysis") or {}
    causes = rca.get("ranked_causes") or []
    if not causes:
        e.append("ranked_causes empty")
    if len(causes) > CAP_CAUSES:
        e.append("ranked_causes exceeds cap")
    for cc in causes:
        if cc.get("cause_code") not in VALID_CAUSES:
            e.append("cause_code invalid: %r" % cc.get("cause_code"))
        if not isinstance(cc.get("rank"), int):
            e.append("rank not int")

    parties = rca.get("responsible_parties") or []
    if len(parties) > CAP_PARTIES:
        e.append("responsible_parties exceeds cap")
    for p in parties:
        if p.get("party_type") not in VALID_PARTY_TYPES:
            e.append("party_type invalid: %r" % p.get("party_type"))
        if not isinstance(p.get("party_id"), str) or not p["party_id"]:
            e.append("party_id invalid")

    ev = out.get("evidence_ids") or []
    if len(ev) > CAP_EVIDENCE:
        e.append("evidence exceeds cap %d" % CAP_EVIDENCE)
    if not ev:
        e.append("evidence empty")
    for x in ev:
        m = RE_ORDER.match(x or "")
        if m:
            if not index.has_order(m.group(1)):
                e.append("evidence order not in CSV: %s" % x)
            continue
        m = RE_ITEM.match(x or "")
        if m:
            if not index.has_item(m.group(1), m.group(2)):
                e.append("evidence item not in CSV: %s" % x)
            continue
        m = RE_PAYMENT.match(x or "")
        if m:
            if not index.has_payment(m.group(1), m.group(2)):
                e.append("evidence payment not in CSV: %s" % x)
            continue
        m = RE_SELLER.match(x or "")
        if m:
            if not index.has_seller(m.group(1)):
                e.append("evidence seller not in CSV: %s" % x)
            continue
        m = RE_POLICY.match(x or "")
        if m:
            if m.group(1) not in VALID_CAUSES:
                e.append("evidence policy code invalid: %s" % x)
            continue
        e.append("evidence malformed: %r" % x)

    fin = out.get("financial_resolution") or {}
    if fin.get("currency") != "BRL":
        e.append("currency != BRL")
    for k in ("item_total_brl", "freight_total_brl", "payment_total_brl",
              "recommended_refund_brl"):
        v = fin.get(k)
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            e.append("%s not numeric: %r" % (k, v))
        elif round(float(v), 2) != float(v):
            e.append("%s not rounded to 2dp: %r" % (k, v))

    acts = out.get("resolution_actions") or []
    if not acts:
        e.append("resolution_actions empty")
    if len(acts) > CAP_ACTIONS:
        e.append("resolution_actions exceeds cap")
    for x in acts:
        if x not in VALID_ACTIONS:
            e.append("action invalid: %r" % x)

    # --- ràng buộc chéo ------------------------------------------------------
    refund = fin.get("recommended_refund_brl")
    if isinstance(refund, (int, float)) and a.get("case_status") in VALID_STATUS:
        want = "action_required" if float(refund) > 0 else "no_action"
        if a["case_status"] != want:
            e.append("case_status %s inconsistent with refund %s"
                     % (a["case_status"], refund))
    if causes and causes[0].get("cause_code"):
        need = "policy:%s" % causes[0]["cause_code"]
        if need not in ev:
            e.append("evidence missing %s" % need)

    return e


def minimal_output(case_id, order_id=None, index=None):
    """Never-empty fallback: hợp schema tuyệt đối, điểm thấp còn hơn 0."""
    has_order = bool(order_id) and index is not None and index.has_order(order_id)
    return {
        "case_id": case_id,
        "assessment": {
            "primary_issue": "unsupported_late_claim",
            "case_status": "no_action",
            "confidence": 0.60,
        },
        "affected_entities": {
            "order_ids": [order_id] if has_order else [],
            "item_ids": [],
            "seller_ids": [],
            "payment_ids": [],
        },
        "root_cause_analysis": {
            "ranked_causes": [{"cause_code": "DELIVERY_WITHIN_ESTIMATE", "rank": 1}],
            "responsible_parties": [],
        },
        "evidence_ids": (["order:%s" % order_id] if has_order else [])
                        + ["policy:DELIVERY_WITHIN_ESTIMATE"],
        "financial_resolution": {
            "currency": "BRL",
            "item_total_brl": 0.0,
            "freight_total_brl": 0.0,
            "payment_total_brl": 0.0,
            "recommended_refund_brl": 0.0,
        },
        "resolution_actions": ["reject_late_refund"],
    }
