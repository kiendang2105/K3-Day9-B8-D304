"""audit.py — replayer thuần code, chạy BẮT BUỘC trước khi đóng zip.

Ba việc:
  1. Re-derive lại toàn bộ 50 output từ CSV + input (đi lại đúng đường code
     facts -> engine -> compiler) và so từng field với file trong output/.
     Bắt được: file cũ lẫn run mới, sửa tay, corruption hậu kỳ, typo bảng compiler.
  2. Kiểm tra trace.jsonl well-formed, seq không thủng, và output_sha256 ghi
     trong trace khớp sha thật của file output.
  3. In bảng RỦI RO xếp hạng để soi bằng mắt đúng chỗ trong thời gian còn lại.

Exit code != 0 -> make_submission.py từ chối đóng zip.
"""
import glob
import hashlib
import json
import os
import sys

from src import gate as gate_mod
from src.compiler import compile_output
from src.facts import build_facts
from src.indexer import OlistIndex
from src.policy_engine import evaluate

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(ROOT, "output")
IN_DIR = os.path.join(ROOT, "input")
LOG_DIR = os.path.join(ROOT, "logging")

EXPECTED_DIST = {
    "canceled_order_paid": 8, "unavailable_order_paid": 8,
    "late_delivery_seller": 8, "late_delivery_logistics": 8,
    "valid_split_payment": 9, "unsupported_late_claim": 9,
}


def sha256_file(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def main():
    errors, warnings, risks = [], [], []
    index = OlistIndex()

    inputs = sorted(glob.glob(os.path.join(IN_DIR, "EC_*.json")))
    expected_ids = [os.path.basename(p)[:-5] for p in inputs]

    # --- 1. đúng 50 file, đúng tên -------------------------------------------
    present = sorted(os.path.basename(p)[:-5]
                     for p in glob.glob(os.path.join(OUT_DIR, "EC_*.json")))
    if present != expected_ids:
        errors.append("output/ không khớp input/: thiếu %s, thừa %s"
                      % (set(expected_ids) - set(present), set(present) - set(expected_ids)))
    extra = [os.path.basename(p) for p in glob.glob(os.path.join(OUT_DIR, "*"))
             if not os.path.basename(p).startswith("EC_")
             or not p.endswith(".json")]
    extra = [x for x in extra if x != ".gitkeep"]
    if extra:
        warnings.append("file lạ trong output/ (sẽ bị loại khỏi zip): %s" % extra)

    # --- 2. replay từng case --------------------------------------------------
    dist = {}
    for ip in inputs:
        with open(ip, encoding="utf-8") as f:
            case = json.load(f)
        cid = case["case_id"]
        oid = case["customer_request"]["claimed_order_id"]
        op = os.path.join(OUT_DIR, cid + ".json")
        if not os.path.exists(op):
            errors.append("%s: thiếu file output" % cid)
            continue
        with open(op, encoding="utf-8") as f:
            actual = json.load(f)

        f_ = build_facts(cid, oid, index)
        v = evaluate(f_)
        expect = compile_output(cid, f_, v)
        expect["assessment"]["confidence"] = actual["assessment"].get("confidence")

        if expect != actual:
            diff = [k for k in set(expect) | set(actual) if expect.get(k) != actual.get(k)]
            errors.append("%s: output KHÁC bản replay ở field %s" % (cid, diff))

        gerr = gate_mod.validate(actual, index)
        if gerr:
            errors.append("%s: gate fail khi audit: %s" % (cid, gerr[:3]))

        issue = actual["assessment"]["primary_issue"]
        dist[issue] = dist.get(issue, 0) + 1

        # --- cờ rủi ro ------------------------------------------------------
        fin = actual["financial_resolution"]
        conf = actual["assessment"]["confidence"]
        r = []
        if v.fallthrough:
            r.append("FALLTHROUGH")
        if conf is None or conf < 0.95:
            r.append("conf=%s" % conf)
        if fin["recommended_refund_brl"] > fin["payment_total_brl"] + 0.001:
            r.append("refund>payment")
        if (issue.startswith("late_delivery") and fin["freight_total_brl"] == 0.0):
            r.append("late nhưng freight=0")
        if not actual["affected_entities"]["order_ids"]:
            r.append("order_ids rỗng")
        if not f_.guard_ok:
            r.append("guard so-chuỗi lệch")
        if f_.multi_seller:
            r.append("multi-seller")
        if f_.no_items and issue not in ("canceled_order_paid", "unavailable_order_paid"):
            r.append("no_items trên issue cần item")
        if r:
            risks.append((cid, issue, r))

    # --- 3. phân bố ----------------------------------------------------------
    if dist != EXPECTED_DIST:
        warnings.append("phân bố issue %s khác kỳ vọng %s" % (dist, EXPECTED_DIST))

    # --- 4. trace ------------------------------------------------------------
    tp = os.path.join(LOG_DIR, "trace.jsonl")
    if not os.path.exists(tp) or os.path.getsize(tp) == 0:
        errors.append("logging/trace.jsonl thiếu hoặc rỗng")
    else:
        seen_cases, last_seq, n_ballots, n_handoffs, n_spans = set(), {}, 0, 0, 0
        with open(tp, encoding="utf-8") as f:
            for ln, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    errors.append("trace.jsonl dòng %d không phải JSON hợp lệ" % ln)
                    continue
                cid = rec.get("case_id")
                if cid:
                    seen_cases.add(cid)
                    prev = last_seq.get(cid)
                    if prev is not None and rec["seq"] != prev + 1:
                        errors.append("trace seq thủng ở %s: %s -> %s"
                                      % (cid, prev, rec["seq"]))
                    last_seq[cid] = rec["seq"]
                ev = rec.get("event")
                n_ballots += ev == "ballot"
                n_handoffs += ev == "handoff"
                n_spans += ev == "agent_span"
                if ev == "case_end":
                    op = os.path.join(OUT_DIR, cid + ".json")
                    if os.path.exists(op) and sha256_file(op) != rec.get("output_sha256"):
                        errors.append("%s: output_sha256 trong trace KHÔNG khớp file" % cid)
        missing = set(expected_ids) - seen_cases
        if missing:
            errors.append("trace thiếu case: %s" % sorted(missing))
        if n_ballots == 0:
            warnings.append("trace không có ballot nào -> chưa chạy lớp agent thật "
                            "(rủi ro mất điểm kiến trúc)")
        print("trace: %d case, %d agent_span, %d ballot, %d handoff"
              % (len(seen_cases), n_spans, n_ballots, n_handoffs))

    # --- 5. metadata ---------------------------------------------------------
    mp = os.path.join(LOG_DIR, "metadata.json")
    if not os.path.exists(mp) or os.path.getsize(mp) == 0:
        errors.append("logging/metadata.json thiếu hoặc rỗng")
    else:
        with open(mp, encoding="utf-8") as f:
            meta = json.load(f)
        for m in meta.get("models", []):
            if m["params_b"] > 10.0:
                errors.append("model vượt 10B trong metadata: %s" % m)
        if not meta.get("models"):
            errors.append("metadata.json không khai model nào")

    # --- báo cáo -------------------------------------------------------------
    print("\n=== PHÂN BỐ ===")
    for k in sorted(dist):
        flag = "" if dist[k] == EXPECTED_DIST.get(k) else "  <-- lệch kỳ vọng"
        print("  %-26s %d%s" % (k, dist[k], flag))

    print("\n=== BẢNG RỦI RO (%d case cần soi) ===" % len(risks))
    for cid, issue, r in sorted(risks, key=lambda x: -len(x[2])):
        print("  %s  %-24s %s" % (cid, issue, ", ".join(r)))
    if not risks:
        print("  (không có case nào bị gắn cờ)")

    if warnings:
        print("\n=== CẢNH BÁO ===")
        for w in warnings:
            print("  ! %s" % w)

    if errors:
        print("\n=== LỖI (chặn đóng zip) ===")
        for e in errors:
            print("  X %s" % e)
        print("\nAUDIT FAILED: %d lỗi" % len(errors))
        return 1

    print("\nAUDIT PASSED — 50/50 case replay khớp, gate sạch, trace nhất quán.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
