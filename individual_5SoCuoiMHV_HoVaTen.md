# Member Role Report — Day 9: Multi Agent A2A

## 1. Thông tin cá nhân

| Thông tin       | Nội dung                          |
| --------------- | --------------------------------- |
| Họ và tên       | Lê Quang Đức                      |
| MSSV            | 2A202601767                       |
| Khóa/Lớp        | K3                                |
| Vai trò chính   | Thiết kế luồng hoạt động và code  |
| Ngày hoàn thành | 2026-08-05                        |

## 2. Vai trò và phạm vi công việc

### Phần việc sở hữu

| Module/deliverable | File/hàm phụ trách | Input nhận vào | Output bàn giao | Trạng thái |
| --- | --- | --- | --- | --- |
| Tầng dữ liệu | `src/indexer.py` (`OlistIndex`), `src/facts.py` (`build_facts`) | 9 file CSV Olist, `claimed_order_id` | `CaseFacts`: trạng thái đơn, mốc thời gian, tiền, entity thô | Hoàn thành |
| Máy quy tắc | `src/policy_engine.py` (`evaluate`, `_load_bearing_complete`) | `CaseFacts` | `Verdict`: issue, cause, party, refund, case_status, confidence | Hoàn thành |
| Sinh output | `src/compiler.py` (`build_entities`, `build_evidence`, `compile_output`) | `CaseFacts` + `Verdict` | JSON hợp schema đầy đủ cho 1 case | Hoàn thành |
| Tầng agent | `src/agents.py` (`AgentLayer.ask`, `run_case`) | View đã cắt theo ACL | 342 phiếu + agreement bits ghi vào trace | Hoàn thành |
| Trace + metadata | `src/trace.py` (`TraceWriter`) | Mọi event trong pipeline | `logging/trace.jsonl`, `logging/metadata.json` | Hoàn thành |
| Kiểm chứng | `src/gate.py`, `audit.py`, `tests/test_golden.py` | 50 output + trace | Báo cáo audit, 16 golden test | Hoàn thành |
| Đóng gói | `make_submission.py` | `output/` | `output.zip` + checklist repo | Hoàn thành |

### Việc hỗ trợ ngoài phạm vi chính

| Hoạt động | Thành viên/module được hỗ trợ | Kết quả |
| --- | --- | --- |
| Khảo sát model ≤10B khả dụng trên NVIDIA NIM | Cả nhóm (chọn provider) | Xác định 2 model dùng được: `meta/llama-3.1-8b-instruct` và `nvidia/nvidia-nemotron-nano-9b-v2`; các model khác trả `NotFoundError` hoặc timeout |
| Viết `architecture.md` | Deliverable nhóm | Sơ đồ, bảng quyền truy cập, luồng handoff, schema trace |

## 3. Kết quả theo vai trò

| Nhiệm vụ đã thực hiện | File/artifact liên quan | Kết quả bàn giao | Cách xác minh |
| --- | --- | --- | --- |
| Phân loại 50 case theo 6 rule ưu tiên | `src/policy_engine.py` | Phân bố 8/8/8/8/9/9, không case nào rơi vào fallthrough | `python audit.py` |
| Sinh 50 file output hợp schema | `output/EC_001..050.json` | 50/50 pass toàn bộ 5 lớp kiểm tra của `SubmissionGate` | `python run.py` |
| Chạy thật 4 agent trên 50 case | `logging/trace.jsonl` (411 KB) | 342 phiếu, 342 `agent_span`, 50 `handoff`, 0 abstain | `python audit.py` in ra thống kê trace |
| Bộ golden test | `tests/test_golden.py` | 16 test: biên từng rule, ưu tiên chéo rule, worked example | `python -m pytest tests/ -q` |
| Đóng gói nộp bài | `make_submission.py`, `output.zip` | Zip đúng 50 file, arcname trần, không file lạ | `python make_submission.py` |

Một output cụ thể mà phần việc của tôi tạo ra và giúp xác minh:

`audit.py` phát hiện được 34 case có `evidence_ids` không tái tạo được từ code. Đây không phải lỗi giả định — nó xảy ra thật khi tôi đổi cách sinh evidence rồi quay lại quy tắc cũ nhưng chưa chạy lại `run.py`. Script replay lại đường code từ CSV cho từng case và so từng field với file trong `output/`, nên bắt được ngay:

```
X EC_039: output KHÁC bản replay ở field ['evidence_ids']
...
AUDIT FAILED: 34 lỗi
```

Sau khi chạy lại `run.py` thì `AUDIT PASSED — 50/50 case replay khớp, gate sạch, trace nhất quán`. Nếu không có bước này, nhóm sẽ nộp một bộ output không tái tạo được từ source đã commit.

## 4. Giải thích phần kỹ thuật đã thực hiện

### Vấn đề cần giải quyết

Đề bắt buộc mọi agent ≤ 10B tham số. Trong khi đó 60% điểm (`affected_entities` 20%, root cause 15%, evidence 15%, actions 10%) phụ thuộc vào những việc mà model nhỏ làm rất tệ: so sánh timestamp, cộng tiền thập phân, và sao chép chính xác chuỗi ID hex 32 ký tự. Nếu để agent tự viết JSON output thì mỗi lỗi vặt của model đều thành mất điểm.

### Cách triển khai

Tôi đảo ngược thứ tự thông thường. Thay vì agent phân tích rồi mới sinh kết quả, pipeline chia làm hai giai đoạn:

**Giai đoạn 0 — code thuần, chạy trước mọi lời gọi LLM.** Đọc CSV, dựng `CaseFacts`, áp bảng 6 rule theo thứ tự ưu tiên, sinh ra file output hoàn chỉnh và hợp schema. Ba quyết định kỹ thuật ở giai đoạn này:

- **So sánh timestamp bằng chuỗi CSV**, đúng như README cho phép (không đổi timezone), kèm một guard đối chiếu lại với kết quả so `datetime` đã parse. Lệch thì hạ confidence và ghi cờ. Cần thiết vì có 5 case mà `carrier` và `shipping_limit` rơi vào cùng một ngày nhưng khác giờ — nếu so theo ngày thì 4 case sẽ nhảy sai từ `late_delivery_seller` sang `late_delivery_logistics`.
- **Tiền dùng `Decimal` từ đầu tới cuối**, chỉ làm tròn duy nhất lúc serialize. Nếu dùng float, residue kiểu `115.34999999999999` có thể lật ranh giới sai số `0.10` của rule `valid_split_payment`.
- **`PolicyEngine` là hàm toàn phần** — có một hàng fallthrough tường minh cho trường hợp không rule nào khớp, nên không bao giờ ném exception giữa run làm thiếu file.

**Giai đoạn 1 — 4 agent bỏ phiếu.** Mỗi agent chỉ được `DataGateway` cấp một view khác nhau: Delivery Agent chỉ thấy hai cặp chuỗi timestamp và không hề thấy tiền; Payment Agent thấy payment rows nhưng không thấy timestamp nào; Policy Agent chỉ nhận 6 boolean đã chốt qua handoff, không đọc lại CSV. Agent không sinh JSON — mọi câu hỏi là trắc nghiệm đóng, model chỉ trả về một chữ số. Nhờ vậy agent không có đường nào để bịa ID hoặc phá schema.

Bất đồng giữa agent và code được ghi `code_override: true` vào trace rồi đi tiếp, code vẫn thắng, không hỏi lại.

### Input, output và contract

| Thành phần | Mô tả |
| --- | --- |
| Input | `input/EC_0NN.json` (`case_id`, `claimed_order_id`, `policy_version`) + 9 CSV Olist |
| Output | `output/EC_0NN.json` đúng schema README mục 6; `logging/trace.jsonl`; `logging/metadata.json` |
| Module phụ thuộc | `src/indexer.py` → `src/facts.py` → `src/policy_engine.py` → `src/compiler.py` |
| Module sử dụng output | `src/gate.py` (kiểm tra trước khi ghi), `audit.py` (replay đối chiếu), `make_submission.py` (đóng zip) |
| Điều kiện lỗi cần xử lý | Order không có trong `orders.csv`; đơn không có item row (8 case `unavailable`); mốc `delivered`/`carrier` rỗng; provider rate-limit giữa chừng; không rule nào khớp |

### Cách xác minh

```bash
python -m pytest tests/ -q
python run.py
python audit.py
python make_submission.py
```

- **Kết quả mong đợi:** golden test pass hết; 50 file output; audit xác nhận replay khớp; zip đúng 50 file.
- **Kết quả thực tế:** `16 passed`; `[GATE] 50/50 case pass toàn bộ 5 lớp kiểm tra`; `AUDIT PASSED — 50/50 case replay khớp, gate sạch, trace nhất quán`; `SẴN SÀNG NỘP: output.zip`.
- **Artifact/log:** `output/` (50 JSON), `logging/trace.jsonl` (411 KB), `logging/metadata.json`, `output.zip`. Không chứa secret; API key nằm trong `.env` và đã kiểm tra không bị git track.

## 5. Một quyết định kỹ thuật quan trọng

- **Bối cảnh:** Với ràng buộc model ≤10B, ai là người viết ra các field được chấm điểm?
- **Các phương án đã cân nhắc:**
  1. Agent phân tích rồi tự sinh JSON output, code chỉ kiểm tra schema ở cuối.
  2. Code sinh toàn bộ output trước, agent chạy sau và chỉ bỏ phiếu xác nhận.
- **Phương án đã chọn:** Phương án 2.
- **Lý do:** Bảng quy tắc `EC_POLICY_V1` là bảng quyết định cơ học, cùng dữ liệu luôn cho cùng kết luận — không có chỗ nào cần đến khả năng suy luận mở của LLM. Trong khi đó, mọi lỗi của model đều rơi trúng vào phần chiếm 60% điểm. Đặt code làm tác giả thì đánh đổi duy nhất là agent bớt "quyền lực", còn lại được: agent sập hay hết quota vẫn có đủ 50 file hợp lệ, và evidence sai là bất khả thi về cấu trúc vì model không bao giờ nhìn thấy ID.
- **Bằng chứng quyết định phù hợp:** Trong `logging/trace.jsonl`, Delivery Agent so mốc `2017-12-13 13:45:24` với `2017-12-04 11:50:50` ở EC_001 và kết luận seller bàn giao **đúng hạn**, trong khi thực tế muộn 9 ngày. Tổng cộng 21/342 phiếu bất đồng với code, toàn bộ nằm ở hai loại phiếu so sánh ngày tháng (`delivered_after_estimate` 11/50, `carrier_after_limit` 10/50). Nếu agent có quyền ghi output, riêng EC_001 đã mất điểm ở 4 trong 6 thành phần rubric.

## 6. Một lỗi hoặc blocker đã xử lý

- **Triệu chứng/lỗi nguyên văn:** Sau lượt chạy đầy đủ đầu tiên, thống kê in ra `[agents] 168 lượt gọi, 174 cache hit, 48 abstain, 33 bất đồng với code`. 48 phiếu bị bỏ trống trên tổng 342.
- **Lệnh hoặc bước tái hiện:**
  ```bash
  python run.py
  python -c "import json; c=json.load(open('logging/llm_cache.json',encoding='utf-8')); print([v for v in c.values() if str(v).startswith('__error__')][:3])"
  ```
  In ra: `['__error__:RateLimitError', '__error__:RateLimitError', '__error__:RateLimitError']`
- **Nguyên nhân gốc:** Hai lỗi chồng lên nhau. Thứ nhất, `AgentLayer._raw()` gọi provider đúng một lần, không retry, nên rate limit của NVIDIA NIM làm rơi phiếu ngay. Thứ hai — và nặng hơn — hàm này ghi **mọi** kết quả vào cache, kể cả chuỗi lỗi. Nghĩa là một sự cố mạng nhất thời bị đóng băng vĩnh viễn: mọi lần chạy sau đều đọc lại `__error__:RateLimitError` từ cache và tiếp tục abstain, không bao giờ thử lại.
- **Cách xử lý:** Thêm vòng retry với backoff luỹ thừa (4 lần, 2s → 4s → 8s), và quan trọng hơn là chỉ ghi vào cache khi kết quả **không** phải lỗi. Xoá 48 entry lỗi đã nhiễm trong cache rồi chạy lại — nhờ cache còn giữ 149 câu trả lời thật nên chỉ phải gọi lại đúng những phiếu đã hỏng.
- **Cách xác minh sau khi sửa:** `python run.py` cho ra `0 abstain`; bảng thống kê phiếu theo từng loại xác nhận cả 7 loại đều đủ 50 (riêng `payment_reconciled` là 42 vì 8 case `unavailable` không có item nên ballot này bị bỏ có chủ đích).
- **Điều học được:** Cache phải phân biệt "kết quả" với "sự cố". Cache một lỗi tạm thời thì biến nó thành lỗi vĩnh viễn, và vì cache làm mọi lần chạy sau đều nhanh và im lặng nên lỗi đó rất khó bị phát hiện.

## 7. Hiểu biết về luồng end-to-end

> Ghi chú: 5 câu hỏi trong mẫu (Crossref, vector index, freshness monitoring, baseline/corrupted/repaired) thuộc về một bài lab khác, không có thành phần nào tương ứng trong bài Day 9 này. Tôi trả lời theo các câu hỏi tương đương của chính bài này và đã hỏi lại giảng viên về phần chênh lệch.

**1. Dữ liệu đi từ input đến output như thế nào?**

`input/EC_0NN.json` cho `claimed_order_id`. `OlistIndex` nạp 9 CSV một lần vào dict theo `order_id`. `build_facts()` join order, item, payment rồi tính sẵn các boolean quyết định và các khoản tiền. `PolicyEngine` áp bảng 6 rule theo thứ tự ưu tiên, dừng ở rule đầu tiên khớp. `AnswerCompiler` biến verdict thành JSON đầy đủ. `SubmissionGate` kiểm tra rồi mới cho ghi file bằng `os.replace` atomic.

**2. Các agent trao đổi với nhau ra sao?**

`DataGateway` cắt cho mỗi agent một view riêng. Ba agent domain (Order & Seller, Delivery, Payment) chạy độc lập, mỗi agent trả phiếu về blackboard. Blackboard gom 6 fact đã chốt rồi handoff sang Policy Agent — đây là handoff thật, Policy Agent chỉ nhận kết quả đã xử lý của các agent khác chứ không đọc lại CSV. Mỗi bước để lại một event trong `trace.jsonl` với đủ `from`, `to`, `field_names`.

**3. Vì sao code quyết định thay vì agent?**

Vì bảng quy tắc là cơ học và model ≤10B sai ở đúng chỗ đắt tiền nhất. Agent vẫn có giá trị: 342 phiếu là 342 lần đối chứng độc lập, và Policy Agent xác nhận đúng cả 50/50 verdict của `PolicyEngine`.

**4. Vì sao trace phải khớp với output?**

Trace là bằng chứng duy nhất chứng minh 50 file output sinh ra từ một lượt chạy thật, có nhiều agent, chứ không phải một prompt duy nhất hay sửa tay. Nên `case_end` ghi `output_sha256`, và `audit.py` băm lại từng file để đối chiếu. Nếu ai đó sửa file output sau khi chạy, sha sẽ lệch và audit chặn không cho đóng zip.

**5. Dựa vào artifact và metric nào để coi là chạy thành công?**

Bốn điều kiện phải đúng đồng thời: `pytest` 16/16 pass; `run.py` báo gate 50/50 với phân bố 8/8/8/8/9/9; `audit.py` báo `AUDIT PASSED` (replay khớp từng field, trace không thủng seq, sha khớp); `make_submission.py` báo zip đúng 50 file và checklist repo đủ. Thiếu bất kỳ điều nào thì `make_submission.py` từ chối đóng zip.

## 8. Cam kết của thành viên

Đánh dấu sau khi tự kiểm tra:

- [ ] Nội dung báo cáo phản ánh đúng phần việc và mức hiểu của tôi.
- [ ] Tôi có thể giải thích luồng end-to-end, không chỉ module mình phụ trách.
- [ ] Tôi không ghi "đã chạy thành công" cho phần chưa được kiểm chứng.
- [ ] Báo cáo không chứa `.env`, API key, token hoặc secret.
- [ ] Báo cáo này không phải bản sao nguyên văn của báo cáo nhóm hoặc báo cáo thành viên khác.

**Họ và tên:** Lê Quang Đức
**Ngày xác nhận:** 2026-08-05
