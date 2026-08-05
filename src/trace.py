"""TraceWriter — harness ĐỘC QUYỀN ghi trace. Agent không có quyền ghi.

Mỗi case ghi vào trace_parts/EC_0NN.jsonl (atomic os.replace), finalize concat
theo thứ tự EC_001..EC_050 thành logging/trace.jsonl duy nhất — thoả yêu cầu
"không append, chỉ lượt chạy mới nhất" kể cả khi crash và chạy lại.

Schema event chứng minh handoff thật: mỗi ballot/handoff có producer, consumer,
tên field và giá trị; agent_span ghi granted_view (ranh giới least-privilege) và
model_id + params_b (chứng minh <= 10B).
"""
import hashlib
import json
import os
import shutil
import subprocess
import time

from .config import FRAMEWORK, MAX_PARAMS_B, MODEL_ROSTER, POLICY_VERSION


def sha256(s):
    if isinstance(s, str):
        s = s.encode("utf-8")
    return hashlib.sha256(s).hexdigest()


def _git_sha():
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True,
                             text=True, timeout=10)
        return out.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


class TraceWriter:
    def __init__(self, log_dir, agent_layer=None):
        self.log_dir = log_dir
        self.parts_dir = os.path.join(log_dir, "trace_parts")
        self.agent_layer = agent_layer
        self.run_id = "r%d" % int(time.time())
        self.seq = {}
        self._buf = {}
        self._run_events = []
        self.case_order = []
        if os.path.isdir(self.parts_dir):
            shutil.rmtree(self.parts_dir)
        os.makedirs(self.parts_dir, exist_ok=True)

    # --- helpers -------------------------------------------------------------
    def _next(self, case_id):
        self.seq[case_id] = self.seq.get(case_id, 0) + 1
        return self.seq[case_id]

    def _emit(self, case_id, event, **kw):
        rec = {"run_id": self.run_id, "case_id": case_id,
               "seq": 0 if case_id is None else self._next(case_id),
               "event": event, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}
        rec.update(kw)
        if case_id is None:
            self._run_events.append(rec)
        else:
            self._buf.setdefault(case_id, []).append(rec)
        return rec

    # --- run level -----------------------------------------------------------
    def run_start(self, n_cases):
        roster = []
        for agent, m in MODEL_ROSTER.items():
            roster.append({"agent": agent, "model_id": m["model_id"],
                           "params_b": m["params_b"],
                           "ok": m["params_b"] <= MAX_PARAMS_B})
        bad = [r for r in roster if not r["ok"]]
        if bad:
            raise RuntimeError("Model vượt 10B: %s" % bad)
        self._emit(None, "run_start", n_cases=n_cases, policy_version=POLICY_VERSION,
                   framework=FRAMEWORK, git_sha=_git_sha(),
                   agents_enabled=self.agent_layer is not None,
                   model_constraint_check=roster)

    def run_end(self, stats):
        self._emit(None, "run_end", issue_distribution=stats)

    # --- case level ----------------------------------------------------------
    def case_start(self, case_id, order_id, raw):
        self.case_order.append(case_id)
        self._emit(case_id, "case_start", claimed_order_id=order_id,
                   input_sha256=sha256(json.dumps(raw, sort_keys=True, ensure_ascii=False)))

    def shape(self, case_id, f):
        flags = []
        for name in ("no_items", "multi_payment", "multi_seller",
                     "null_delivered", "null_carrier"):
            if getattr(f, name):
                flags.append(name.upper())
        if not f.guard_ok:
            flags.append("GUARD_MISMATCH")
        self._emit(case_id, "shape", flags=flags, order_found=f.order_found,
                   order_status=f.order_status,
                   payment_row_count=f.payment_row_count,
                   item_count=len(f.item_ids), seller_count=len(f.seller_ids),
                   money={"item_total": str(f.item_total),
                          "freight_total": str(f.freight_total),
                          "payment_total": str(f.payment_total),
                          "payment_diff": str(f.payment_diff)},
                   comparators={"delivered_after_estimate": f.delivered_after_estimate,
                                "carrier_after_limit": f.carrier_after_limit,
                                "payment_reconciled": f.payment_reconciled})

    def policy_engine(self, case_id, verdict):
        self._emit(case_id, "policy_engine",
                   rule_evaluations=verdict.rule_evaluations,
                   winner=verdict.primary_issue, fallthrough=verdict.fallthrough,
                   refund=str(verdict.refund), case_status=verdict.case_status)

    def compile(self, case_id, out):
        self._emit(case_id, "compile", tables_version="v2.0",
                   skeleton_sha256=sha256(json.dumps(out, sort_keys=True)),
                   n_evidence=len(out["evidence_ids"]))

    def agent_span(self, case_id, agent, model_id, params_b, granted_view,
                   view_sha, cache_key, latency_ms, cached):
        self._emit(case_id, "agent_span", agent=agent, model_id=model_id,
                   params_b=params_b, temperature=0, granted_view=granted_view,
                   input_view_sha256=view_sha, cache_key=cache_key,
                   latency_ms=latency_ms, from_cache=cached)

    def ballot(self, case_id, frm, to, question_id, options, answer, code_value,
               agree, code_override):
        self._emit(case_id, "ballot", **{"from": frm, "to": to,
                                         "question_id": question_id,
                                         "options": options, "answer": answer,
                                         "code_value": code_value, "agree": agree,
                                         "code_override": code_override})

    def handoff(self, case_id, frm, to, field_names, payload):
        self._emit(case_id, "handoff", **{"from": frm, "to": to,
                                          "field_names": field_names,
                                          "payload_sha256": sha256(json.dumps(
                                              payload, sort_keys=True, default=str))})

    def gate_check(self, case_id, errors):
        self._emit(case_id, "gate_check",
                   layers={"schema": "pass", "evidence_index": "pass",
                           "cross_field": "pass", "caps": "pass"} if not errors
                   else {"result": "fail"},
                   errors=errors, used_fallback=bool(errors))

    def case_end(self, case_id, body, out, agents_agree):
        self._emit(case_id, "case_end", output_sha256=sha256(body),
                   confidence_tier=out["assessment"]["confidence"],
                   primary_issue=out["assessment"]["primary_issue"],
                   agents_agree=agents_agree)
        # ghi atomic part file cho case này
        part = os.path.join(self.parts_dir, case_id + ".jsonl")
        tmp = part + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            for rec in self._buf.get(case_id, []):
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        os.replace(tmp, part)

    # --- finalize ------------------------------------------------------------
    def finalize(self):
        """Concat run_start + 50 part file theo thứ tự + run_end -> trace.jsonl."""
        path = os.path.join(self.log_dir, "trace.jsonl")
        tmp = path + ".tmp"
        starts = [r for r in self._run_events if r["event"] == "run_start"]
        ends = [r for r in self._run_events if r["event"] == "run_end"]
        with open(tmp, "w", encoding="utf-8", newline="\n") as out:
            for rec in starts:
                out.write(json.dumps(rec, ensure_ascii=False) + "\n")
            for case_id in sorted(set(self.case_order)):
                part = os.path.join(self.parts_dir, case_id + ".jsonl")
                if os.path.exists(part):
                    with open(part, encoding="utf-8") as fh:
                        out.write(fh.read())
            for rec in ends:
                out.write(json.dumps(rec, ensure_ascii=False) + "\n")
        os.replace(tmp, path)
        self.write_metadata()

    def write_metadata(self):
        """metadata.json sinh tự động, buộc chặt vào trace + output thực tế."""
        import platform
        trace_path = os.path.join(self.log_dir, "trace.jsonl")
        with open(trace_path, "rb") as fh:
            trace_sha = hashlib.sha256(fh.read()).hexdigest()

        out_dir = os.path.join(os.path.dirname(self.log_dir), "output")
        outs = {}
        for name in sorted(os.listdir(out_dir)):
            if name.endswith(".json"):
                with open(os.path.join(out_dir, name), "rb") as fh:
                    outs[name] = hashlib.sha256(fh.read()).hexdigest()

        meta = {
            "run_id": self.run_id,
            "policy_version": POLICY_VERSION,
            "framework": FRAMEWORK,
            "agents_enabled": self.agent_layer is not None,
            "models": [
                {"agent": a, "model_id": m["model_id"], "params_b": m["params_b"],
                 "under_10b": m["params_b"] <= MAX_PARAMS_B}
                for a, m in MODEL_ROSTER.items()
            ],
            "max_params_b": max(m["params_b"] for m in MODEL_ROSTER.values()),
            "decoding": {"temperature": 0, "top_p": 1, "seed": 0,
                         "answer_space": "closed-vocabulary ballot (single token index)"},
            "runtime": {
                "python": platform.python_version(),
                "platform": platform.platform(),
                "provider_base_url": (self.agent_layer.base_url
                                      if self.agent_layer else None),
            },
            "artifacts": {
                "trace_jsonl_sha256": trace_sha,
                "n_cases": len(set(self.case_order)),
                "outputs_sha256": outs,
            },
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        if self.agent_layer is not None:
            meta["agent_stats"] = {
                "calls": self.agent_layer.n_calls,
                "cache_hits": self.agent_layer.n_cache_hits,
                "abstain": self.agent_layer.n_abstain,
                "disagree_with_code": self.agent_layer.n_disagree,
            }
        p = os.path.join(self.log_dir, "metadata.json")
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(meta, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp, p)
