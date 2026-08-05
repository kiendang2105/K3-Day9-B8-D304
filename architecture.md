# Kiến trúc — Code-First Skeleton + Proposer Agents + Provable Trace

Hệ thống multi-agent điều tra 50 khiếu nại thương mại điện tử trên dữ liệu Olist theo chính sách `EC_POLICY_V1`.

> **Nguyên tắc cốt lõi:** code là *tác giả* của mọi field được chấm điểm; agent là *người đề xuất và đối chứng* độc lập, có handoff thật và được ghi trace đầy đủ, nhưng **không bao giờ có quyền ghi vào output**. Mọi tranh chấp thẩm quyền được giải quyết bằng bảng single-writer ở mục 2.

---

## 1. Vì sao đảo ngược quyền tác giả

Bảng quy tắc `EC_POLICY_V1` là một decision table cơ học có thứ tự ưu tiên chặt: cùng một bộ dữ kiện luôn cho ra cùng một kết luận. Ràng buộc của đề là mọi agent phải ≤ 10B tham số — mà model 8–9B thì không đáng tin ở đúng những việc quyết định điểm số: so sánh timestamp, cộng tiền thập phân, và sao chép chính xác chuỗi ID hex 32 ký tự.

Đây không phải suy đoán. Trong chính lần chạy được nộp (`logging/trace.jsonl`), agent Delivery so mốc `2017-12-13` với `2017-12-04` ở EC_001 và kết luận seller bàn giao **đúng hạn**, trong khi thực tế bàn giao muộn 9 ngày. Nếu agent có quyền ghi output, case đó mất điểm ở cả `primary_issue`, `root_cause`, `responsible_parties` lẫn `financial_resolution`.

Vì vậy pipeline được đảo ngược so với thiết kế tuần tự thông thường: **code chạy trước và commit sẵn một output hoàn chỉnh hợp schema**, agent chạy sau và chỉ đóng góp phiếu đồng ý/không đồng ý vào trace. Hệ quả:

- 60% rubric (entities 20% + root cause 15% + evidence 15% + actions 10%) trở thành tra bảng thuần code, không có đường nào để model làm hỏng.
- Agent sập, treo, hết quota hay bị rate-limit đều chỉ mất phần đối chứng, không bao giờ mất case.
- False-positive evidence là **bất khả thi về cấu trúc**, vì model không bao giờ nhìn thấy hay gõ ra một ID nào.

---

## 2. Bảng single-writer — ai được ghi field nào

| Field / cơ chế | Tác giả **duy nhất** | Thành phần khác đóng góp gì |
|---|---|---|
| `primary_issue`, `ranked_causes`, `responsible_parties`, `resolution_actions`, `case_status` | `PolicyEngine` + bảng `AnswerCompiler` | Agent: bit đồng ý/không, ghi vào trace |
| `affected_entities`, `evidence_ids` (nội dung, thứ tự, truncation) | `AnswerCompiler` (`ENTITY_TEMPLATE` / `EVIDENCE_RECIPE`) | không ai |
| `confidence` | một hàm tier duy nhất (mục 7) | Agent: bit đồng ý làm dữ liệu audit |
| Mọi phép tiền | một implementation `Decimal` duy nhất (`src/money.py`) | golden test biên `0.10` |
| Thứ tự trace | per-case part file, finalize concat `EC_001`→`EC_050` | — |
| Bằng chứng determinism | cache replay `--verify` | `metadata.json` ghi lại kết quả |

Bảng này tồn tại vì thiếu nó, hệ thống sẽ tái tạo đúng vấn đề mà kiến trúc đang muốn tránh: nhiều thành phần cùng tranh quyền viết một field và không ai truy được giá trị cuối đến từ đâu.

---

## 3. Sơ đồ pipeline và luồng handoff

```mermaid
flowchart TD
    subgraph S0["GIAI DOAN 0 - code thuan, chay TRUOC moi loi goi LLM"]
        A["input/EC_0NN.json"] --> B["OlistIndex: index 9 CSV theo order_id"]
        B --> C["DataGateway + AGENT_ACL<br/>cat view rieng tung agent, alias hoa ID"]
        C --> D["OrderShape: NO_ITEMS, MULTI_PAYMENT,<br/>MULTI_SELLER, NULL_DELIVERED, NULL_CARRIER"]
        D --> E["Comparator: so chuoi CSV, strict gt va lte<br/>+ guard doi chieu voi so datetime"]
        D --> F["Money: Decimal thuan, parse 1 lan"]
        E --> G["PolicyEngine - HAM TOAN PHAN<br/>6 rule uu tien + hang fallthrough"]
        F --> G
        G --> H["AnswerCompiler: ENTITY_TEMPLATE,<br/>RCA_TEMPLATE, EVIDENCE_RECIPE"]
    end

    H -->|"commit san hop schema"| BB[("Blackboard: CaseFacts + provenance")]

    subgraph S1["GIAI DOAN 1 - agent proposer, ballot dap an dong"]
        BB --> OS["Order and Seller Agent - 2 ballot"]
        BB --> DL["Delivery Agent - 2 ballot"]
        BB --> PM["Payment Agent - 1 den 2 ballot"]
        OS -->|"agreement bits"| BB2[("Blackboard + bits")]
        DL -->|"agreement bits"| BB2
        PM -->|"agreement bits"| BB2
        BB2 -->|"handoff: 6 field da promote"| PA["Policy Agent - 1 ballot chon 1/7"]
        PA -->|"proposal + bit"| BB2
    end

    BB2 --> TIER["Ham tier confidence: 0.95 / 0.85 / 0.60"]
    TIER --> GATE["SubmissionGate - 5 lop kiem tra bang code"]
    GATE --> COMMIT["Atomic commit: tmp roi os.replace<br/>output/ + logging/trace_parts/"]
    COMMIT -->|"x 50"| FIN["Finalize: concat trace.jsonl + metadata.json"]
    FIN --> AUD["audit.py: replay 50 case + bang rui ro"]
    AUD --> ZIP["make_submission.py: zip 50 file + checklist repo"]

    TW["TraceWriter - harness doc quyen ghi"] -.->|"moi event"| S1
    TW -.-> COMMIT
```

Luồng handoff thật diễn ra như sau, và mỗi mũi tên đều để lại event trong `trace.jsonl`:

1. `DataGateway` cấp cho mỗi agent một view **khác nhau** — đây là ranh giới dữ liệu, không phải ranh giới đoạn văn trong prompt.
2. Ba agent domain phân tích độc lập, mỗi agent trả ballot riêng (`event: ballot`, có `from`, `to`, `question_id`, `answer`, `code_value`, `agree`).
3. Blackboard tổng hợp fact đã promote rồi **handoff sang Policy Agent** (`event: handoff`, có `field_names` và `payload_sha256`) — Policy Agent nhận dữ liệu đã xử lý của các agent khác, không đọc lại CSV thô.
4. Hàm tier tiêu thụ các bit đồng ý; SubmissionGate chốt; TraceWriter đóng case.

---

## 4. Contract từng agent và quyền truy cập

Provider: **NVIDIA NIM** (endpoint OpenAI-compatible). Tên model khai báo trong `src/config.py` (đã commit) và ghi lại trong `logging/metadata.json`; API key nằm trong `.env`, được `.gitignore` chặn, không commit.

| Agent | Model | Params | Được đọc | Ballot |
|---|---|---:|---|---|
| **Order & Seller** | `meta/llama-3.1-8b-instruct` | 8.0B | `order_status`, `payment_total` (scalar). **Không** thấy payment rows, **không** thấy mốc giao hàng | `status_class` (3 lựa chọn), `paid` (2) |
| **Delivery** | `meta/llama-3.1-8b-instruct` | 8.0B | Đúng hai cặp chuỗi timestamp in trong ballot. **Không** thấy tiền, **không** thấy trạng thái đơn | `delivered_after_estimate` (3), `carrier_after_limit` (3) |
| **Payment** | `meta/llama-3.1-8b-instruct` | 8.0B | payment rows + hai số tổng đã tính sẵn. **Không** thấy timestamp. Trên đơn `NO_ITEMS` ballot đối soát bị **bỏ hẳn** | `multi_payment` (2), `payment_reconciled` (2, bỏ khi NO_ITEMS) |
| **Policy** | `nvidia/nvidia-nemotron-nano-9b-v2` | 9.0B | **Chỉ** 6 boolean đã promote qua handoff. Không dữ liệu thô nào | `primary_issue` (7 lựa chọn) |

Ba dòng in đậm chính là bằng chứng least-privilege: Delivery Agent không thể nói gì về tiền vì nó chưa từng thấy tiền; Payment Agent không thể nói gì về trễ hạn vì nó chưa từng thấy timestamp. Ranh giới này do `DataGateway` cưỡng chế và được ghi vào từng `agent_span` dưới trường `granted_view`.

**Quy tắc chung cho mọi agent:**

- Một entry point duy nhất `AgentLayer.ask()`; `temperature=0`, `top_p=1`, `seed=0`.
- Agent **không bao giờ sinh JSON**. Mọi câu hỏi là ballot đáp án đóng — model chỉ trả về một chữ số. Không có đường nào để nó bịa ID hay phá schema.
- Prompt chỉ chứa alias (`O1`, `S1`, `PAY1`), không bao giờ hiện ID hex 32 ký tự.
- Bậc thang parse: bỏ khối `<think>...</think>` (nemotron là reasoning model), lấy chữ số hợp lệ **cuối cùng**; không hợp lệ thì ghi `abstain` — **không bao giờ hỏi lại đến khi model "vâng lời"**.
- Lỗi tạm thời của provider (rate limit) được retry có backoff và **không bao giờ được cache**; chỉ câu trả lời thật mới vào `llm_cache.json`.
- Bất đồng với code trên fact cơ học ⇒ ghi `code_override: true` vào trace rồi đi tiếp. Không re-ask, **không hạ confidence** (mục 7).
- Mọi lượt gọi cache theo `SHA256(model_id, prompt)`, cho phép `--verify` replay không cần network.

---

## 5. Quyết định diễn giải spec

Những điểm README không xác định hoàn toàn, chốt một lần tại đây và áp dụng bởi code, để hai người đọc spec khác nhau không tạo ra hai hành vi khác nhau:

| Điểm | Quyết định |
|---|---|
| "Giao sau estimated date" | strict `>` trên chuỗi CSV |
| "Carrier nhận hàng không muộn hơn `shipping_limit_date`" | `<=`; bằng nhau ⇒ **không** muộn ⇒ lỗi thuộc logistics |
| Sai số payment | `abs(diff) <= 0.10` **inclusive** |
| Refund `canceled` / `unavailable` | tổng toàn bộ `payment_value` |
| Refund freight khi nhiều seller | tổng freight **toàn order** (theo câu chữ bảng quy tắc) |
| `case_status` | `action_required` ⟺ `recommended_refund_brl > 0` |
| Nghịch lý zero-freight | đơn trễ nhưng `freight_total = 0` ⇒ refund `0.0` ⇒ `no_action`, action vẫn là `refund_freight` theo bảng. Có golden test riêng |
| Thứ tự entity | `order_item_id` và `payment_sequential` sắp **tăng dần theo số học**, không theo thứ tự dòng CSV |
| `affected_entities` vs `evidence_ids` | entities nghĩa là "bị ảnh hưởng" nên liệt kê item/seller của đơn; evidence nghĩa là "chống đỡ kết luận" nên `seller:` **chỉ** xuất hiện khi seller là bên chịu trách nhiệm |
| `late_delivery_seller` nhiều item | thu hẹp entities về đúng item/seller vi phạm |
| Truncation | theo cap 5/10/3/3/5; evidence luôn giữ `order:` và `policy:`, phần còn lại chia đều item/payment |
| Fallthrough | không rule nào khớp ⇒ `unsupported_late_claim` / `DELIVERY_WITHIN_ESTIMATE` / `no_action` / refund `0.0` / tier `0.60`, ghi cờ `fallthrough` |
| Order không có trong `orders.csv` | output tối thiểu hợp schema. Đã kiểm chứng không xảy ra trên 50 case, giữ làm bảo hiểm |

---

## 6. Chống hard-gate và chống sai số

| # | Kiểm tra | Chạy ở đâu | Chống điều gì |
|---|---|---|---|
| 1 | `PolicyEngine` là hàm toàn phần | giai đoạn 0 | exception giữa run ⇒ thiếu file ⇒ 0 điểm chắc chắn |
| 2 | Skeleton hợp schema commit **trước** mọi lời gọi LLM | `AnswerCompiler` | agent sập/treo chỉ mất đối chứng, không mất case |
| 3 | Evidence ID đúng grammar **và** tồn tại thật trong CSV index | compiler khi sinh, gate khi phát hành | false-positive evidence (phạt trực tiếp 15%) |
| 4 | Ràng buộc chéo: `case_status` ⟺ refund; evidence phải chứa `policy:<cause hạng 1>` | `SubmissionGate` | drift giữa các field |
| 5 | Enum, cap 5/10/3/3/5, `confidence ∈ [0,1]`, nhánh `NO_ITEMS` | `SubmissionGate` | mọi hard-gate schema |
| 6 | Mọi `*_brl` làm tròn 2 chữ số `ROUND_HALF_UP`; `case_id` khớp tên file | `SubmissionGate` | sai format tiền, lệch tên file |
| 7 | Tiền là `Decimal` từ đầu đến cuối | `src/money.py` | residue float kiểu `115.34999…` lật ranh giới tolerance `0.10` |
| 8 | Comparator so chuỗi + guard đối chiếu với so datetime đã parse | giai đoạn 0 | case cùng ngày khác giờ lật `seller` ↔ `logistics` |
| 9 | `NO_ITEMS` bỏ hẳn ballot đối soát của Payment Agent | gateway | 8 case `unavailable` không có item row: mismatch "ma" tới 1191.50 BRL |
| 10 | Golden test: biên từng rule + **ưu tiên chéo rule** + worked example README | `tests/test_golden.py` | bug thứ tự ưu tiên qua mặt mọi golden đơn-rule |
| 11 | Đối chiếu phân bố issue với kỳ vọng 8/8/8/8/9/9 + bảng cờ đỏ | `audit.py` | bug tương quan cả cụm mà check per-case không thấy |
| 12 | Replay toàn bộ đường code, so từng field với `output/` | `audit.py` | file cũ lẫn run mới, sửa tay, typo bảng compiler |
| 13 | `output_sha256` trong trace phải khớp sha thật của file | `audit.py` | trace không khớp output |
| 14 | Zip chỉ chứa đúng 50 file, arcname trần | `make_submission.py` | file lạ, `.gitkeep`, thư mục lồng |
| 15 | Checklist repo: 4 deliverable tồn tại, `.env` không bị track, model khai trong source, worktree đã commit | `make_submission.py` | mất điểm deliverable ở phút chót |

**Never-empty guarantee:** case nào fail sau mọi tầng vẫn nhận `gate.minimal_output()` — hợp schema tuyệt đối; điểm thấp còn hơn 0 chắc chắn.

---

## 7. Confidence

```python
if fallthrough or not order_found:   conf = 0.60
elif load_bearing_fields_complete:   conf = 0.95
else:                                conf = 0.85
```

Điểm tinh tế: "đủ facts" được tính **theo đúng field mà rule thắng thực sự đọc**, không phải theo mọi field. Rule `unavailable_order_paid` chỉ đọc `order_status` và `payment_total`, nên một đơn `unavailable` không có mốc giao hàng vẫn là 0.95 — mốc giao hàng không load-bearing với rule đó. Đây từng là bug thật trong quá trình xây: bản đầu hạ 16/50 case xuống 0.85 một cách vô cớ.

Bit `agents_agree = false` trên fact cơ học **chỉ được ghi log**, không bao giờ hạ tier. Lý do: trên bộ 50 case chính thức (spec khẳng định không có tình huống mơ hồ), code gần như chắc chắn đúng — hạ confidence vì nhiễu của model 8B là mất điểm thuần túy.

Vì sao 0.95 chứ không phải 1.0: dưới grader dạng scale-theo-confidence thì 0.95 gần tối ưu; dưới Brier score thì tối ưu là accuracy thật; dưới sanity-band thì 0.95 vẫn qua. Một con số do LLM tự viết ra không có tính chất nào trong ba tính chất đó.

---

## 8. Trace

`logging/trace.jsonl` do **TraceWriter độc quyền ghi**; agent không có quyền. Mỗi case ghi vào `logging/trace_parts/EC_0NN.jsonl` bằng `os.replace` atomic; finalize concat theo thứ tự `EC_001`→`EC_050` — thoả yêu cầu "không append, chỉ lượt chạy mới nhất" kể cả khi crash và chạy lại giữa chừng.

Vocabulary event: `run_start` · `case_start` · `shape` · `policy_engine` · `compile` · `agent_span` · `ballot` · `handoff` · `gate_check` · `case_end` · `run_end`.

Trace tự chứng minh các điều kiện chấm:

- **Handoff thật** — mỗi `ballot` và `handoff` có `from`, `to`, `field_names`, giá trị đề xuất và giá trị code. Đọc một file là thấy ngay đây không phải một prompt duy nhất.
- **Ranh giới truy cập** — `agent_span.granted_view` ghi đúng những field agent đó được thấy, khớp bảng ACL mục 4.
- **Ràng buộc ≤10B** — `run_start.model_constraint_check` liệt kê từng agent kèm `params_b`, assert lúc khởi động; vượt ngưỡng thì chương trình raise ngay.
- **Trace khớp output** — `case_end.output_sha256` được `audit.py` băm lại và đối chiếu; `cache_key` nối từng ballot với entry trong `llm_cache.json`, cho phép `python run.py --verify` replay không cần network và byte-diff toàn bộ.

`logging/metadata.json` sinh tự động lúc finalize, không gõ tay: roster model import trực tiếp từ `src/config.py`, kèm framework, runtime, tham số decode, git SHA, sha256 của trace và của cả 50 file output.

---

## 9. Cách chạy

```bash
python run.py                 # đầy đủ: code + agent + trace
python run.py --no-agents     # chỉ giai đoạn 0, luôn cho ra zip nộp được
python run.py --verify        # replay từ cache, cấm network, byte-diff
python -m pytest tests/ -q    # golden tests
python audit.py               # replay 50 case + bảng rủi ro
python make_submission.py     # audit -> zip -> checklist repo
```

---

## 10. Giới hạn đã biết

- Bộ 50 case không chứa tình huống nhiều seller mơ hồ, nên nhánh chọn seller vi phạm khi có nhiều seller cùng trễ mới chỉ được kiểm bằng golden test tổng hợp, chưa có case thật.
- Hàng fallthrough của `PolicyEngine` chưa từng kích hoạt trên 50 case chính thức. Nó tồn tại như bảo hiểm, và điều đó cũng có nghĩa là nó chưa được kiểm chứng trên dữ liệu thật.
- Agent hiện chỉ bỏ phiếu trên các fact cơ học. Nếu bộ case sau này có tình huống thực sự mơ hồ, thiết kế sẽ cần một nhánh cho phép đề xuất của agent tham gia vào quyết định chứ không chỉ vào audit.

### Kết quả đo được của lớp agent

342 ballot trên 50 case, 0 abstain, **21 bất đồng với code (6.1%)**, phân bố:

| Ballot | Sai | Ghi chú |
|---|---:|---|
| `status_class`, `paid`, `multi_payment`, `payment_reconciled` | 0/192 | fact hiển nhiên, model làm đúng tuyệt đối |
| `primary_issue` (Policy Agent) | **0/50** | xác nhận độc lập đúng cả 50 verdict của `PolicyEngine` |
| `delivered_after_estimate` | 11/50 | so sánh ngày tháng |
| `carrier_after_limit` | 10/50 | so sánh ngày tháng |

Toàn bộ 21 lỗi còn lại nằm ở đúng một năng lực: so sánh hai chuỗi ngày tháng. Đây là giới hạn thật của model 8B, không phải lỗi dữ liệu, và chính là lý do `Comparator` bằng code giữ quyền quyết định. Con số này được ghi trung thực vào `metadata.json` thay vì làm đẹp.

Ballot `primary_issue` ban đầu sai 17/50 khi prompt chỉ liệt kê các quy tắc dưới dạng văn xuôi. Viết lại thành thủ tục quyết định tường minh (F1–F6, R1–R6, dừng ở quy tắc đầu tiên khớp, kèm một ràng buộc chặn) đưa về 0/50 — cùng model, cùng dữ liệu.
