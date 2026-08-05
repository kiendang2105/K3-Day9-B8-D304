# Báo Cáo Vai Trò Cá Nhân - Ngày 9: Xử Lý Khiếu Nại Thương Mại Điện Tử Bằng Đa Tác Tử

## 1. Thông tin cá nhân

| Thông tin | Nội dung |
| --- | --- |
| Họ và tên | Hán Vũ Long |
| MSSV | 2A202601905 |
| Khóa/Lớp | K3 |
| Vai trò chính | Xây dựng pipeline đa tác tử, logic chính sách và kiểm tra đầu ra |
| Ngày hoàn thành | 2026-08-05 |

## 2. Vai trò và phạm vi công việc

| Mô-đun/sản phẩm bàn giao | Tệp/hàm phụ trách | Đầu vào nhận vào | Đầu ra bàn giao | Trạng thái |
| --- | --- | --- | --- | --- |
| Điều phối đa tác tử | `src/dispute_agents/`, `src/multi_agent_dispute.py` | `input/EC_*.json`, các tệp CSV Olist | 50 tệp JSON trong `output/` | Hoàn thành |
| Kiểm tra đầu ra | `src/validate_outputs.py` | 50 tệp JSON đầu ra, dữ liệu CSV tham chiếu | Báo cáo kiểm tra, phân bố loại vấn đề | Hoàn thành |
| Tài liệu kiến trúc | `architecture.md` | Mã nguồn và chính sách của bài lab | Mô tả tác tử, bàn giao, bằng chứng và mô hình | Hoàn thành |
| Nhật ký chạy và metadata | `logging/trace.jsonl`, `logging/metadata.json` | Kết quả chạy pipeline | Nhật ký từng tác tử và metadata của mô hình | Hoàn thành |

## 3. Kết quả theo vai trò

| Nhiệm vụ đã thực hiện | Thành phẩm liên quan | Kết quả bàn giao | Cách xác minh |
| --- | --- | --- | --- |
| Đối chiếu đơn hàng, sản phẩm và người bán | `OrderSellerAgent` | Tổng tiền sản phẩm, tổng phí vận chuyển, mã người bán | Nhật ký tác tử và JSON đầu ra |
| Đối soát thanh toán | `PaymentAgent` | Tổng tiền thanh toán, độ lệch thanh toán, trạng thái thanh toán nhiều dòng | `python src/validate_outputs.py` |
| Xác định giao hàng trễ | `DeliveryAgent` | Người bán bàn giao trễ/đúng hạn, đơn giao sau ngày dự kiến | Nhật ký tác tử |
| Áp dụng chính sách ưu tiên | `PolicyAgent` | Loại vấn đề chính, nguyên nhân gốc, khoản hoàn tiền, hành động | 50 tệp JSON đầu ra |
| Rà soát bằng mô hình dưới 10 tỷ tham số | `LLMReviewAgent` | Rà soát độc lập quyết định ứng viên dựa trên các sự kiện đã xác minh | Nhật ký và metadata |
| Kiểm tra trước khi nộp | `VerifierAgent`, `src/validate_outputs.py` | 50/50 trường hợp vượt kiểm tra ngữ nghĩa, 0 rủi ro dừng cứng | Tóm tắt từ bộ kiểm tra |

Kiểm tra đầu ra:

```bash
python src/multi_agent_dispute.py
python src/validate_outputs.py
python -m unittest discover -s tests -v
```

Kết quả:

```json
{
  "input_file_count": 50,
  "output_file_count": 50,
  "semantic_cases_passed": 50,
  "issue_counts": {
    "canceled_order_paid": 8,
    "late_delivery_logistics": 8,
    "late_delivery_seller": 8,
    "unavailable_order_paid": 8,
    "unsupported_late_claim": 9,
    "valid_split_payment": 9
  },
  "hard_gate_risk_count": 0,
  "error_count": 0
}
```

## 4. Giải thích kỹ thuật

### Vấn đề cần giải quyết

Mỗi trường hợp là một khiếu nại của khách hàng về một đơn hàng Olist. Hệ thống
phải nối nhiều bảng CSV, xác định loại vấn đề chính, bên chịu trách nhiệm, mã
bằng chứng, số tiền hoàn và hành động xử lý theo `EC_POLICY_V1`.

### Cách triển khai

Pipeline được chia thành 7 tác tử và mỗi tác tử nằm trong một tệp riêng. Mỗi tác
tử chỉ tạo sự kiện trong phạm vi của mình, sau đó bàn giao cho tác tử tiếp theo.
`PolicyAgent` áp dụng quy tắc theo đúng thứ tự ưu tiên trong `README.md`.
`LLMReviewAgent` rà soát quyết định ứng viên, sau đó `VerifierAgent` tính lại độc
lập chính sách, số tiền, thực thể và bằng chứng trước khi ghi tệp.

### Lý do chọn đa tác tử tất định

Bài lab giới hạn mô hình dưới 10 tỷ tham số. Mô hình được khai báo là
`Qwen/Qwen3-8B` với 8,2 tỷ tham số và có thể gọi thật qua Ollama bằng
`qwen3:8b`. Mô hình đóng vai trò người rà soát độc lập; các trường được chấm
điểm như khoản hoàn tiền, mã bằng chứng và bên chịu trách nhiệm được sinh và xác
minh bằng các tác tử tất định để tránh tạo sự kiện không tồn tại trong CSV.
Metadata ghi trung thực việc mô hình có được gọi trong lần chạy mới nhất hay không.

## 5. Quyết định kỹ thuật quan trọng

- Bối cảnh: leaderboard chấm theo JSON đầu ra, bằng chứng và số tiền.
- Phương án 1: gọi LLM cho từng trường hợp để tự suy luận toàn bộ.
- Phương án 2: dùng pipeline đa tác tử tất định cho các trường được chấm điểm và dùng LLM làm tác tử rà soát độc lập.
- Phương án đã chọn: phương án 2.
- Lý do: chính xác, lặp lại được, không tạo bằng chứng ảo, vẫn có mô hình dưới 10 tỷ tham số tham gia vào luồng bàn giao và phù hợp với chính sách rõ ràng.
- Bằng chứng: bộ kiểm tra độc lập trả về 50/50 trường hợp vượt kiểm tra ngữ nghĩa, 0 rủi ro dừng cứng; unit test bao phủ 6 quy tắc và thứ tự ưu tiên.

## 6. Lỗi/blocker đã xử lý

- Triệu chứng: tệp báo cáo mẫu có nội dung không khớp bài lab thương mại điện tử và còn chứa câu hỏi từ bài lab Crossref/vector index.
- Nguyên nhân gốc: mẫu chung chưa được cập nhật theo đề bài ngày 09.
- Cách xử lý: thay bằng báo cáo đúng workflow xử lý khiếu nại Olist.
- Cách xác minh: đọc `individual_5SoCuoiMHV_HoVaTen.md` và đối chiếu với `architecture.md`.

## 7. Hiểu biết về luồng đầu-cuối

1. Trường hợp đầu vào cung cấp `claimed_order_id`.
2. `CoordinatorAgent` tạo ngữ cảnh và giao cho các tác tử theo miền dữ liệu.
3. `OrderSellerAgent` đọc đơn hàng/sản phẩm/người bán; `PaymentAgent` đọc thanh toán; `DeliveryAgent` so sánh các mốc thời gian giao hàng.
4. `PolicyAgent` áp dụng `EC_POLICY_V1` theo thứ tự ưu tiên.
5. `LLMReviewAgent` dùng Qwen3-8B rà soát quyết định ứng viên trên phần sự kiện đã được xác minh và rút gọn.
6. `VerifierAgent` tính lại độc lập loại vấn đề, nguyên nhân gốc, bên chịu trách nhiệm, khoản hoàn tiền, hành động và bằng chứng.
7. Pipeline chỉ ghi JSON đầu ra sau khi cả 50 trường hợp đều vượt kiểm tra, sau đó ghi nhật ký và metadata.
8. Khi nộp leaderboard chỉ nên nén 50 tệp JSON trong `output/`.

## 8. Cam kết

- [x] Nội dung báo cáo phản ánh đúng phần việc đã làm.
- [x] Có thể giải thích luồng đầu-cuối của pipeline.
- [x] Kết quả đã được kiểm chứng bằng bộ kiểm tra.
- [x] Báo cáo không chứa `.env`, API key, token hoặc khóa bí mật.
- [x] Báo cáo không sao chép báo cáo của thành viên khác.

**Họ và tên:** Hán Vũ Long
**Ngày xác nhận:** 2026-08-05
