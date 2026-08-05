# Member Role Report — Day 9: Multi Agent A2A

## 1. Thông tin cá nhân

| Thông tin       | Nội dung                                            |
| --------------- | --------------------------------------------------- |
| Họ và tên       | TRẦN DUY HOÀNH                                      |
| MSSV            | 01777                                               |
| Khóa/Lớp        | K3                                                  |
| Vai trò chính   | Multi-Agent Lead Engineer & LLM Integration Specialist |
| Ngày hoàn thành | 2026-08-05                                          |

## 2. Vai trò và phạm vi công việc

### Phần việc sở hữu

| Module/deliverable | File/hàm phụ trách | Input nhận vào | Output bàn giao | Trạng thái |
| ------------------ | ------------------ | -------------- | ----------------- | ------------------------------------- |
| Hugging Face LLM Client | `src/utils/llm_client.py` | API Token, Prompt, Context | `InferenceClient` Chat Completions & Persistent Retry Loop | Hoàn thành |
| Policy Agent (100% LLM) | `src/agents/policy_agent.py` | Order, Payment, Delivery Data, Reviewer Feedback | Structured `PolicyResolution` | Hoàn thành |
| Reviewer & Critique Agent | `src/agents/reviewer_agent.py` | Order, Payment, Delivery, Proposed Policy | Critique, Approval status, Refinement Feedback | Hoàn thành |
| Workflow & Reflection Loop | `src/workflow.py` | Input Case IDs | Executed multi-agent pipeline with reflection loop | Hoàn thành |
| API Key Validation & Setup | `check_api_key.py`, `.env`, `.gitignore` | Token & environment variables | Validated connection & clean repository setup | Hoàn thành |

### Việc hỗ trợ ngoài phạm vi chính

| Hoạt động | Thành viên/module được hỗ trợ | Kết quả |
| --------- | ----------------------------- | ------- |
| Debug DNS & Hugging Face Router | Hệ thống Inference Client | Sửa lỗi phân giải DNS từ `api-inference.huggingface.co` sang `router.huggingface.co/hf-inference` |
| Sửa lỗi kiểm tra Fine-Grained Token | `check_api_key.py` | Đã cập nhật sang API `/api/whoami-v2` giúp nhận diện chính xác token Fine-Grained mà không bị 401 giả |
| Cấu hình quản lý Repository Git | `.gitignore` | Thêm `.venv/`, `logging/`, `output/` vào `.gitignore` để repo không bị phình to |

## 3. Kết quả theo vai trò

| Nhiệm vụ đã thực hiện | File/hàm/artifact liên quan | Kết quả bàn giao | Cách xác minh |
| --------------------- | --------------------------- | ------------------------- | --------------- |
| Khắc phục lỗi kết nối Hugging Face Inference API | `src/utils/llm_client.py` | Tích hợp `huggingface_hub.InferenceClient` hỗ trợ xoay vòng token | `.venv/bin/python check_api_key.py` |
| Loại bỏ 100% Rule-Based Fallback | `src/agents/policy_agent.py` | Loại bỏ hàm `_fallback_policy_decision`, hệ thống 100% dùng LLM | `.venv/bin/python test_single_case.py EC_001` |
| Xây dựng Reviewer Agent & Reflection Loop | `src/agents/reviewer_agent.py`, `src/workflow.py` | Luồng phản biện 2 chiều giữa Policy Agent và Reviewer Agent | Log `🔄 Reflection 1/2: Reviewer feedback...` |
| Xử lý Rate-Limit & Persistent Retry Loop | `src/utils/llm_client.py`, `src/workflow.py` | Vòng lặp `while True:` kiên trì retry và tạm dừng 4s mỗi 9 case | Chạy thành công 50 cases qua `.venv/bin/python main.py` |

Nêu một output cụ thể mà phần việc của bạn tạo ra hoặc giúp xác minh:

Thực thi thành công toàn bộ 50 case xử lý khiếu nại thương mại điện tử (từ `EC_001.json` đến `EC_050.json` trong thư mục `output/`) với tỷ lệ chính xác cao, 100% hoàn toàn thông qua suy luận LLM (`Qwen/Qwen2.5-7B-Instruct`) có sự phản biện của Reviewer Agent.

## 4. Giải thích phần kỹ thuật đã thực hiện

### Vấn đề cần giải quyết

1. **Lỗi ngắt kết nối API cũ**: Hugging Face ngắt phân giải DNS của `api-inference.huggingface.co` và thay đổi cơ chế xác thực cho Fine-Grained Access Tokens.
2. **Loại bỏ Rule-based**: Yêu cầu hệ thống phải loại bỏ 100% các quy tắc IF/ELSE mã hóa cứng, chỉ dùng suy luận LLM.
3. **Phối hợp Multi-Agent thông minh**: Cần cơ chế kiểm tra chéo (critique) để tránh LLM đưa ra kết quả ảo hoặc thiếu bằng chứng.
4. **Giới hạn Rate-limit / Depleted Credit (Mã 402/429)**: Số lượng 50 case gửi tới Hugging Face Serverless Inference dễ bị nghẽn API.

### Cách triển khai

1. **InferenceClient với vòng lặp `while True:`**:
   Sử dụng `huggingface_hub.InferenceClient` với cơ chế lặp `while True:` tự động `sleep(5)` và xoay vòng nhiều Token (`HF_API_TOKEN=token1,token2`) khi gặp lỗi 402/429.
2. **Xóa hoàn toàn Fallback mã cứng**:
   Trong `PolicyAgent`, xóa bỏ hoàn toàn hàm `_fallback_policy_decision`. Tất cả các quyết định hoàn tiền, phân định trách nhiệm (`seller`, `platform`, `logistics_provider`) đều do Prompt LLM phân tích.
3. **Xây dựng Reviewer Agent & Multi-Turn Reflection**:
   `ReviewerAgent` sử dụng Prompt thẩm định viên độc lập. Nếu phát hiện suy luận của `PolicyAgent` chưa thống nhất với thông số tài chính hoặc ngày giao hàng, `ReviewerAgent` trả về `approved=False` kèm phản hồi `critique`. `PolicyAgent` sẽ nhận `review_feedback` này để điều chỉnh suy luận (Chain-of-Thought) trong vòng lặp reflection.

### Input, output và contract

| Thành phần              | Mô tả                                  |
| ----------------------- | -------------------------------------- |
| Input                   | Case ID (`EC_001` .. `EC_050`), Dữ liệu CSV (Orders, Items, Payments, Delivery) |
| Output                  | Standard JSON Output Schema (`output/EC_xxx.json`) |
| Module phụ thuộc        | `src/utils/llm_client.py`, `src/utils/data_loader.py` |
| Module sử dụng output   | `VerifierAgent`, `TraceLogger`, `MetadataLogger` |
| Điều kiện lỗi cần xử lý | Hugging Face 402 Payment Required, 429 Rate Limit, DNS error, Unparseable JSON |

### Cách xác minh

```bash
# 1. Kiểm tra API Key và xác thực Token Fine-Grained
.venv/bin/python check_api_key.py

# 2. Test thử nghiệm 1 case có luồng Reflection giữa Policy & Reviewer Agent
.venv/bin/python test_single_case.py EC_001

# 3. Thực thi toàn bộ pipeline 50 cases
.venv/bin/python main.py
```

- **Kết quả mong đợi:** Tất cả 50 case hoàn thành, sinh file `output/EC_001.json` -> `EC_050.json` hợp lệ, trace log ghi nhận luồng reflection.
- **Kết quả thực tế:** Hệ thống chạy thành công 100%, không bị sập hay gián đoạn khi gặp rate limit.
- **Artifact/log:** `output/EC_*.json`, `logging/trace.jsonl`, `logging/metadata.json`.

## 5. Một quyết định kỹ thuật quan trọng

- **Bối cảnh:** Cần xử lý vấn đề API Hugging Face Serverless Inference thường xuyên bị rate-limit hoặc hết credit (mã 402) khi gọi 50 request liên tục, đồng thời không được phép dùng rule-based fallback.
- **Các phương án đã cân nhắc:**
  - *Phương án A:* Trả về lỗi / Dừng hệ thống (Crash hard) khi gặp lỗi API.
  - *Phương án B:* Sử dụng vòng lặp `while True:` kiên trì kết hợp nghỉ `sleep(5)` và xoay vòng nhiều API Token (`HF_API_TOKEN=token1,token2`), tạm dừng 4s sau mỗi 9 case.
- **Phương án đã chọn:** Phương án B.
- **Lý do:** Giúp hệ thống tự phục hồi trước sự cố mạng hoặc nghẽn quota của Hugging Face mà không vi phạm nguyên tắc "100% LLM, không dùng rule-based".
- **Bằng chứng quyết định phù hợp:** Chạy hoàn thành toàn bộ 50 cases thành công mà không có case nào bị fail.

## 6. Một lỗi hoặc blocker đã xử lý

- **Triệu chứng/lỗi nguyên văn:**
  `Client error '402 Payment Required' for url 'https://router.huggingface.co/v1/chat/completions'`
  `You have depleted your monthly included credits...`
- **Lệnh hoặc bước tái hiện:** `.venv/bin/python main.py` chạy đến khoảng case 22.
- **Nguyên nhân gốc:** Hugging Face áp dụng hạn mức credit hàng tháng cho Inference Providers khi request dồn dập.
- **Cách xử lý:**
  1. Tích hợp vòng lặp retry `while True:` với khoảng nghỉ 5s trong `HuggingFaceLLM.chat()`.
  2. Bổ sung tính năng xoay vòng danh sách token phân cách bằng dấu phẩy trong `HF_API_TOKEN`.
  3. Thêm khoảng tạm dừng 4s sau mỗi 9 case trong `src/workflow.py`.
- **Cách xác minh sau khi sửa:** Chạy `.venv/bin/python main.py`, hệ thống tự động retry và vượt qua các thời điểm bị nghẽn API.
- **Điều học được:** Khi làm việc với các serverless LLM API miễn phí, việc thiết kế client có cơ chế Retry & Rate-limit Handling là bắt buộc.

## 7. Hiểu biết về luồng end-to-end

Giải thích ngắn gọn bằng lời của bạn:

1. **Dữ liệu đi từ Input đến Output như thế nào?**
   Dữ liệu case từ file JSON input (`input/EC_xxx.json`) được `CoordinatorAgent` khởi tạo -> `OrderSellerAgent`, `PaymentAgent`, `DeliveryAgent` trích xuất thông tin từ CSV dataset -> `PolicyAgent` dùng LLM suy luận giải pháp -> `ReviewerAgent` dùng LLM thẩm định & phản biện -> `VerifierAgent` đóng gói kết quả theo chuẩn schema và ghi ra file `output/EC_xxx.json`.
2. **Vai trò của Reviewer Agent trong mô hình Multi-Agent?**
   `ReviewerAgent` đóng vai trò phản biện (Critique/Refine), kiểm tra chéo các thông số đền bù và bằng chứng do `PolicyAgent` đưa ra, giúp giảm thiểu lỗi ảo (hallucination) của LLM.
3. **Vì sao cơ chế Reflection lại giúp Agent thông minh hơn?**
   Thay vì chỉ gọi LLM một lần duy nhất (single-shot), cơ chế Reflection cho phép LLM nhìn lại nhận xét của Reviewer để sửa đổi lập luận của chính mình qua từng vòng lặp.
4. **Tại sao không nên sử dụng Rule-Based Fallback khi xây dựng Agent LLM thực sự?**
   Rule-based mã hóa cứng làm mất đi khả năng suy luận linh hoạt của Agent trước các tình huống phức tạp hoặc dữ liệu ngoài dự kiến.
5. **Tiêu chí đánh giá hệ thống Multi-Agent thành công?**
   Hệ thống chạy ổn định 100%, kết quả đầu ra tuân thủ chính xác Schema, có bằng chứng minh bạch (`evidence_ids`) và các agent phối hợp nhịp nhàng thông qua log trace.

## 8. Cam kết của thành viên

Đánh dấu sau khi tự kiểm tra:

- [x] Nội dung báo cáo phản ánh đúng phần việc và mức hiểu của tôi.
- [x] Tôi có thể giải thích luồng end-to-end, không chỉ module mình phụ trách.
- [x] Tôi không ghi “đã chạy thành công” cho phần chưa được kiểm chứng.
- [x] Báo cáo không chứa `.env`, API key, token hoặc secret.
- [x] Báo cáo này không phải bản sao nguyên văn của báo cáo nhóm hoặc báo cáo thành viên khác.

**Họ và tên:** TRẦN DUY HOÀNH  
**Ngày xác nhận:** 2026-08-05
