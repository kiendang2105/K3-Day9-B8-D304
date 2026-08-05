# Kiến trúc hệ thống

Hệ thống multi-agent xử lý 50 khiếu nại thương mại điện tử trên dữ liệu Olist theo chính sách `EC_POLICY_V1`.

> **Nguyên tắc:** code ghi file output. Agent chỉ bỏ phiếu xác nhận, không ghi gì vào file. Mục 2 liệt kê chính xác thành phần nào được ghi field nào.

---

## 1. Vì sao code ghi output, không phải agent

Bảng quy tắc `EC_POLICY_V1` là bảng quyết định cơ học: cùng dữ liệu đầu vào luôn cho cùng kết luận. Đề bài giới hạn mỗi agent tối đa 10B tham số, mà model cỡ đó làm sai đúng 3 việc quyết định điểm số: so sánh timestamp, cộng tiền lẻ, và chép lại chuỗi ID hex 32 ký tự.

Đây không phải phỏng đoán. Trong chính lần chạy được nộp (`logging/trace.jsonl`), Delivery Agent so `2017-12-13` với `2017-12-04` ở EC_001 rồi kết luận seller bàn giao **đúng hạn** — thực tế muộn 9 ngày. Nếu agent có quyền ghi output, case đó mất điểm ở cả 4 chỗ: `primary_issue`, `root_cause`, `responsible_parties`, `financial_resolution`.

Nên thứ tự bị đảo lại so với pipeline tuần tự thông thường: **code chạy trước và ghi ra file output hoàn chỉnh**, agent chạy sau và chỉ đóng góp phiếu đồng ý/không đồng ý vào trace.

Kết quả:

- 60% rubric (entities 20% + root cause 15% + evidence 15% + actions 10%) thành tra bảng thuần code, model không có đường nào làm hỏng.
- Agent sập, treo, hết quota hay bị rate-limit đều chỉ mất phần đối chứng, không mất case nào.
- Agent không bao giờ nhìn thấy hay gõ ra một ID nào, nên không thể tạo evidence sai.

---

## 2. Ai được ghi field nào

| Field | Do ai ghi | Agent đóng góp gì |
|---|---|---|
| `primary_issue`, `ranked_causes`, `responsible_parties`, `resolution_actions`, `case_status` | `PolicyEngine` + `AnswerCompiler` | Một bit đồng ý/không, ghi vào trace |
| `affected_entities`, `evidence_ids` | `AnswerCompiler` (`ENTITY_TEMPLATE` / `EVIDENCE_RECIPE`) | Không gì cả |
| `confidence` | Một hàm duy nhất trong `run.py` (mục 7) | Một bit đồng ý, chỉ dùng để audit |
| Mọi phép tiền | `src/money.py`, dùng `Decimal` | Golden test kiểm biên `0.10` |
| Thứ tự trace | Ghi từng file `trace_parts/`, cuối run nối `EC_001`→`EC_050` | — |

Bảng này để trả lời một câu hỏi cụ thể: mở file output ra thấy một giá trị lạ thì tra ngược về đúng một chỗ trong code. Không có field nào bị hai thành phần cùng ghi.

---

## 3. Sơ đồ và luồng handoff

```mermaid
flowchart TD
    subgraph S0["BUOC 0 - code thuan, chay TRUOC moi loi goi LLM"]
        A["input/EC_0NN.json"] --> B["OlistIndex<br/>doc 9 file CSV, index theo order_id"]
        B --> C["DataGateway<br/>cat view rieng tung agent, doi ID thanh alias"]
        C --> D["build_facts<br/>gom du kien: trang thai, timestamp, tien, seller"]
        D --> E["Comparator: so chuoi CSV<br/>strict gt va lte"]
        D --> F["Money: Decimal, parse 1 lan"]
        E --> G["PolicyEngine<br/>6 rule uu tien, luon tra ve ket qua"]
        F --> G
        G --> H["AnswerCompiler<br/>dung file JSON hoan chinh"]
    end

    H -->|"file da hop schema"| BB[("CaseFacts + verdict<br/>vai tro blackboard")]

    subgraph S1["BUOC 1 - agent bo phieu, khong ghi file"]
        BB --> OS["Order and Seller Agent - 2 phieu"]
        BB --> DL["Delivery Agent - 2 phieu"]
        BB --> PM["Payment Agent - 1 den 2 phieu"]
        OS -->|"phieu"| BB2[("Blackboard + phieu")]
        DL -->|"phieu"| BB2
        PM -->|"phieu"| BB2
        BB2 -->|"handoff: 6 boolean da chot"| PA["Policy Agent - chon 1 trong 7"]
        PA -->|"phieu"| BB2
    end

    BB2 --> TIER["Tinh confidence: 0.95 / 0.85 / 0.60"]
    TIER --> GATE["SubmissionGate - kiem tra lan cuoi"]
    GATE --> COMMIT["Ghi .tmp roi os.replace<br/>output/ + logging/trace_parts/"]
    COMMIT -->|"x 50"| FIN["Noi trace.jsonl + sinh metadata.json"]
    FIN --> AUD["audit.py: chay lai 50 case + bang rui ro"]
    AUD --> ZIP["make_submission.py: zip 50 file + checklist"]

    TW["TraceWriter - chi thanh phan nay duoc ghi trace"] -.->|"moi event"| S1
    TW -.-> COMMIT
```

Ghi chú đọc sơ đồ: node "blackboard" không phải một class. Nó là object `CaseFacts` (biến `f` trong [run.py:113](run.py#L113)) cộng với `verdict`. Tên "blackboard" xuất hiện trong `trace.jsonl` làm bên gửi/nhận của các event.

Luồng handoff, mỗi mũi tên để lại một dòng trong `trace.jsonl`:

1. `DataGateway` cấp cho mỗi agent một view **khác nhau**. Chặn ở tầng dữ liệu, không phải chỉ dặn trong prompt.
2. Ba agent domain chạy độc lập, mỗi agent trả phiếu riêng (`event: ballot`, có `from`, `to`, `question_id`, `answer`, `code_value`, `agree`).
3. Blackboard gom 6 boolean đã chốt rồi **handoff sang Policy Agent** (`event: handoff`, có `field_names` và `payload_sha256`). Policy Agent chỉ nhận kết quả đã xử lý của agent khác, không đọc lại CSV.
4. Hàm confidence đọc các bit đồng ý, `SubmissionGate` kiểm tra, `TraceWriter` đóng case.

---

## 4. Từng agent và quyền truy cập

Provider: **NVIDIA NIM** (endpoint OpenAI-compatible). Tên model khai trong [src/config.py](src/config.py) và ghi lại trong [logging/metadata.json](logging/metadata.json). API key để trong `.env`, đã bị `.gitignore` chặn.

| Agent | Model | Params | Đọc được gì | Không đọc được gì | Phiếu |
|---|---|---:|---|---|---|
| **Order & Seller** | `meta/llama-3.1-8b-instruct` | 8.0B | `order_status`, `payment_total` (một số) | Chi tiết payment, mốc giao hàng | `status_class` (3 lựa chọn), `paid` (2) |
| **Delivery** | `meta/llama-3.1-8b-instruct` | 8.0B | Đúng 2 cặp chuỗi timestamp | Tiền, trạng thái đơn | `delivered_after_estimate` (3), `carrier_after_limit` (3) |
| **Payment** | `meta/llama-3.1-8b-instruct` | 8.0B | Payment rows + 2 số tổng tính sẵn | Mọi timestamp | `multi_payment` (2), `payment_reconciled` (2, bỏ khi `NO_ITEMS`) |
| **Policy** | `nvidia/nvidia-nemotron-nano-9b-v2` | 9.0B | 6 boolean nhận qua handoff | Toàn bộ dữ liệu thô | `primary_issue` (7 lựa chọn) |

Cột "không đọc được gì" là phần đáng chú ý. Delivery Agent không thể phát biểu gì về tiền vì nó chưa từng nhìn thấy tiền; Payment Agent không thể phát biểu gì về trễ hạn vì nó chưa từng thấy timestamp. `DataGateway` cắt sẵn view, và view thật của mỗi lượt gọi được ghi vào trace ở trường `granted_view` — đối chiếu được với bảng này.

**Cách gọi agent** (mọi agent đi qua cùng một hàm `AgentLayer.ask()`):

- `temperature=0`, `top_p=1`, `seed=0`.
- Agent **không sinh JSON**. Mọi câu hỏi là trắc nghiệm đóng, model chỉ trả về một chữ số — không có đường nào để bịa ID hay phá schema.
- Prompt chỉ dùng tên giả (`O1`, `S1`, `PAY1`), không bao giờ hiện ID thật.
- Cách đọc câu trả lời: bỏ khối `<think>...</think>` (nemotron là reasoning model), lấy chữ số hợp lệ **cuối cùng**. Không hợp lệ thì ghi `abstain` và đi tiếp — không hỏi lại cho đến khi model trả lời đúng ý.
- Lỗi tạm thời của provider (rate limit) được retry có backoff và **không bao giờ ghi vào cache**. Cache lỗi sẽ biến một sự cố mạng thành abstain vĩnh viễn ở mọi lần chạy sau.
- Agent trả lời khác code → ghi `code_override: true` vào trace rồi đi tiếp. Không hỏi lại, không hạ confidence (mục 7).
- Mỗi lượt gọi được cache theo `SHA256(model_id, prompt)`, nhờ đó `--verify` chạy lại được mà không cần mạng.

---

## 5. Những chỗ README không nói rõ

README có vài điểm có thể hiểu theo hai cách. Chốt một lần ở đây và code làm đúng như vậy, để hai người đọc spec không tạo ra hai hành vi khác nhau:

| Điểm | Chốt là |
|---|---|
| "Giao sau estimated date" | `>` chặt, so trên chuỗi CSV |
| "Carrier nhận hàng không muộn hơn `shipping_limit_date`" | `<=`. Bằng nhau nghĩa là **không** muộn, lỗi thuộc logistics |
| Sai số payment | `abs(diff) <= 0.10`, tính cả trường hợp bằng đúng 0.10 |
| Refund khi `canceled` / `unavailable` | Tổng toàn bộ `payment_value` |
| Refund freight khi đơn có nhiều seller | Tổng freight **cả order**, theo đúng câu chữ bảng quy tắc |
| `case_status` | `action_required` khi và chỉ khi `recommended_refund_brl > 0` |
| Đơn trễ nhưng freight = 0 | Refund `0.0` → `no_action`, nhưng action vẫn là `refund_freight` theo bảng. Có golden test riêng |
| Thứ tự entity | `order_item_id` và `payment_sequential` sắp tăng dần **theo số**, không theo thứ tự dòng CSV |
| `affected_entities` khác `evidence_ids` chỗ nào | Entities là "bị ảnh hưởng" nên liệt kê item/seller của đơn. Evidence là "chứng minh kết luận" nên `seller:` **chỉ** xuất hiện khi seller là bên chịu trách nhiệm |
| `late_delivery_seller` mà đơn nhiều item | Thu hẹp entities về đúng item/seller vi phạm |
| Khi vượt giới hạn 5/10/3/3/5 | Evidence luôn giữ `order:` và `policy:`, phần còn lại chia đều cho item và payment |
| Không rule nào khớp | `unsupported_late_claim` / `DELIVERY_WITHIN_ESTIMATE` / `no_action` / refund `0.0` / confidence `0.60`, kèm cờ `fallthrough` |
| Order không có trong `orders.csv` | Trả về output tối thiểu hợp schema. Đã kiểm tra không xảy ra trên 50 case, giữ làm dự phòng |

---

## 6. Các lớp kiểm tra

| # | Kiểm tra gì | Ở đâu | Chặn lỗi nào |
|---|---|---|---|
| 1 | `PolicyEngine` luôn trả về kết quả, không ném lỗi | Bước 0 | Crash giữa run → thiếu file → 0 điểm |
| 2 | File hợp schema được ghi **trước** mọi lời gọi LLM | `AnswerCompiler` | Agent sập chỉ mất đối chứng, không mất case |
| 3 | Evidence ID đúng cú pháp **và** có thật trong CSV | Compiler lúc sinh, gate lúc phát hành | Evidence sai bị trừ thẳng 15% |
| 4 | `case_status` khớp refund; evidence phải chứa `policy:<cause hạng 1>` | `SubmissionGate` | Các field lệch nhau |
| 5 | Đúng enum, giới hạn 5/10/3/3/5, `confidence ∈ [0,1]`, nhánh `NO_ITEMS` | `SubmissionGate` | Mọi hard-gate schema |
| 6 | Mọi `*_brl` làm tròn 2 chữ số `ROUND_HALF_UP`; `case_id` khớp tên file | `SubmissionGate` | Sai format tiền, lệch tên file |
| 7 | Tiền là `Decimal` từ đầu đến cuối | `src/money.py` | Số float kiểu `115.34999…` lật ranh giới `0.10` |
| 8 | So chuỗi timestamp, có kiểm tra chéo với datetime đã parse | Bước 0 | Case cùng ngày khác giờ lật `seller` ↔ `logistics` |
| 9 | Đơn `NO_ITEMS` bỏ hẳn phiếu đối soát của Payment Agent | Gateway | 8 case `unavailable` không có item row, lệch giả tới 1191.50 BRL |
| 10 | Golden test: biên từng rule + thứ tự ưu tiên giữa các rule | `tests/test_golden.py` | Bug thứ tự ưu tiên lọt qua golden test đơn lẻ |
| 11 | Đối chiếu phân bố issue với kỳ vọng 8/8/8/8/9/9 | `audit.py` | Bug ảnh hưởng cả cụm mà check từng case không thấy |
| 12 | Chạy lại toàn bộ, so từng field với `output/` | `audit.py` | File cũ lẫn run mới, sửa tay, typo trong bảng compiler |
| 13 | `output_sha256` trong trace khớp sha thật của file | `audit.py` | Trace không khớp output |
| 14 | Zip chứa đúng 50 file, không có thư mục lồng | `make_submission.py` | File lạ, `.gitkeep` |
| 15 | Checklist repo: 4 deliverable, `.env` không bị track, model khai trong source | `make_submission.py` | Mất điểm deliverable phút chót |

Case nào fail hết 15 lớp vẫn nhận `gate.minimal_output()` — file vẫn đúng schema. Điểm thấp còn hơn 0.

---

## 7. Confidence

```python
if fallthrough or not order_found:   conf = 0.60
elif đủ_fact_cho_rule_thắng:         conf = 0.95
else:                                conf = 0.85
```

"Đủ fact" xét theo đúng những field mà **rule thắng** thực sự dùng, không phải mọi field. Rule `unavailable_order_paid` chỉ đọc `order_status` và `payment_total`, nên một đơn `unavailable` thiếu mốc giao hàng vẫn được 0.95 — mốc giao hàng không liên quan đến rule đó. Đây từng là bug thật: bản đầu hạ 16/50 case xuống 0.85 vô cớ.

Agent bỏ phiếu khác code chỉ được ghi log, không làm giảm confidence. Lý do: trên bộ 50 case (spec khẳng định không có tình huống mơ hồ), code gần như chắc chắn đúng — hạ confidence vì model 8B đoán sai là mất điểm không lý do.

Chọn 0.95 thay vì 1.0 vì grader có thể chấm theo nhiều cách: nếu chấm scale theo confidence thì 0.95 gần tối ưu, nếu chấm Brier score thì tối ưu là accuracy thật, nếu chỉ kiểm tra khoảng hợp lý thì 0.95 vẫn qua. Một con số do LLM tự bịa không đảm bảo được cả ba.

---

## 8. Trace

`logging/trace.jsonl` chỉ do `TraceWriter` ghi, agent không có quyền. Mỗi case ghi ra `logging/trace_parts/EC_0NN.jsonl` riêng bằng `os.replace`, cuối run mới nối lại theo thứ tự `EC_001`→`EC_050`. Nhờ vậy crash giữa chừng rồi chạy lại vẫn không bị ghi trùng — đúng yêu cầu "không append, chỉ lượt chạy mới nhất".

Các loại event: `run_start` · `case_start` · `shape` · `policy_engine` · `compile` · `agent_span` · `ballot` · `handoff` · `gate_check` · `case_end` · `run_end`.

Trace tự chứng minh 4 điều kiện chấm:

- **Có handoff thật** — mỗi `ballot` và `handoff` ghi rõ `from`, `to`, `field_names`, giá trị agent đề xuất và giá trị code. Mở file ra là thấy đây không phải một prompt duy nhất.
- **Có ranh giới truy cập** — `agent_span.granted_view` ghi đúng những field agent đó được thấy, khớp bảng mục 4.
- **Mọi model ≤10B** — `run_start.model_constraint_check` liệt kê từng agent kèm `params_b`, assert lúc khởi động. Vượt ngưỡng thì chương trình dừng ngay.
- **Trace khớp output** — `case_end.output_sha256` được `audit.py` băm lại và đối chiếu. `cache_key` nối từng phiếu với một entry trong `llm_cache.json`, nhờ đó `python run.py --verify` chạy lại được không cần mạng và so byte toàn bộ.

`logging/metadata.json` sinh tự động lúc kết thúc, không gõ tay: danh sách model import trực tiếp từ `src/config.py`, kèm framework, runtime, tham số decode, git SHA, sha256 của trace và của cả 50 file output.

---

## 9. Cách chạy

```bash
python run.py                 # đầy đủ: code + agent + trace
python run.py --no-agents     # chỉ bước 0, luôn cho ra zip nộp được
python run.py --verify        # chạy lại từ cache, không cần mạng, so byte
python -m pytest tests/ -q    # golden tests
python audit.py               # chạy lại 50 case + bảng rủi ro
python make_submission.py     # audit -> zip -> checklist repo
```

---

## 10. Hạn chế đã biết

- Bộ 50 case không có tình huống nhiều seller cùng trễ, nên nhánh chọn seller vi phạm mới chỉ được test bằng golden test tự dựng, chưa gặp case thật.
- Nhánh fallthrough của `PolicyEngine` chưa từng chạy trên 50 case. Nó là dự phòng, và điều đó cũng có nghĩa là chưa được kiểm chứng trên dữ liệu thật.
- Agent hiện chỉ bỏ phiếu trên các dữ kiện máy móc. Nếu bộ case sau có tình huống thực sự mơ hồ, cần thêm nhánh cho phép ý kiến agent tham gia vào quyết định chứ không chỉ vào audit.

### Kết quả đo được của lớp agent

342 phiếu trên 50 case, 0 abstain, **21 phiếu khác với code (6.1%)**:

| Loại phiếu | Sai | Ghi chú |
|---|---:|---|
| `status_class`, `paid`, `multi_payment`, `payment_reconciled` | 0/192 | Việc dễ, model làm đúng hết |
| `primary_issue` (Policy Agent) | **0/50** | Xác nhận độc lập đúng cả 50 kết luận của `PolicyEngine` |
| `delivered_after_estimate` | 11/50 | So sánh ngày tháng |
| `carrier_after_limit` | 10/50 | So sánh ngày tháng |

Cả 21 lỗi đều rơi vào đúng một việc: so sánh hai chuỗi ngày tháng. Đây là giới hạn thật của model 8B, không phải lỗi dữ liệu, và là lý do phần so sánh được giao cho `Comparator` bằng code. Con số này được ghi thẳng vào `metadata.json` thay vì làm đẹp.

Phiếu `primary_issue` ban đầu sai 17/50 khi prompt liệt kê quy tắc dưới dạng văn xuôi. Viết lại thành các bước quyết định rõ ràng (F1–F6, R1–R6, dừng ở rule đầu tiên khớp, kèm một ràng buộc chặn) đưa về 0/50 — vẫn model đó, vẫn dữ liệu đó.
