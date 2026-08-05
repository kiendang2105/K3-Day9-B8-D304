# Kiến trúc hệ thống Multi-Agent E-commerce Dispute Resolution

## 1. Mục tiêu và nguyên tắc

Hệ thống xử lý 50 khiếu nại Olist theo `EC_POLICY_V1`. Kết luận chỉ dựa trên
dữ liệu có thể kiểm chứng trong CSV và policy công bố trong đề bài. Pipeline
không suy diễn refund ledger, transaction ID, tracking checkpoint hay bằng
chứng giao sai/giao thiếu vì dataset không có các dữ liệu này.

Tất cả agent dùng model `meta-llama/llama-3.1-8b-instruct` qua OpenRouter API.
Model có 8B raw parameters, dưới giới hạn 10B của đề bài. Tên model và kích thước
được khai báo trực tiếp tại `src/ecommerce_dispute/config.py`; chỉ API key được
đọc từ `.env`. Rule engine tất định vẫn được giữ làm guardrail cho phép tính
tiền, ID và policy, không thay thế lượt inference bắt buộc của agent.

## 2. Sơ đồ agent và luồng handoff

```mermaid
flowchart LR
    I[50 input JSON] --> C[Coordinator Agent]
    C -->|case + order_id| OS[Order & Seller Agent]
    C -->|case + order_id| P[Payment Agent]
    C -->|order timestamps| D[Delivery Agent]
    OS -->|order_seller_finding| C
    P -->|payment_finding| C
    D -->|delivery_finding| C
    C -->|normalized_domain_findings| PA[Policy Agent]
    PA -->|policy_decision| C
    C -->|candidate_resolution| V[Verifier Agent]
    V -->|verified_resolution| C
    C --> O[50 output JSON]

    CSV[(Olist CSV)] --> OS
    CSV --> P
    CSV --> R[Read-only Repository]
    R --> C
    C --> T[trace.jsonl]
    C --> M[metadata.json]
    LLM[OpenRouter / Llama 3.1 8B]
    C <-->|AI route| LLM
    OS <-->|AI analysis| LLM
    P <-->|AI analysis| LLM
    D <-->|AI analysis| LLM
    PA <-->|AI policy decision| LLM
    V <-->|AI verification| LLM
```

Mỗi mũi tên có nhãn là một handoff thực tế. Handoff được ghi thành record
`event="handoff"` trong `logging/trace.jsonl`, gồm `case_id`, agent gửi, agent
nhận và tên artifact. Coordinator không giả lập nhiều vai trò trong một prompt;
từng domain agent là một class riêng, tạo finding riêng và chỉ trao đổi qua
contract chuẩn hóa.

Mỗi case tạo đúng sáu lượt inference: Coordinator, ba domain agent, Policy và
Verifier. Với 50 case, một run hợp lệ phải có đúng 300 record
`model_inference_completed`; pipeline dừng nếu thiếu bất kỳ lượt gọi nào.
Nếu model trả route, policy issue hoặc verdict không nhất quán với contract đã
kiểm chứng, pipeline ghi `model_guardrail_override` và dùng kết quả tất định.
Không có bất đồng nào bị che giấu hoặc làm thay đổi phép tính/evidence nguồn.

## 3. Vai trò và quyền truy cập

| Agent | Vai trò | Dữ liệu được đọc | Dữ liệu được ghi |
|---|---|---|---|
| Coordinator | Nhận case, dùng AI lập route, điều phối và tổng hợp | Input đã parse và finding của các agent | Output, AI route và trace điều phối |
| Order & Seller | Dùng AI review order, seller và `shipping_limit_date` | Orders, items và seller index | Finding có AI assessment và trace |
| Payment | Dùng AI review tổng tiền và split payment | Payments và tổng item/freight | Finding có AI assessment và trace |
| Delivery | Dùng AI review actual/estimated delivery | Timestamp order đã chuẩn hóa | Finding có AI assessment và trace |
| Policy | Dùng AI áp dụng policy theo priority | Ba domain finding và `EC_POLICY_V1` | AI decision; guardrail ghi override nếu bất đồng |
| Verifier | Dùng AI review sau kiểm tra schema, ID, tiền và policy | Candidate output và finding nguồn | AI review kết hợp deterministic final gate |

`OlistRepository` là lớp đọc CSV duy nhất. Nó scan file một lần và chỉ index 50
order thuộc phạm vi, đồng thời xác nhận seller của item có thật. Dataset product,
review, customer và geolocation không được dùng vì output contract và sáu policy
rule không yêu cầu các thuộc tính này.

## 4. Handoff contract

### `order_seller_finding`

- Order row và danh sách item theo `order_item_id`.
- Tổng `price`, tổng `freight_value` bằng `Decimal`.
- Seller IDs theo thứ tự xuất hiện.
- Item và seller vi phạm khi
  `order_delivered_carrier_date > shipping_limit_date`.

### `payment_finding`

- Payment rows theo `payment_sequential`.
- Tổng `payment_value`.
- Tổng kỳ vọng `item_total + freight_total`.
- Chênh lệch đối soát, `is_reconciled` với sai số tối đa `0.10 BRL`.
- `is_split=true` khi có từ hai payment row.

### `delivery_finding`

- `is_late=true` khi ngày giao khách thực tế sau estimated date.
- `is_within_estimate=true` khi ngày giao không muộn hơn estimated date.
- Timestamp trống không được tự suy diễn thành đã giao.

### `policy_decision`

- Primary issue, case status và confidence.
- Root-cause code và responsible parties.
- Recommended refund và resolution action.

### `candidate_resolution`

JSON đủ bảy field cấp cao theo output schema. Verifier chỉ trả
`verified_resolution` nếu mọi phép kiểm tra đều qua; lỗi làm dừng pipeline trước
khi coi case là hoàn thành.

## 5. Thứ tự quyết định policy

Policy Agent đánh giá lần lượt và dừng tại rule đầu tiên phù hợp:

1. `canceled_order_paid` → hoàn toàn bộ payment, platform chịu trách nhiệm.
2. `unavailable_order_paid` → hoàn toàn bộ payment, platform chịu trách nhiệm.
3. `late_delivery_seller` → hoàn freight, seller giao carrier quá hạn chịu trách nhiệm.
4. `late_delivery_logistics` → hoàn freight, logistics provider chịu trách nhiệm.
5. `valid_split_payment` → không hoàn tiền, giải thích payment đã đối soát đúng.
6. `unsupported_late_claim` → không hoàn tiền, bác yêu cầu giao trễ không có căn cứ.

Mọi tổng tiền dùng `Decimal`, làm tròn hai chữ số. `payment_value` được cộng theo
payment row, không nhân với số installment.

## 6. Cơ chế kiểm chứng

Verifier kiểm tra độc lập các nhóm sau:

- Đúng schema, enum, giới hạn số lượng và `confidence` trong `[0, 1]`.
- Entity ID có row nguồn và đúng format `<order_id>:<sequential_id>`.
- Evidence ID tồn tại trực tiếp trong CSV hoặc là root-cause policy hợp lệ.
- Tổng item, freight và payment khớp CSV đến hai chữ số.
- Refund, responsible party, root cause và action khớp policy decision.
- Thư mục nộp có chính xác `EC_001.json` đến `EC_050.json`.

Hai lớp kiểm tra được dùng: Verifier Agent chặn từng case trong lúc chạy và
`validate_outputs.py` đọc lại toàn bộ 50 file sau khi ghi.

## 7. Trace, metadata và khả năng tái lập

- `logging/trace.jsonl` bị truncate khi bắt đầu run, nên chỉ chứa lần chạy mới nhất.
- Trace ghi `run_started`, phân tích từng agent, mọi handoff, verification,
  `output_written`, `run_completed` và từng `model_inference_completed`.
- Model trace có request ID, configured/resolved model, provider, token usage,
  latency và SHA-256 của response; không ghi API key.
- `logging/metadata.json` ghi model, parameter size, framework, Python/platform,
  thời điểm chạy, số case, phân bố issue và tổng token API.
- Không secret hoặc nội dung `.env` nào được ghi vào output, trace hay metadata.

## 8. Cách chạy

```powershell
Copy-Item .env.example .env
# Điền OPENROUTER_API_KEY vào .env
python run.py
python validate_outputs.py
python -m unittest discover -s tests -v
python package_submission.py
```

Lần chạy thật được lưu trong repo đã xử lý 50 case, tạo 300 inference bằng
Llama 3.1 8B và 50 verification pass. Trace có 19 guardrail override, 0 API
retry; metadata ghi 69.341 token. ZIP nộp bài chỉ chứa `output/EC_*.json`, không
bao gồm source hoặc audit log.
