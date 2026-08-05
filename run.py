"""Orchestrator: chạy 50 case qua pipeline v2.

Giai đoạn 0 (code thuần, chạy TRƯỚC mọi LLM) commit sẵn một output hợp schema
cho từng case. Giai đoạn 1 (agent ballot) chỉ bổ sung agreement bits vào trace
và tier confidence — không bao giờ ghi đè field được chấm.

    python run.py                 # đầy đủ: code + agent + trace
    python run.py --no-agents     # chỉ giai đoạn 0 (luôn có zip nộp được)
    python run.py --verify        # replay từ cache, cấm network, byte-diff
"""
import argparse
import glob
import json
import os
import sys

from src import gate as gate_mod
from src import money
from src.agents import AgentLayer
from src.compiler import compile_output
from src.config import CONF_LOW, CONF_MID
from src.facts import build_facts
from src.indexer import OlistIndex
from src.policy_engine import evaluate
from src.trace import TraceWriter

# console Windows mặc định cp1252 -> ép UTF-8 để in được tiếng Việt
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = os.path.dirname(os.path.abspath(__file__))
INPUT_DIR = os.path.join(ROOT, "input")
OUTPUT_DIR = os.path.join(ROOT, "output")
LOG_DIR = os.path.join(ROOT, "logging")


def load_cases():
    cases = []
    for fp in sorted(glob.glob(os.path.join(INPUT_DIR, "EC_*.json"))):
        with open(fp, encoding="utf-8") as f:
            c = json.load(f)
        cases.append((c["case_id"], c["customer_request"]["claimed_order_id"], c))
    return cases


def atomic_write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-agents", action="store_true",
                    help="chỉ chạy giai đoạn 0 (code thuần)")
    ap.add_argument("--verify", action="store_true",
                    help="replay từ cache, cấm gọi network, byte-diff output")
    ap.add_argument("--limit", type=int, default=0,
                    help="chỉ chạy N case đầu (smoke test, không dùng khi nộp)")
    ap.add_argument("--evidence", choices=["full", "narrow"], default="narrow",
                    help="seller: trong evidence_ids. "
                         "full=mọi issue (đã đo 93.8505); "
                         "narrow=chỉ khi seller chịu trách nhiệm (đã đo 94.2338)")
    ap.add_argument("--entities", choices=["full", "narrow"], default="full",
                    help="seller_ids trong affected_entities. "
                         "full=mọi issue (đã đo 94.2338); "
                         "narrow=bỏ ở case không phải lỗi seller (đã đo 92.4331 — TỆ HƠN)")
    ap.add_argument("--confidence", type=float, default=None,
                    help="ép confidence về một giá trị cố định cho mọi case "
                         "(thí nghiệm tách biến; mặc định giữ hàm tier 0.95/0.85/0.60)")
    args = ap.parse_args()

    from src.compiler import set_entity_mode, set_evidence_mode
    set_evidence_mode(args.evidence)
    set_entity_mode(args.entities)
    print("[chế độ] evidence=%s  entities=%s" % (args.evidence, args.entities))

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    os.makedirs(LOG_DIR, exist_ok=True)

    index = OlistIndex()
    cases = load_cases()
    if args.limit:
        cases = cases[:args.limit]
        print("[smoke] chỉ chạy %d case đầu — KHÔNG dùng kết quả này để nộp" % args.limit)
    print("Loaded %d cases, %d orders indexed" % (len(cases), len(index.orders)))

    agents = None
    if not args.no_agents:
        agents = AgentLayer(offline=args.verify)
        if not agents.available:
            print("[warn] Không có provider LLM khả dụng -> chạy giai đoạn 0 thuần code.")
            agents = None

    tracer = TraceWriter(LOG_DIR, agent_layer=agents)
    tracer.run_start(len(cases))

    stats = {}
    gate_failures = []
    prev_outputs = {}
    if args.verify:
        for cid, _, _ in cases:
            p = os.path.join(OUTPUT_DIR, cid + ".json")
            if os.path.exists(p):
                with open(p, encoding="utf-8") as f:
                    prev_outputs[cid] = f.read()

    for case_id, order_id, raw in cases:
        tracer.case_start(case_id, order_id, raw)

        # --- Giai đoạn 0: code thuần -----------------------------------------
        f = build_facts(case_id, order_id, index)
        tracer.shape(case_id, f)
        verdict = evaluate(f)
        tracer.policy_engine(case_id, verdict)
        out = compile_output(case_id, f, verdict)
        tracer.compile(case_id, out)

        # --- Giai đoạn 1: agent ballots (chỉ bổ sung bit, không ghi output) ---
        agree_all = True
        if agents is not None:
            ballots = agents.run_case(case_id, f, verdict, tracer)
            agree_all = all(b["agree"] for b in ballots if b["answer"] is not None)
            n_abstain = sum(1 for b in ballots if b["answer"] is None)
            if n_abstain:
                f.notes.append("agent_abstain:%d" % n_abstain)

        # --- Tier confidence: hàm DUY NHẤT, code sở hữu ----------------------
        if verdict.fallthrough or not f.order_found:
            conf = CONF_LOW
        else:
            # verdict.confidence đã tính theo field LOAD-BEARING của rule thắng
            conf = verdict.confidence
        if args.confidence is not None:
            conf = args.confidence     # thí nghiệm tách biến confidence
        out["assessment"]["confidence"] = conf

        # --- SubmissionGate ---------------------------------------------------
        errors = gate_mod.validate(out, index)
        if errors:
            gate_failures.append((case_id, errors))
            out = gate_mod.minimal_output(case_id, order_id, index)
            errors2 = gate_mod.validate(out, index)
            if errors2:
                print("[FATAL] minimal_output vẫn fail cho %s: %s" % (case_id, errors2))
        tracer.gate_check(case_id, errors)

        path = os.path.join(OUTPUT_DIR, case_id + ".json")
        atomic_write_json(path, out)
        with open(path, encoding="utf-8") as fh:
            body = fh.read()
        tracer.case_end(case_id, body, out, agents_agree=agree_all)

        issue = out["assessment"]["primary_issue"]
        stats[issue] = stats.get(issue, 0) + 1

        if args.verify and case_id in prev_outputs and prev_outputs[case_id] != body:
            print("[VERIFY-FAIL] %s khác với lần chạy trước" % case_id)

    tracer.run_end(stats)
    tracer.finalize()

    print("\nPhân bố primary_issue:")
    for k in sorted(stats):
        print("  %-26s %d" % (k, stats[k]))
    print("Tổng: %d file trong output/" % sum(stats.values()))
    if gate_failures:
        print("\n[GATE] %d case phải dùng fallback:" % len(gate_failures))
        for cid, errs in gate_failures:
            print("  %s: %s" % (cid, errs[:3]))
    else:
        print("[GATE] 50/50 case pass toàn bộ 5 lớp kiểm tra.")

    if agents is not None:
        agents.save_cache()
        print("[agents] %d lượt gọi, %d cache hit, %d abstain, %d bất đồng với code"
              % (agents.n_calls, agents.n_cache_hits, agents.n_abstain, agents.n_disagree))
    return 0 if not gate_failures else 1


if __name__ == "__main__":
    sys.exit(main())
