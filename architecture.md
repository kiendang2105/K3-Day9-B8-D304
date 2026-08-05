# Kiến Trúc Đa Tác Tử - Xử Lý Khiếu Nại Thương Mại Điện Tử

## 1. Mô hình và tuân thủ yêu cầu

- Mô hình khai báo: `Qwen/Qwen3-8B`
- Số lượng tham số: 8,2 tỷ, thấp hơn giới hạn 10 tỷ tham số của bài lab
- Mô hình chạy cục bộ: `qwen3:8b` thông qua Ollama
- Vai trò của mô hình: rà soát độc lập quyết định do `PolicyAgent` đề xuất
- Các trường JSON được chấm điểm vẫn được sinh theo hướng tất định và bám sát dữ liệu. Mô hình không được tự thêm mã định danh, sửa số tiền hoặc vượt qua bước kiểm tra của `VerifierAgent`.

Lần chạy mới nhất sẽ ghi lại việc mô hình có thật sự được gọi hay không trong
`logging/metadata.json`. Khi cần chạy bản tuân thủ cuối cùng, dùng
`--llm-review required`; nếu Ollama hoặc mô hình chưa sẵn sàng, chương trình sẽ
dừng lỗi thay vì âm thầm chạy tiếp.

## 2. Các mô-đun tác tử

| Tác tử | Tệp nguồn | Dữ liệu truy cập | Kết quả bàn giao |
| --- | --- | --- | --- |
| `CoordinatorAgent` | `src/dispute_agents/coordinator_agent.py` | JSON đầu vào | `CaseContext` đã kiểm tra |
| `OrderSellerAgent` | `src/dispute_agents/order_seller_agent.py` | Đơn hàng, sản phẩm trong đơn, người bán | `OrderFacts` |
| `PaymentAgent` | `src/dispute_agents/payment_agent.py` | Thanh toán và `OrderFacts` | `PaymentFacts` |
| `DeliveryAgent` | `src/dispute_agents/delivery_agent.py` | Các mốc thời gian giao hàng trong `OrderFacts` | `DeliveryFacts` |
| `PolicyAgent` | `src/dispute_agents/policy_agent.py` | Toàn bộ sự kiện đã xác minh | `PolicyDecision` |
| `LLMReviewAgent` | `src/dispute_agents/llm_review_agent.py` | Sự kiện rút gọn và quyết định ứng viên | `LLMReview` |
| `VerifierAgent` | `src/dispute_agents/verifier_agent.py` | Chỉ mục CSV và toàn bộ bàn giao | JSON cuối cùng hoặc lỗi dừng cứng |

Các hợp đồng bàn giao có kiểu rõ ràng được đặt trong
`src/dispute_agents/models.py`. Chỉ mục CSV chỉ đọc được đặt trong
`src/dispute_agents/data_hub.py`.

## 3. Luồng bàn giao

```text
input/EC_*.json
        |
        v
CoordinatorAgent
        |
        +--------------------+
        v                    v
OrderSellerAgent       PaymentAgent
        |
        v
DeliveryAgent
        |
        v
PolicyAgent -- quyết định ứng viên --> LLMReviewAgent (Qwen3-8B)
        |                                      |
        +--------------------------------------+
                           |
                           v
                    VerifierAgent
                           |
                           v
                   output/EC_*.json
```

Mỗi lần bàn giao đều được ghi vào `logging/trace.jsonl` với tên tác tử, thứ tự,
hành động, tác tử nguồn và phần sự kiện rút gọn.

## 4. Chính sách và cơ chế bảo vệ điểm số

`PolicyAgent` áp dụng `EC_POLICY_V1` đúng theo thứ tự ưu tiên bắt buộc:

1. `canceled_order_paid`
2. `unavailable_order_paid`
3. `late_delivery_seller`
4. `late_delivery_logistics`
5. `valid_split_payment`
6. `unsupported_late_claim`

Các cơ chế bảo vệ quan trọng:

- Thiếu mốc thời gian giao hàng không được tính là giao đúng hoặc trước hạn.
- Số tiền được xử lý bằng `Decimal`, làm tròn `ROUND_HALF_UP` và giữ hai chữ số thập phân.
- Đối soát thanh toán dùng ngưỡng dung sai bao gồm cả biên là 0,10 BRL.
- Bằng chứng về chính sách luôn được giữ một vị trí riêng trước giới hạn 10 mã bằng chứng.
- Tệp đầu ra chỉ được ghi sau khi toàn bộ 50 trường hợp vượt qua bước xác minh.
- `VerifierAgent` tự tính lại loại vấn đề, bên chịu trách nhiệm, nguyên nhân gốc, khoản hoàn tiền, hành động, tổng tài chính, mã thực thể và tính hợp lệ của bằng chứng.
- `src/validate_outputs.py` đọc độc lập đầu vào và các tệp CSV, đóng vai trò như một bộ kiểm tra leaderboard cục bộ cho toàn bộ các nhóm tiêu chí có trọng số.

## 5. Cách tái lập kết quả

Chạy tất định, tự dùng Ollama khi có sẵn:

```powershell
python src\multi_agent_dispute.py --llm-review auto
python src\validate_outputs.py
python -m unittest discover -s tests -v
powershell -ExecutionPolicy Bypass -File scripts\build_submission.ps1
```

Chạy bản tuân thủ cuối cùng có mô hình tham gia bắt buộc:

```powershell
ollama pull qwen3:8b
python src\multi_agent_dispute.py --llm-review required
python src\validate_outputs.py
```

Trước khi nộp, kiểm tra `logging/metadata.json` có các giá trị:

```json
"reviews_completed": 50,
"invoked_in_latest_run": true
```

Tệp ZIP nộp leaderboard chỉ nên chứa 50 tệp `output/EC_*.json`. Không đưa mã
nguồn, nhật ký, metadata, báo cáo, khóa bí mật hoặc tệp bộ nhớ đệm vào gói nộp.
