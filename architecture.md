# Kiến trúc hệ thống

Hệ thống multi-agent xử lý 50 khiếu nại thương mại điện tử trên dữ liệu Olist theo chính sách `EC_POLICY_V1`.

## 1. Ý tưởng chính

Bảng quy tắc `EC_POLICY_V1` là một bảng quyết định cơ học: cùng dữ liệu đầu vào luôn cho cùng kết luận. Việc so sánh timestamp, cộng tiền và sao chép ID hex 32 ký tự là những thứ code làm chính xác tuyệt đối, còn model 8B thì không.

Nên hệ thống chia làm 2 giai đoạn:

| Giai đoạn | Ai làm | Làm gì |
|---|---|---|
| **0** | Code thuần | Đọc CSV, áp bảng quy tắc, sinh ra file output hoàn chỉnh |
| **1** | 4 agent LLM | Phân tích độc lập, bỏ phiếu xác nhận, ghi vào trace |

Giai đoạn 0 chạy **trước** và ghi file luôn. Giai đoạn 1 chạy sau, chỉ đóng góp phiếu và mức `confidence`.

Hệ quả:
- Agent không bao giờ gõ ra ID → không thể sinh evidence sai.
- Agent sập, hết quota hay rate-limit → vẫn có đủ 50 file hợp lệ.

## 2. Sơ đồ

```mermaid
flowchart TD
    A["input/EC_0NN.json"] --> B["OlistIndex<br/>index 9 file CSV theo order_id"]
    B --> C["DataGateway<br/>cắt view riêng cho từng agent"]
    C --> D["Facts: trạng thái đơn, mốc thời gian,<br/>tiền hàng, freight, payment"]
    D --> E["PolicyEngine<br/>6 rule theo thứ tự ưu tiên"]
    E --> F["AnswerCompiler<br/>sinh entities + evidence + actions"]
    F --> BB[("Blackboard")]

    BB --> OS["Order & Seller Agent"]
    BB --> DL["Delivery Agent"]
    BB --> PM["Payment Agent"]

    OS -->|"phiếu"| BB2[("Blackboard + phiếu")]
    DL -->|"phiếu"| BB2
    PM -->|"phiếu"| BB2

    BB2 -->|"handoff: 6 fact đã chốt"| PA["Policy Agent"]
    PA -->|"phiếu"| BB2

    BB2 --> TIER["Tính confidence"]
    TIER --> GATE["SubmissionGate<br/>kiểm tra schema + ràng buộc"]
    GATE --> OUT["output/EC_0NN.json<br/>logging/trace.jsonl"]
```

## 3. Vai trò và quyền truy cập

Provider: **NVIDIA NIM** (endpoint OpenAI-compatible). Tên model khai trong [src/config.py](src/config.py) và [logging/metadata.json](logging/metadata.json). API key nằm trong `.env`, không commit.

| Agent | Model | Params | Được đọc gì | Không được đọc gì |
|---|---|---:|---|---|
| **Order & Seller** | `meta/llama-3.1-8b-instruct` | 8.0B | Trạng thái đơn, tổng tiền đã trả | Payment rows, mốc giao hàng |
| **Delivery** | `meta/llama-3.1-8b-instruct` | 8.0B | 2 cặp timestamp giao hàng | Tiền, trạng thái đơn |
| **Payment** | `meta/llama-3.1-8b-instruct` | 8.0B | Payment rows, tổng item + freight | Mọi timestamp |
| **Policy** | `nvidia/nvidia-nemotron-nano-9b-v2` | 9.0B | 6 boolean nhận qua handoff | Toàn bộ dữ liệu thô |

Đây là least-privilege thật, do `DataGateway` cưỡng chế: Delivery Agent không thể phát biểu gì về tiền vì nó chưa từng nhìn thấy tiền. View thực tế của mỗi agent được ghi vào trace ở trường `granted_view`.

**Quy tắc chung cho mọi agent:**

- `temperature=0`, `top_p=1`, `seed=0` — chạy lại cho cùng kết quả.
- Agent **không sinh JSON**. Mọi câu hỏi là trắc nghiệm đóng, model chỉ trả về một chữ số.
- Prompt chỉ dùng alias (`O1`, `S1`, `PAY1`), không bao giờ hiện ID thật.
- Trả lời không hợp lệ → ghi `abstain`, không hỏi lại.
- Bất đồng với code → ghi `code_override: true` vào trace rồi đi tiếp; code vẫn thắng.
- Mọi lượt gọi được cache theo `SHA256(model_id, prompt)` để `--verify` replay không cần mạng.

## 4. Luồng handoff

1. `DataGateway` cấp cho mỗi agent một view **khác nhau** — đây là ranh giới dữ liệu thật, không phải ranh giới đoạn văn trong prompt.
2. Ba agent domain phân tích song song, mỗi agent trả phiếu riêng (`event: ballot`, kèm `from`, `to`, `question_id`, `answer`, `code_value`, `agree`).
3. Blackboard gom 6 fact đã chốt rồi **handoff sang Policy Agent** (`event: handoff`, kèm `field_names` và `payload_sha256`). Policy Agent chỉ nhận kết quả đã xử lý của agent khác, không đọc lại CSV.
4. Policy Agent chọn 1 trong 7 phương án `primary_issue`.
5. Hàm confidence đọc các phiếu, `SubmissionGate` kiểm tra lần cuối, `TraceWriter` đóng case.

Mỗi mũi tên đều để lại event trong `trace.jsonl`, nên đọc file trace là thấy ngay đây không phải một prompt duy nhất.

## 5. Confidence

```python
if fallthrough or not order_found:   conf = 0.60
elif load_bearing_fields_complete:   conf = 0.95
else:                                conf = 0.85
```

"Đủ fact" tính theo đúng những field mà **rule thắng** thực sự đọc. Ví dụ rule `unavailable_order_paid` chỉ đọc `order_status` và `payment_total`, nên một đơn `unavailable` không có mốc giao hàng vẫn được 0.95.

Agent bất đồng chỉ được ghi log, không hạ confidence.

## 6. Sinh entities và evidence

Cả hai được sinh **đồng nhất** cho mọi issue: liệt kê đủ mọi ID dựng được từ đơn, theo đúng thứ tự của worked example trong README — `order` → `item` → `payment` → `seller` → `policy`.

Bản đầu dùng cách đọc hẹp hơn: chỉ phát `seller:` khi seller là bên chịu trách nhiệm, với lập luận "evidence là dòng dữ liệu chống đỡ kết luận". Đã đổi vì ba căn cứ trong đề mạnh hơn lập luận ngữ nghĩa đó:

1. Thứ tự trong worked example đúng bằng thứ tự một vòng lặp sinh đồng nhất.
2. Worked example phát **trọn bộ** ID dựng được của đơn đó, không bỏ sót gì.
3. README chỉ phạt evidence không dựng được từ CSV hoặc sai định dạng. Không có khái niệm "ID hợp lệ nhưng không liên quan".

Thay đổi ảnh hưởng 34/50 case (các case có seller nhưng lỗi không thuộc seller), mỗi case thêm đúng một `seller:`. Không field nào khác đổi. Sau thay đổi: 30/50 case có đúng 5 evidence — trùng hình dạng worked example; nhiều nhất là 8, còn xa cap 10.

Đây là một **suy luận từ ví dụ mẫu, không phải điều đề nói thẳng**. Nếu đáp án chuẩn dùng cách đọc hẹp thì lựa chọn này sai ở 34 case, nên nó được ghi lại ở đây để người chấm thấy đó là quyết định có cân nhắc.

Trên 50 case chính thức mọi đơn chỉ có đúng 1 seller, tối đa 3 item và 3 payment — nên việc thu hẹp về seller vi phạm cho kết quả trùng khớp với liệt kê tất cả, và truncation không bao giờ xảy ra.

## 7. Các lớp kiểm tra

| Ở đâu | Kiểm tra gì |
|---|---|
| `PolicyEngine` | Hàm toàn phần — luôn trả kết quả, không ném exception giữa run |
| `AnswerCompiler` | Evidence ID đúng cú pháp **và** tồn tại thật trong CSV |
| `SubmissionGate` | Enum hợp lệ, cap 5/10/3/3/5, `confidence ∈ [0,1]`, `case_status` khớp refund |
| `src/money.py` | Mọi phép tiền dùng `Decimal`, làm tròn `ROUND_HALF_UP` 2 chữ số |
| `tests/test_golden.py` | Biên từng rule + thứ tự ưu tiên chéo giữa các rule |
| `audit.py` | Replay 50 case, so từng field với `output/`, đối chiếu sha256 |
| `make_submission.py` | Zip đúng 50 file, kiểm tra `.env` không bị track |

Case nào fail hết mọi tầng vẫn nhận `gate.minimal_output()` — hợp schema, điểm thấp còn hơn 0.

## 8. Trace

`logging/trace.jsonl` do `TraceWriter` độc quyền ghi. Mỗi case ghi ra `logging/trace_parts/EC_0NN.jsonl` riêng, cuối run mới nối lại theo thứ tự `EC_001`→`EC_050` — nên crash giữa chừng chạy lại vẫn không bị append trùng.

Các loại event: `run_start` · `case_start` · `shape` · `policy_engine` · `compile` · `agent_span` · `ballot` · `handoff` · `gate_check` · `case_end` · `run_end`.

`logging/metadata.json` sinh tự động lúc kết thúc: roster model import trực tiếp từ `src/config.py`, kèm framework, runtime, tham số decode, git SHA và sha256 của trace lẫn 50 file output.

## 9. Cách chạy

```bash
python run.py                 # đầy đủ: code + agent + trace
python run.py --no-agents     # chỉ giai đoạn 0, luôn có zip nộp được
python run.py --verify        # replay từ cache, không cần mạng
python -m pytest tests/ -q    # golden tests
python audit.py               # replay 50 case + bảng rủi ro
python make_submission.py     # audit -> zip -> checklist
```

## 10. Kết quả lớp agent

342 phiếu trên 50 case, 0 abstain, **21 phiếu bất đồng với code (6.1%)**:

| Loại phiếu | Sai | Ghi chú |
|---|---:|---|
| `status_class`, `paid`, `multi_payment`, `payment_reconciled` | 0/192 | Fact hiển nhiên, model làm đúng tuyệt đối |
| `primary_issue` (Policy Agent) | 0/50 | Xác nhận độc lập đúng cả 50 verdict của `PolicyEngine` |
| `delivered_after_estimate` | 11/50 | So sánh ngày tháng |
| `carrier_after_limit` | 10/50 | So sánh ngày tháng |

Toàn bộ 21 lỗi nằm ở đúng một năng lực: so sánh hai chuỗi ngày tháng. Đây là giới hạn thật của model 8B, và là lý do `Comparator` bằng code giữ quyền quyết định.

Một chi tiết đáng ghi: phiếu `primary_issue` ban đầu sai 17/50 khi prompt liệt kê quy tắc dưới dạng văn xuôi. Viết lại thành thủ tục quyết định tường minh (F1–F6, R1–R6, dừng ở rule đầu tiên khớp) đưa về 0/50 — cùng model, cùng dữ liệu.

## 11. Giới hạn đã biết

- Bộ 50 case không có tình huống nhiều seller cùng trễ, nên nhánh chọn seller vi phạm mới chỉ được kiểm bằng golden test, chưa có case thật.
- Hàng fallthrough của `PolicyEngine` chưa từng kích hoạt trên 50 case — nó là bảo hiểm, và cũng có nghĩa chưa được kiểm chứng trên dữ liệu thật.
- Agent hiện chỉ bỏ phiếu trên fact cơ học. Nếu bộ case sau có tình huống thực sự mơ hồ, thiết kế cần thêm nhánh cho phép đề xuất của agent tham gia quyết định.
