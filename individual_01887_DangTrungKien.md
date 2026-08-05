# Báo cáo cá nhân — Day 9: Multi-Agent A2A

## 1. Thông tin cá nhân

| Thông tin | Nội dung |
|---|---|
| Họ và tên | Đặng Trung Kiên |
| MSSV | 2A202601887 |
| Khóa/Lớp | K3 |
| Vai trò chính | Policy, Verification và Integration Engineer |
| Ngày hoàn thành | 2026-08-05 |

Tên báo cáo `individual_01887_DangTrungKien.md` sử dụng đúng 5 số cuối MSSV và
họ tên viết liền không dấu theo quy ước nộp bài.

## 2. Vai trò và phạm vi công việc

### Phần việc sở hữu

| Module/deliverable | File/hàm phụ trách | Input nhận vào | Output bàn giao | Trạng thái |
|---|---|---|---|---|
| EC_POLICY_V1 | `agents.py`, `PolicyAgent.analyze` | Order, payment và delivery finding | Issue, root cause, party, refund, action | Hoàn thành |
| Orchestration | `orchestrator.py`, `CoordinatorAgent` | 50 case đã parse | Candidate output và handoff trace | Hoàn thành |
| Verification | `verifier.py`, `validate_cli.py` | Candidate JSON và source finding | Pass/fail có nguyên nhân | Hoàn thành |
| Runtime artifacts | `cli.py` | Verified resolution | 50 JSON, trace, metadata | Hoàn thành |
| Tài liệu kiến trúc | `architecture.md` | Thiết kế và runtime thực tế | Sơ đồ, quyền truy cập, contract | Hoàn thành |

### Việc hỗ trợ ngoài phạm vi chính

| Hoạt động | Module được hỗ trợ | Kết quả |
|---|---|---|
| Chuẩn hóa CSV và tiền tệ | Order/Seller và Payment Agent | Index đúng 50 order; tính tiền bằng `Decimal` |
| Kiểm thử tích hợp | Toàn pipeline | Hai test qua; validator qua cho đủ 50 case |
| Sửa mẫu báo cáo sai ngữ cảnh | Báo cáo cá nhân | Thay câu hỏi Crossref/RAG bằng luồng Olist dispute resolution |

## 3. Kết quả theo vai trò

| Nhiệm vụ đã thực hiện | File/hàm/artifact liên quan | Kết quả bàn giao | Cách xác minh |
|---|---|---|---|
| Áp đúng sáu policy rule theo priority | `src/ecommerce_dispute/agents.py` | 50 decision thuộc đủ 6 issue | `python validate_outputs.py` |
| Xác minh entity/evidence và tiền | `src/ecommerce_dispute/verifier.py` | 50 verification pass | Tìm `verification_passed` trong trace |
| Sinh output | `output/EC_001.json`…`EC_050.json` | Chính xác 50 JSON | Đếm file và chạy validator |
| Ghi audit artifact | `trace.jsonl`, `metadata.json` | 1.021 trace record, 300 inference thật | Đọc `run_completed` cuối trace |
| Kiểm thử end-to-end | `tests/test_pipeline.py` | 2/2 test pass | `python -m unittest discover -s tests -v` |

Artifact cụ thể là bộ 50 output đã được kiểm tra lại từ CSV. Lần chạy chính thức
cho phân bố: 8 canceled paid, 8 unavailable paid, 8 seller-late, 8
logistics-late, 9 valid split payment và 9 unsupported late claim. Cả sáu agent
đều gọi model đúng 50 lần; tổng 69.341 token, 0 API retry và 19 override được
ghi minh bạch trong trace.

## 4. Giải thích phần kỹ thuật đã thực hiện

### Vấn đề cần giải quyết

Một lời khiếu nại không đủ để kết luận trách nhiệm. Pipeline phải join order với
item và payment, so sánh các timestamp, áp policy theo priority, tính đúng refund
và chỉ đưa ra evidence có row nguồn. Kết quả còn phải đúng schema và các giới hạn
để không bị hard gate.

### Cách triển khai

`OlistRepository` scan CSV một lần và chỉ giữ các row thuộc 50 order. Coordinator
dùng Llama 3.1 8B lập route rồi gửi case đến Order/Seller, Payment và Delivery
Agent. Mỗi agent thực hiện một API inference và trả finding có cấu trúc. Policy
Agent dùng model chọn rule; nếu model bất đồng, sự kiện override được ghi vào
trace và guardrail tất định giữ quyền quyết định cuối. Coordinator dựng JSON,
sau đó Verifier vừa đối chiếu ID, tiền và policy, vừa gọi model review.

Tiền được xử lý bằng `Decimal` và làm tròn hai chữ số. Split payment dùng số
payment row, không dùng số installment. Seller vi phạm được xác định theo từng
item bằng carrier date lớn hơn `shipping_limit_date`.

### Input, output và contract

| Thành phần | Mô tả |
|---|---|
| Input | `EC_001.json`…`EC_050.json`, khóa tra cứu `claimed_order_id` |
| Output | JSON theo schema mục 6 của README, cùng tên case |
| Module phụ thuộc | Repository, domain agents, Policy Agent, Verifier Agent |
| Module sử dụng output | Validator và file ZIP nộp bài |
| Điều kiện lỗi cần xử lý | Thiếu order, seller không tồn tại, không rule nào khớp, evidence sai, lệch tiền, thiếu/thừa output |

### Cách xác minh

```powershell
python run.py
python validate_outputs.py
python -m unittest discover -s tests -v
python package_submission.py
python audit_submission.py
```

- **Kết quả mong đợi:** đủ 50 output, không có ID giả, tổng tiền và policy đúng.
- **Kết quả thực tế:** `PASS: exactly 50 outputs satisfy schema, references, money and policy`; 2 test `OK`.
- **Artifact/log:** `output/`, `trace.jsonl`, `metadata.json`; không chứa secret.

## 5. Một quyết định kỹ thuật quan trọng

- **Bối cảnh:** Policy được mô tả bằng sáu rule định lượng, trong khi output phải tái lập chính xác cho mọi lần chạy.
- **Các phương án đã cân nhắc:** chỉ dùng LLM để tự tính và quyết định; hoặc dùng model ≤10B cho mọi agent kết hợp typed finding và deterministic guardrail.
- **Phương án đã chọn:** mọi agent gọi `meta-llama/llama-3.1-8b-instruct` (8B raw parameters) qua OpenRouter; phép tính và verifier vẫn có guardrail tất định.
- **Lý do:** đáp ứng yêu cầu model AI ≤10B mà vẫn giảm hallucination, giữ tính tiền chính xác và có thể tái hiện. API key nằm trong `.env`, tên model nằm trong source.
- **Bằng chứng quyết định phù hợp:** run hợp lệ có 300 model inference cho 50 case, request ID và token usage trong trace, đồng thời 50/50 case qua verifier và validator.

## 6. Một lỗi hoặc blocker đã xử lý

- **Triệu chứng:** ở EC_001, model từng trả `late_delivery_logistics` trong khi dữ liệu cho thấy seller giao carrier sau `shipping_limit_date`.
- **Bước tái hiện:** chạy `python run.py` với Llama 3.1 8B qua OpenRouter và đối chiếu model decision với finding đã chuẩn hóa.
- **Nguyên nhân gốc:** model 8B có thể hiểu sai priority hoặc trả nhãn tự do dù prompt đã cung cấp policy.
- **Cách xử lý:** siết enum trong prompt, chuẩn hóa alias và thêm `model_guardrail_override`. Model vẫn được gọi bắt buộc, nhưng dữ liệu CSV và policy tất định giữ quyền quyết định cuối.
- **Cách xác minh sau khi sửa:** run đủ 50 case có đúng 300 model inference, 19 override được trace, 50 verification pass và validator báo PASS.
- **Điều học được:** model call chứng minh tính agentic, còn guardrail và audit trail bảo đảm correctness; không nên che giấu hoặc tin mù quáng vào kết quả model.

## 7. Hiểu biết về luồng end-to-end

1. Mỗi input cung cấp `claimed_order_id`; repository dùng khóa này để lấy order,
   item, seller và toàn bộ payment row liên quan.
2. Order/Seller Agent xác định trạng thái, tổng item/freight và seller bàn giao
   trễ; Payment Agent cộng payment và đối soát; Delivery Agent xác định đơn giao
   trễ hay đúng hạn.
3. Coordinator handoff ba finding cho Policy Agent. Policy được áp theo đúng thứ
   tự ưu tiên nên canceled/unavailable không bị một rule thấp hơn ghi đè.
4. Policy Agent trả issue, root cause, bên chịu trách nhiệm, refund và action.
   Coordinator ánh xạ chúng sang output schema và evidence ID có nguồn.
5. Verifier kiểm tra schema, giới hạn, entity/evidence, tiền và policy. Chỉ case
   qua kiểm tra mới được ghi output. Sau cùng validator đọc lại đủ 50 file,
   metadata ghi môi trường chạy, còn trace chứng minh phân công và handoff thực tế.

## 8. Cam kết của thành viên

Người nộp tự đánh dấu và ký sau khi đọc, chạy lại các lệnh kiểm chứng:

- [x] Nội dung báo cáo phản ánh đúng phần việc và mức hiểu của tôi.
- [x] Tôi có thể giải thích luồng end-to-end, không chỉ module mình phụ trách.
- [x] Tôi không ghi “đã chạy thành công” cho phần chưa được kiểm chứng.
- [x] Báo cáo không chứa `.env`, API key, token hoặc secret.
- [x] Báo cáo này không phải bản sao nguyên văn báo cáo của thành viên khác.

**Họ và tên:** Đặng Trung Kiên

**Ngày xác nhận:** 2026-08-05
