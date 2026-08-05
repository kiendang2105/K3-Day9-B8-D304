# Kiến trúc hệ thống

Hệ thống xử lý 50 khiếu nại của khách hàng trên dữ liệu Olist, áp chính sách `EC_POLICY_V1` để quyết định: lỗi thuộc về ai, hoàn bao nhiêu tiền.

## 1. Cách chia việc

Đề bài giới hạn mỗi agent tối đa 10B tham số. Model cỡ đó làm sai 3 việc quan trọng: so sánh ngày tháng, cộng tiền lẻ, và chép lại đúng chuỗi ID 32 ký tự. Cả 3 việc này đều trực tiếp quyết định điểm.

Nên hệ thống chia làm 2 bước:

| Bước | Ai làm | Kết quả |
|---|---|---|
| **1** | Code Python | Đọc CSV, áp bảng quy tắc, ghi ra file JSON hoàn chỉnh |
| **2** | 4 agent LLM | Phân tích lại độc lập, bỏ phiếu xác nhận, ghi vào trace |

Bước 1 chạy xong và ghi file **trước khi** gọi LLM lần nào. Bước 2 chỉ bổ sung phiếu và mức `confidence`.

Vì vậy:
- Agent không bao giờ gõ ra ID → không thể tạo evidence sai.
- Agent lỗi, hết quota hay mất mạng → vẫn có đủ 50 file hợp lệ.

## 2. Sơ đồ

```mermaid
flowchart TD
    A["input/EC_0NN.json"] --> B["OlistIndex<br/>đọc 9 file CSV, index theo order_id"]
    B --> C["build_facts<br/>gom dữ kiện của order"]
    C --> D["PolicyEngine<br/>6 rule theo thứ tự ưu tiên"]
    D --> E["AnswerCompiler<br/>dựng file JSON hoàn chỉnh"]
    E --> BB[("Blackboard")]

    BB --> OS["Order & Seller Agent"]
    BB --> DL["Delivery Agent"]
    BB --> PM["Payment Agent"]

    OS -->|"phiếu"| BB2[("Blackboard + phiếu")]
    DL -->|"phiếu"| BB2
    PM -->|"phiếu"| BB2

    BB2 -->|"handoff: 6 kết luận đã chốt"| PA["Policy Agent"]
    PA -->|"phiếu"| BB2

    BB2 --> TIER["Tính confidence"]
    TIER --> GATE["SubmissionGate<br/>kiểm tra lần cuối"]
    GATE --> OUT["output/EC_0NN.json<br/>logging/trace.jsonl"]
```

## 3. Bốn agent: vai trò và quyền đọc

Provider: **NVIDIA NIM** (endpoint OpenAI-compatible). Tên model khai trong [src/config.py](src/config.py) và [logging/metadata.json](logging/metadata.json). API key để trong `.env`, không commit.

| Agent | Model | Params | Trả lời câu hỏi gì | Được đọc | Không được đọc |
|---|---|---:|---|---|---|
| **Order & Seller** | `meta/llama-3.1-8b-instruct` | 8.0B | Đơn ở trạng thái nào? Đã trả tiền chưa? | Trạng thái đơn, tổng tiền đã trả | Chi tiết payment, mốc giao hàng |
| **Delivery** | `meta/llama-3.1-8b-instruct` | 8.0B | Giao có trễ không? Seller bàn giao có muộn không? | 2 cặp timestamp | Tiền, trạng thái đơn |
| **Payment** | `meta/llama-3.1-8b-instruct` | 8.0B | Có nhiều lần thanh toán không? Số tiền có khớp không? | Payment rows, tổng item + freight | Mọi timestamp |
| **Policy** | `nvidia/nvidia-nemotron-nano-9b-v2` | 9.0B | Vấn đề chính là gì? (chọn 1 trong 7) | 6 kết luận nhận qua handoff | Toàn bộ dữ liệu thô |

Mỗi agent chỉ thấy đúng phần dữ liệu nó cần. Delivery Agent không thể phát biểu gì về tiền vì nó chưa từng nhìn thấy tiền. Ranh giới này do `DataGateway` cắt sẵn, và view thật của từng agent được ghi vào trace ở trường `granted_view`.

**Cách gọi agent:**

- `temperature=0`, `top_p=1`, `seed=0` — chạy lại cho cùng kết quả.
- Agent **không sinh JSON**. Mọi câu hỏi là trắc nghiệm, model chỉ trả về một chữ số.
- Prompt chỉ dùng tên giả (`O1`, `S1`, `PAY1`), không bao giờ hiện ID thật.
- Trả lời không hợp lệ → ghi `abstain`, không hỏi lại.
- Agent trả lời khác code → ghi `code_override: true` vào trace, code vẫn thắng.
- Mỗi lượt gọi được cache lại để `--verify` chạy lại không cần mạng.

## 4. Luồng handoff

1. `DataGateway` cấp cho mỗi agent một view khác nhau — chặn ở tầng dữ liệu, không phải chỉ dặn trong prompt.
2. Ba agent domain chạy độc lập, mỗi agent trả phiếu riêng (`event: ballot`).
3. Blackboard gom 6 kết luận đã chốt, **handoff sang Policy Agent** (`event: handoff`). Policy Agent chỉ nhận kết quả của agent khác, không đọc lại CSV.
4. Policy Agent chọn `primary_issue`.
5. Tính confidence → `SubmissionGate` kiểm tra → ghi file.

Mỗi mũi tên đều để lại một dòng trong `trace.jsonl`, nên mở file trace là thấy ngay đây không phải một prompt duy nhất.

## 5. Confidence

```python
if fallthrough or not order_found:   conf = 0.60
elif đủ_fact_cho_rule_thắng:         conf = 0.95
else:                                conf = 0.85
```

"Đủ fact" xét theo đúng những field mà **rule thắng** thực sự dùng. Ví dụ rule `unavailable_order_paid` chỉ cần `order_status` và `payment_total`, nên đơn `unavailable` dù thiếu mốc giao hàng vẫn được 0.95.

Agent bỏ phiếu khác code chỉ được ghi log, không làm giảm confidence.

## 6. Cách sinh entities và evidence

Cả hai liệt kê **đủ** mọi ID dựng được từ đơn, theo đúng thứ tự của ví dụ mẫu trong README: `order` → `item` → `payment` → `seller` → `policy`.

Đã cân nhắc một cách đọc hẹp hơn — chỉ phát `seller:` khi seller là bên chịu trách nhiệm, vì "evidence là dòng dữ liệu chống đỡ kết luận". Chọn cách liệt kê đủ vì ba lý do:

1. README mục 5 định nghĩa false positive rất hẹp: chỉ tính ID **không tồn tại trong CSV hoặc sai định dạng**. Một `seller:` dựng được từ CSV không rơi vào cả hai, nên evidence thừa mà hợp lệ thì không bị trừ, còn thiếu thì mất recall.
2. Thứ tự trong ví dụ mẫu đúng bằng thứ tự một vòng lặp sinh đồng nhất.
3. Ví dụ mẫu phát trọn bộ ID dựng được của đơn đó, không bỏ sót gì.

Ảnh hưởng 34/50 case, mỗi case thêm đúng một `seller:`. Nhiều nhất 8 evidence/case, giới hạn là 10 nên không bao giờ phải cắt bớt.

Đo trên 50 case: mọi đơn chỉ có 1 seller, tối đa 3 item và 3 payment. Vì vậy việc thu hẹp entities về đúng item/seller vi phạm cho kết quả trùng khớp với liệt kê tất cả.

## 7. Các lớp kiểm tra

| Ở đâu | Kiểm tra gì |
|---|---|
| `PolicyEngine` | Luôn trả về kết quả, không ném lỗi giữa chừng |
| `AnswerCompiler` | Evidence ID đúng cú pháp **và** có thật trong CSV |
| `SubmissionGate` | Đúng enum, đúng giới hạn 5/10/3/3/5, `confidence ∈ [0,1]`, `case_status` khớp refund |
| `src/money.py` | Mọi phép tiền dùng `Decimal`, làm tròn 2 chữ số |
| `tests/test_golden.py` | Biên của từng rule và thứ tự ưu tiên giữa các rule |
| `audit.py` | Chạy lại 50 case, so từng field với `output/` |
| `make_submission.py` | Zip đúng 50 file, kiểm tra `.env` không bị commit |

Case nào fail hết mọi lớp vẫn nhận `gate.minimal_output()` — file vẫn đúng schema.

## 8. Trace

Chỉ `TraceWriter` được ghi trace. Mỗi case ghi ra `logging/trace_parts/EC_0NN.jsonl` riêng, cuối run mới nối lại theo thứ tự `EC_001`→`EC_050` — nên crash giữa chừng chạy lại không bị ghi trùng.

Các loại dòng: `run_start` · `case_start` · `shape` · `policy_engine` · `compile` · `agent_span` · `ballot` · `handoff` · `gate_check` · `case_end` · `run_end`.

`logging/metadata.json` sinh tự động lúc kết thúc: danh sách model, framework, runtime, git SHA, sha256 của trace và 50 file output.

## 9. Cách chạy

```bash
python run.py                 # đầy đủ: code + agent + trace
python run.py --no-agents     # chỉ bước 1, luôn có zip nộp được
python run.py --verify        # chạy lại từ cache, không cần mạng
python -m pytest tests/ -q    # golden tests
python audit.py               # chạy lại 50 case + bảng rủi ro
python make_submission.py     # audit -> zip -> checklist
```

## 10. Kết quả lớp agent

342 phiếu trên 50 case, 0 abstain, **21 phiếu khác với code (6.1%)**:

| Loại phiếu | Sai | Ghi chú |
|---|---:|---|
| `status_class`, `paid`, `multi_payment`, `payment_reconciled` | 0/192 | Việc dễ, model làm đúng hết |
| `primary_issue` (Policy Agent) | 0/50 | Xác nhận độc lập đúng cả 50 kết luận của `PolicyEngine` |
| `delivered_after_estimate` | 11/50 | So sánh ngày tháng |
| `carrier_after_limit` | 10/50 | So sánh ngày tháng |

Cả 21 lỗi đều rơi vào đúng một việc: so sánh hai chuỗi ngày tháng. Đây là giới hạn thật của model 8B, và là lý do phần so sánh được giao cho code.

Một chi tiết đáng ghi: phiếu `primary_issue` ban đầu sai 17/50 khi prompt liệt kê quy tắc dưới dạng văn xuôi. Viết lại thành các bước quyết định rõ ràng (F1–F6, R1–R6, dừng ở rule đầu tiên khớp) đưa về 0/50 — vẫn model đó, vẫn dữ liệu đó.

## 11. Hạn chế

- Bộ 50 case không có tình huống nhiều seller cùng trễ, nên nhánh chọn seller vi phạm mới chỉ được test bằng golden test, chưa gặp case thật.
- Nhánh fallthrough của `PolicyEngine` chưa từng chạy trên 50 case — nó là dự phòng, và cũng có nghĩa chưa được kiểm chứng thật.
- Agent hiện chỉ bỏ phiếu trên các dữ kiện máy móc. Nếu bộ case sau có tình huống thực sự mơ hồ, cần thêm nhánh cho phép ý kiến agent tham gia vào quyết định.
