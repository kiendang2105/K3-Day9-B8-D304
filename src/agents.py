"""Lớp agent — 4 agent domain, mỗi agent chỉ nhìn thấy view được DataGateway cắt.

Nguyên tắc (architecture.md muc 3):
  * Agent KHÔNG bao giờ sinh JSON, không bao giờ gõ ID. Mọi câu hỏi là "ballot"
    đáp án đóng: model chỉ trả về MỘT chữ số.
  * Prompt chỉ chứa alias (O1, S1, PAY1) — không bao giờ hiện ID hex 32 ký tự,
    nên false-positive evidence do model bịa ID là bất khả thi về cấu trúc.
  * Bất đồng với code trên fact cơ học -> ghi code_override vào trace và đi
    tiếp. KHÔNG re-ask, KHÔNG hạ confidence.
  * Mọi lượt gọi được cache theo SHA256(model_id, prompt) -> replay --verify
    không cần network.
"""
import hashlib
import json
import os
import re
import time

from .config import MODEL_ROSTER

CACHE_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "logging", "llm_cache.json")


def _load_env():
    """Đọc .env thủ công (không phụ thuộc python-dotenv)."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = os.path.join(root, ".env")
    if not os.path.exists(p):
        return
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


class AgentLayer:
    """Một entry point duy nhất ask() cho mọi agent."""

    def __init__(self, offline=False):
        _load_env()
        self.offline = offline
        self.base_url = os.environ.get("OPENAI_BASE_URL") or None
        self.api_key = os.environ.get("OPENAI_API_KEY") or None
        self.client = None
        self.n_calls = 0
        self.n_cache_hits = 0
        self.n_abstain = 0
        self.n_disagree = 0
        self.n_errors = 0
        self.max_retries = 4
        self.backoff = 2.0
        self.cache = {}
        if os.path.exists(CACHE_PATH):
            try:
                with open(CACHE_PATH, encoding="utf-8") as f:
                    self.cache = json.load(f)
            except Exception:
                self.cache = {}
        self.available = self._connect()

    def _connect(self):
        if self.offline:
            return bool(self.cache)
        if not self.base_url and not self.api_key:
            return False
        try:
            from openai import OpenAI
        except ImportError:
            return False
        try:
            self.client = OpenAI(base_url=self.base_url,
                                 api_key=self.api_key or "not-needed",
                                 timeout=60.0, max_retries=1)
            return True
        except Exception:
            return False

    def save_cache(self):
        os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
        tmp = CACHE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(self.cache, f, ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(tmp, CACHE_PATH)

    # --- lời gọi model duy nhất ---------------------------------------------
    def _raw(self, model_id, prompt, max_tokens):
        key = hashlib.sha256(("%s\x00%s" % (model_id, prompt)).encode("utf-8")).hexdigest()
        if key in self.cache:
            self.n_cache_hits += 1
            return self.cache[key], key, True, 0
        if self.offline:
            raise RuntimeError("cache miss trong chế độ --verify: %s" % key[:12])
        t0 = time.time()
        text = None
        # Rate limit của provider là lỗi TẠM THỜI -> retry có backoff.
        # Tuyệt đối KHÔNG cache kết quả lỗi: cache lỗi sẽ biến một sự cố mạng
        # nhất thời thành abstain vĩnh viễn ở mọi lần chạy sau.
        for attempt in range(self.max_retries):
            try:
                r = self.client.chat.completions.create(
                    model=model_id,
                    messages=[
                        {"role": "system", "content":
                         "Bạn trả lời bằng ĐÚNG MỘT chữ số là số thứ tự đáp án. "
                         "Không giải thích. Không viết gì khác ngoài chữ số đó."},
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0, top_p=1, max_tokens=max_tokens, seed=0,
                )
                text = (r.choices[0].message.content or "").strip()
                break
            except Exception as e:
                name = type(e).__name__
                text = "__error__:%s" % name
                if attempt < self.max_retries - 1:
                    time.sleep(self.backoff * (2 ** attempt))
        latency = int((time.time() - t0) * 1000)
        self.n_calls += 1
        if not text.startswith("__error__"):
            self.cache[key] = text
        else:
            self.n_errors += 1
        return text, key, False, latency

    @staticmethod
    def _parse(text, n_options):
        """Bậc thang ràng buộc decode: lấy chữ số đáp án, không hợp lệ -> abstain.

        Reasoning model (nemotron) có thể phát <think>...</think> rồi mới tới đáp
        án, và trong phần suy luận có lẫn chữ số. Nên: bỏ khối think, rồi lấy chữ
        số HỢP LỆ CUỐI CÙNG (đáp án chốt), không lấy chữ số đầu tiên.
        """
        if not text or text.startswith("__error__"):
            return None
        body = re.sub(r"<think>.*?</think>", " ", text, flags=re.S | re.I)
        body = re.sub(r"<think>.*", " ", body, flags=re.S | re.I)
        valid = [int(d) for d in re.findall(r"[1-9]", body) if 1 <= int(d) <= n_options]
        return valid[-1] if valid else None

    def ask(self, agent, question_id, prompt, options, code_value, tracer,
            case_id, granted_view):
        m = MODEL_ROSTER[agent]
        text, key, cached, latency = self._raw(m["model_id"], prompt, m["max_tokens"])
        idx = self._parse(text, len(options))
        answer = options[idx - 1] if idx else None

        tracer.agent_span(case_id, agent, m["model_id"], m["params_b"], granted_view,
                          hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
                          key, latency, cached)

        if answer is None:
            self.n_abstain += 1
            agree = None
        else:
            agree = (answer == code_value)
            if not agree:
                self.n_disagree += 1

        tracer.ballot(case_id, agent, "blackboard", question_id, options, answer,
                      code_value, agree, code_override=(agree is False))
        return {"agent": agent, "question_id": question_id, "answer": answer,
                "code_value": code_value, "agree": agree if agree is not None else True}

    # --- các ballot của từng agent ------------------------------------------
    def run_case(self, case_id, f, verdict, tracer):
        """Fan-out 3 agent domain (view riêng biệt) -> blackboard -> Policy Agent."""
        ballots = []

        # === Order & Seller Agent: chỉ thấy order_status + payment_total scalar
        view = {"fields": ["order_status", "payment_total(scalar)"]}
        opts = ["canceled", "unavailable", "other"]
        code_v = f.order_status if f.order_status in ("canceled", "unavailable") else "other"
        p = ("Đơn hàng O1 có trạng thái ghi trong hệ thống là: %s\n\n"
             "Trạng thái đó thuộc nhóm nào?\n1=canceled\n2=unavailable\n3=khác\n"
             "Trả lời bằng một chữ số:" % f.order_status)
        ballots.append(self.ask("order_seller", "status_class", p, opts, code_v,
                                tracer, case_id, view))

        opts2 = ["yes", "no"]
        code_v2 = "yes" if f.paid else "no"
        p = ("Tổng số tiền khách đã thanh toán cho đơn O1 là %s BRL.\n\n"
             "Số tiền này có lớn hơn 0 không?\n1=có\n2=không\n"
             "Trả lời bằng một chữ số:" % f.payment_total)
        ballots.append(self.ask("order_seller", "paid", p, opts2, code_v2,
                                tracer, case_id, view))

        # === Delivery Agent: CHỈ thấy cặp chuỗi timestamp, không thấy tiền
        o = {"fields": ["order_delivered_customer_date vs order_estimated_delivery_date",
                        "order_delivered_carrier_date vs shipping_limit_date"]}
        opts3 = ["yes", "no", "missing"]
        if f.delivered_after_estimate is None:
            cv = "missing"
        else:
            cv = "yes" if f.delivered_after_estimate else "no"
        p = ("Đơn O1:\n- A = ngày giao thực tế cho khách: %s\n"
             "- B = hạn giao cam kết: %s\n\n"
             "So sánh A với B theo thứ tự năm, rồi tháng, rồi ngày.\n"
             "Nếu một trong hai mốc ghi là KHÔNG CÓ DỮ LIỆU thì chọn 3.\n\n"
             "A có SAU B không?\n"
             "1=có (A muộn hơn B, tức giao trễ)\n"
             "2=không (A sớm hơn hoặc bằng B, tức đúng hạn)\n"
             "3=thiếu dữ liệu\n"
             "Trả lời bằng một chữ số:"
             % (_or_missing(f._delivered_raw), _or_missing(f._estimated_raw)))
        ballots.append(self.ask("delivery", "delivered_after_estimate", p, opts3, cv,
                                tracer, case_id, o))

        if f.carrier_after_limit is None:
            cv2 = "missing"
        else:
            cv2 = "yes" if f.carrier_after_limit else "no"
        # Hạn SỚM NHẤT: carrier > min(limit) <=> muộn với ít nhất một item.
        # Tương đương về logic nhưng dễ hơn nhiều cho model 8B so với một danh sách.
        earliest = min(f._limit_raw) if f._limit_raw else ""
        p = ("Đơn O1:\n- A = thời điểm seller bàn giao cho đơn vị vận chuyển: %s\n"
             "- B = hạn bàn giao sớm nhất của các item: %s\n\n"
             "So sánh A với B theo thứ tự năm, rồi tháng, rồi ngày.\n"
             "Nếu một trong hai mốc ghi là KHÔNG CÓ DỮ LIỆU thì chọn 3.\n\n"
             "A có SAU B không?\n"
             "1=có (A muộn hơn B, tức seller bàn giao muộn)\n"
             "2=không (A sớm hơn hoặc bằng B, tức bàn giao đúng hạn)\n"
             "3=thiếu dữ liệu\n"
             "Trả lời bằng một chữ số:"
             % (_or_missing(f._carrier_raw), _or_missing(earliest)))
        ballots.append(self.ask("delivery", "carrier_after_limit", p, opts3, cv2,
                                tracer, case_id, o))

        # === Payment Agent: thấy payment rows + 2 số tổng, KHÔNG thấy timestamp
        pv = {"fields": ["payment_sequential", "payment_value",
                         "item_total(scalar)", "freight_total(scalar)"]}
        opts4 = ["yes", "no"]
        cv3 = "yes" if f.payment_row_count >= 2 else "no"
        p = ("Đơn O1 có %d dòng thanh toán.\n\n"
             "Số dòng thanh toán có từ 2 trở lên không?\n1=có\n2=không\n"
             "Trả lời bằng một chữ số:" % f.payment_row_count)
        ballots.append(self.ask("payment", "multi_payment", p, opts4, cv3,
                                tracer, case_id, pv))

        if f.no_items:
            # NO_ITEMS: không hỏi đối soát (không có item để đối chiếu -> mismatch ma)
            pass
        else:
            cv4 = "yes" if f.payment_reconciled else "no"
            p = ("Đơn O1:\n- Tổng thanh toán: %s BRL\n"
                 "- Tổng tiền hàng cộng phí vận chuyển: %s BRL\n\n"
                 "Hai số này có chênh lệch không quá 0.10 BRL không?\n1=có (khớp)\n"
                 "2=không (lệch)\nTrả lời bằng một chữ số:"
                 % (f.payment_total, f.item_total + f.freight_total))
            ballots.append(self.ask("payment", "payment_reconciled", p, opts4, cv4,
                                    tracer, case_id, pv))

        # === Handoff blackboard -> Policy Agent (dữ liệu đã promote, không raw)
        promoted = {
            "status_class": f.order_status,
            "paid": f.paid,
            "delivered_late": f.delivered_after_estimate,
            "carrier_late": f.carrier_after_limit,
            "multi_payment": f.payment_row_count >= 2,
            "payment_reconciled": f.payment_reconciled,
        }
        tracer.handoff(case_id, "blackboard", "policy_agent",
                       sorted(promoted.keys()), promoted)

        # === Policy Agent: CHỈ thấy boolean đã promote, không thấy dữ liệu thô
        issues = ["canceled_order_paid", "unavailable_order_paid",
                  "late_delivery_seller", "late_delivery_logistics",
                  "valid_split_payment", "unsupported_late_claim", "khong_xac_dinh"]
        p = ("Dữ kiện đã xác minh của đơn O1:\n"
             "  F1 = trạng thái đơn: %s\n"
             "  F2 = đã thanh toán (tổng > 0): %s\n"
             "  F3 = giao hàng SAU hạn cam kết: %s\n"
             "  F4 = seller bàn giao SAU hạn bàn giao: %s\n"
             "  F5 = có từ 2 dòng thanh toán: %s\n"
             "  F6 = thanh toán khớp tiền hàng cộng phí: %s\n\n"
             "Áp dụng LẦN LƯỢT, DỪNG ngay ở quy tắc ĐẦU TIÊN khớp:\n"
             "  R1: F1 là canceled VÀ F2 là có        -> đáp án 1\n"
             "  R2: F1 là unavailable VÀ F2 là có     -> đáp án 2\n"
             "  R3: F3 là có VÀ F4 là có              -> đáp án 3\n"
             "  R4: F3 là có VÀ F4 là không           -> đáp án 4\n"
             "  R5: F5 là có VÀ F6 là có              -> đáp án 5\n"
             "  R6: F3 là không VÀ F6 là có           -> đáp án 6\n"
             "  không quy tắc nào khớp                -> đáp án 7\n\n"
             "RÀNG BUỘC: nếu F3 là không thì TUYỆT ĐỐI không được chọn 3 hoặc 4.\n\n"
             "Đáp án:\n"
             "1=canceled_order_paid\n2=unavailable_order_paid\n3=late_delivery_seller\n"
             "4=late_delivery_logistics\n5=valid_split_payment\n6=unsupported_late_claim\n"
             "7=không xác định\nTrả lời bằng một chữ số:"
             % (f.order_status, "có" if f.paid else "không",
                _vn(f.delivered_after_estimate), _vn(f.carrier_after_limit),
                "có" if f.payment_row_count >= 2 else "không",
                "có" if f.payment_reconciled else "không"))
        ballots.append(self.ask("policy", "primary_issue", p, issues,
                                verdict.primary_issue, tracer, case_id,
                                {"fields": sorted(promoted.keys())}))
        return ballots


def _vn(b):
    if b is None:
        return "thiếu dữ liệu"
    return "có" if b else "không"


def _or_missing(s):
    """Mốc thời gian rỗng phải hiện rõ ràng, không được render thành chuỗi trống."""
    return s if s else "KHÔNG CÓ DỮ LIỆU"
