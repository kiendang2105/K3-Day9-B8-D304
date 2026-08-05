# Multi-Agent Architecture for E-commerce Dispute Resolution

## 1. Tổng quan hệ thống

Hệ thống multi-agent được thiết kế để điều tra và giải quyết 50 khiếu nại thương mại điện tử từ dữ liệu Olist. Mỗi agent có vai trò chuyên biệt, truy cập dữ liệu riêng biệt và handoff kết quả cho agent khác.

### Model sử dụng
- **Model**: Qwen/Qwen3.5-9B (9B parameters)
- **Provider**: Hugging Face / Local inference
- **Framework**: LangGraph + LangChain
- **Orchestration**: Graph-based agent workflow

## 2. Kiến trúc agent

```
┌─────────────────────────────────────────────────────────────┐
│                    COORDINATOR AGENT                        │
│  - Nhận case từ input/                                      │
│  - Điều phối workflow                                       │
│  - Tổng hợp kết quả cuối cùng                              │
└────────┬────────────────────────────────────────────────────┘
         │
         ├──────────────────┬──────────────────┬──────────────┐
         ▼                  ▼                  ▼              ▼
┌─────────────────┐ ┌─────────────────┐ ┌─────────────┐ ┌──────────────┐
│  ORDER & SELLER │ │  PAYMENT        │ │  DELIVERY   │ │  POLICY      │
│     AGENT       │ │    AGENT        │ │    AGENT    │ │   AGENT      │
│                 │ │                 │ │             │ │              │
│ - Truy xuất     │ │ - Đối soát      │ │ - So sánh   │ │ - Áp dụng    │
│   orders        │ │   payments      │ │   timeline  │ │   rules      │
│ - Kiểm tra     │ │ - Tính tổng     │ │ - Xác định  │ │ - Tính       │
│   items         │ │   item+freight  │ │   late      │ │   refund     │
│ - Xác định     │ │ - Phát hiện     │ │   delivery  │ │ - Đề xuất    │
│   sellers       │ │   split payment │ │             │ │   action     │
│ - Deadline     │ │                 │ │             │ │              │
└─────────────────┘ └─────────────────┘ └─────────────┘ └──────────────┘
         │                  │                  │              │
         └──────────────────┴──────────────────┴──────────────┘
                            ▼
                   ┌─────────────────┐
                   │  VERIFIER       │
                   │    AGENT        │
                   │                 │
                   │ - Validate IDs  │
                   │ - Check schema  │
                   │ - Verify math   │
                   │ - Write output  │
                   └─────────────────┘
```

## 3. Chi tiết từng agent

### 3.1 Coordinator Agent
**Vai trò**: Điều phối toàn bộ workflow, không truy cập trực tiếp dữ liệu CSV

**Input**:
- Case JSON từ folder `input/`

**Nhiệm vụ**:
1. Parse case JSON
2. Extract `claimed_order_id`
3. Giao việc cho các agent chuyên môn
4. Nhận kết quả từ các agent
5. Tổng hợp thành output JSON cuối cùng

**Output**:
- Aggregated investigation result
- Handoff tới Verifier Agent

**Quyền truy cập**:
- Không đọc CSV trực tiếp
- Chỉ điều phối và tổng hợp

---

### 3.2 Order & Seller Agent
**Vai trô**: Chuyên gia về đơn hàng, items và sellers

**Input**:
- `order_id` từ Coordinator

**Quyền truy cập**:
- `olist_orders_dataset.csv`
- `olist_order_items_dataset.csv`
- `olist_sellers_dataset.csv`
- `olist_customers_dataset.csv`

**Nhiệm vụ**:
1. Truy xuất order từ `order_id`
2. Kiểm tra `order_status` (delivered, canceled, unavailable)
3. Lấy danh sách items trong order
4. Xác định sellers liên quan
5. Kiểm tra `shipping_limit_date` cho mỗi item
6. Tính `item_total` và `freight_total`

**Output handoff**:
```python
{
  "order_id": "abc123",
  "order_status": "delivered",
  "items": [
    {
      "order_item_id": 1,
      "seller_id": "seller_xyz",
      "price": 100.0,
      "freight_value": 15.0,
      "shipping_limit_date": "2018-01-15 12:00:00"
    }
  ],
  "customer_id": "customer_123",
  "order_purchase_timestamp": "2018-01-10 10:00:00",
  "order_delivered_carrier_date": "2018-01-16 08:00:00",
  "order_delivered_customer_date": "2018-01-20 14:00:00",
  "order_estimated_delivery_date": "2018-01-25 00:00:00"
}
```

---

### 3.3 Payment Agent
**Vai trò**: Chuyên gia về thanh toán và đối soát

**Input**:
- `order_id` từ Coordinator
- `item_total` và `freight_total` từ Order & Seller Agent

**Quyền truy cập**:
- `olist_order_payments_dataset.csv`

**Nhiệm vụ**:
1. Truy xuất tất cả payment rows của order
2. Tính `payment_total` (tổng các payment rows)
3. So sánh với `item_total + freight_total`
4. Phát hiện split payment (≥2 payment rows)
5. Kiểm tra sai số (tolerance ≤0.10 BRL)

**Output handoff**:
```python
{
  "order_id": "abc123",
  "payments": [
    {"payment_sequential": 1, "payment_value": 115.0}
  ],
  "payment_total_brl": 115.0,
  "payment_count": 1,
  "is_split_payment": false,
  "payment_matches_order": true,  # within 0.10 BRL
  "difference_brl": 0.0
}
```

---

### 3.4 Delivery Agent
**Vai trò**: Chuyên gia về timeline giao hàng

**Input**:
- Order data từ Order & Seller Agent (timestamps)

**Nhiệm vụ**:
1. Parse các timestamp quan trọng:
   - `order_purchase_timestamp`
   - `shipping_limit_date` (deadline seller phải bàn giao)
   - `order_delivered_carrier_date` (thời điểm carrier nhận hàng)
   - `order_delivered_customer_date` (thời điểm giao tới khách)
   - `order_estimated_delivery_date` (cam kết giao hàng)

2. Xác định late delivery:
   - Late if: `order_delivered_customer_date > order_estimated_delivery_date`

3. Xác định trách nhiệm:
   - **Seller's fault**: `order_delivered_carrier_date > shipping_limit_date`
   - **Logistics fault**: `order_delivered_carrier_date ≤ shipping_limit_date` but still late

**Output handoff**:
```python
{
  "order_id": "abc123",
  "is_late_delivery": true,
  "late_by_days": 5,
  "seller_handoff_late": true,  # carrier nhận hàng sau deadline
  "responsible_party": "seller",
  "responsible_seller_id": "seller_xyz"
}
```

---

### 3.5 Policy Agent
**Vai trò**: Áp dụng quy tắc nghiệp vụ EC_POLICY_V1

**Input**:
- Tất cả kết quả từ các agent trước

**Nhiệm vụ**:
1. Áp dụng quy tắc theo thứ tự ưu tiên:
   - Priority 1: `canceled_order_paid`
   - Priority 2: `unavailable_order_paid`
   - Priority 3: `late_delivery_seller`
   - Priority 4: `late_delivery_logistics`
   - Priority 5: `valid_split_payment`
   - Priority 6: `unsupported_late_claim`

2. Xác định:
   - `primary_issue`
   - `root_cause_code`
   - `responsible_parties`
   - `recommended_refund_brl`
   - `resolution_actions`

**Logic áp dụng**:
```python
if order_status == "canceled" and payment_total > 0:
    primary_issue = "canceled_order_paid"
    responsible = "platform"
    refund = payment_total
    action = "issue_full_refund"
    
elif order_status == "unavailable" and payment_total > 0:
    primary_issue = "unavailable_order_paid"
    responsible = "platform"
    refund = payment_total
    action = "issue_full_refund"
    
elif is_late_delivery and seller_handoff_late:
    primary_issue = "late_delivery_seller"
    responsible = ("seller", seller_id)
    refund = freight_total
    action = "refund_freight"
    
elif is_late_delivery and not seller_handoff_late:
    primary_issue = "late_delivery_logistics"
    responsible = "logistics_provider"
    refund = freight_total
    action = "refund_freight"
    
elif payment_count >= 2 and payment_matches_order:
    primary_issue = "valid_split_payment"
    responsible = None
    refund = 0.0
    action = "explain_valid_split_payment"
    
elif not is_late_delivery and payment_matches_order:
    primary_issue = "unsupported_late_claim"
    responsible = None
    refund = 0.0
    action = "reject_late_refund"
```

**Output handoff**:
```python
{
  "primary_issue": "late_delivery_seller",
  "root_cause_code": "SELLER_HANDOFF_AFTER_LIMIT",
  "responsible_parties": [
    {"party_type": "seller", "party_id": "seller_xyz"}
  ],
  "recommended_refund_brl": 15.0,
  "resolution_actions": ["refund_freight"],
  "confidence": 0.95
}
```

---

### 3.6 Verifier Agent
**Vai trò**: Kiểm tra tính hợp lệ của output trước khi ghi file

**Input**:
- Aggregated result từ Coordinator

**Nhiệm vụ**:
1. **Validate Evidence IDs**:
   - Format: `order:<id>`, `item:<order_id>:<item_id>`, `payment:<order_id>:<seq>`, `seller:<id>`, `policy:<code>`
   - Kiểm tra ID tồn tại trong dữ liệu thực

2. **Validate Schema**:
   - Đảm bảo đủ các field bắt buộc
   - Giới hạn: max 5 IDs mỗi entity, max 10 evidence, max 3 causes, max 3 parties, max 5 actions
   - `confidence` trong [0, 1]

3. **Validate Math**:
   - `payment_total ≈ item_total + freight_total` (trong sai số 0.10)
   - Làm tròn 2 chữ số thập phân
   - `recommended_refund ≤ payment_total`

4. **Validate case_status**:
   - `action_required` if refund > 0
   - `no_action` if refund = 0

**Output**:
- Valid JSON file ghi vào `output/EC_XXX.json`
- Error report nếu có vấn đề

---

## 4. Handoff workflow

```
1. Coordinator receives case
   ├─> Extract order_id
   └─> Dispatch to specialized agents

2. Parallel investigation phase:
   ├─> Order & Seller Agent: Query order, items, sellers → {order_data}
   ├─> Payment Agent: Query payments → {payment_data}
   └─> Delivery Agent: Analyze timeline → {delivery_analysis}

3. Policy application:
   └─> Policy Agent: Apply rules on aggregated data → {resolution}

4. Verification & output:
   └─> Verifier Agent: Validate & write JSON → output/EC_XXX.json
```

**Handoff mechanism**:
- Sử dụng LangGraph state machine
- Mỗi agent trả về structured output (Pydantic model)
- Coordinator merge results vào shared state
- Pass state qua các node theo graph topology

---

## 5. Quyền truy cập dữ liệu

| Agent | CSV access | Write permission |
|-------|-----------|------------------|
| Coordinator | ❌ Không | ❌ Không |
| Order & Seller | ✅ orders, items, sellers, customers | ❌ Không |
| Payment | ✅ payments | ❌ Không |
| Delivery | ❌ Không (nhận từ Order Agent) | ❌ Không |
| Policy | ❌ Không (nhận từ agents khác) | ❌ Không |
| Verifier | ✅ Tất cả (để validate IDs) | ✅ Ghi output/ |

**Nguyên tắc**:
- Mỗi agent chỉ đọc CSV thuộc domain của mình
- Không agent nào ghi vào CSV nguồn
- Chỉ Verifier được ghi file output

---

## 6. Trace và logging

### 6.1 trace.jsonl
Ghi lại mỗi agent call trong quá trình xử lý:

```jsonl
{"timestamp": "2026-08-05T10:00:01", "case_id": "EC_001", "agent": "coordinator", "action": "start", "order_id": "abc123"}
{"timestamp": "2026-08-05T10:00:02", "case_id": "EC_001", "agent": "order_seller", "action": "query_order", "result": "found"}
{"timestamp": "2026-08-05T10:00:03", "case_id": "EC_001", "agent": "payment", "action": "query_payments", "payment_count": 1}
{"timestamp": "2026-08-05T10:00:04", "case_id": "EC_001", "agent": "delivery", "action": "analyze_timeline", "is_late": true}
{"timestamp": "2026-08-05T10:00:05", "case_id": "EC_001", "agent": "policy", "action": "apply_rules", "primary_issue": "late_delivery_seller"}
{"timestamp": "2026-08-05T10:00:06", "case_id": "EC_001", "agent": "verifier", "action": "validate", "status": "passed"}
{"timestamp": "2026-08-05T10:00:07", "case_id": "EC_001", "agent": "coordinator", "action": "complete", "output": "output/EC_001.json"}
```

### 6.2 metadata.json
```json
{
  "model": {
    "name": "Qwen/Qwen3.5-9B",
    "parameters": "9B",
    "provider": "huggingface",
    "inference_mode": "local"
  },
  "framework": {
    "orchestration": "langgraph",
    "agent_library": "langchain",
    "version": "0.x.x"
  },
  "runtime": {
    "python_version": "3.11",
    "execution_date": "2026-08-05",
    "total_cases": 50,
    "total_duration_seconds": 1234.5
  },
  "performance": {
    "avg_case_duration_seconds": 24.69,
    "success_rate": 1.0
  }
}
```

---

## 7. Error handling

### 7.1 Missing data
- Nếu `order_id` không tồn tại: confidence = 0.0, primary_issue = "data_not_found"
- Nếu order không có items: `item_ids = []`, `item_total = 0.0`
- Nếu không có payments: `payment_total = 0.0`

### 7.2 Ambiguous cases
- Nếu nhiều sellers và có sellers vi phạm khác nhau: chọn seller có item đầu tiên vi phạm
- Nếu timeline không đầy đủ: không thể xác định late delivery → fallback sang check payment

### 7.3 Validation failures
- Evidence ID không hợp lệ: loại bỏ khỏi danh sách
- Schema vi phạm giới hạn: trim xuống max allowed
- Math sai: log warning nhưng vẫn output (để người chấm thấy lỗi)

---

## 8. Scalability và optimization

- **Batch processing**: Xử lý nhiều cases song song (asyncio)
- **CSV caching**: Load CSV một lần, cache trong memory
- **Index building**: Tạo dict index cho `order_id`, `customer_id`, `seller_id` lookup O(1)
- **Model reuse**: Khởi tạo model một lần, reuse cho tất cả agents

---

## 9. Testing strategy

### Unit tests
- Test mỗi agent độc lập với mock data
- Test policy logic với các edge cases
- Test evidence ID formatting

### Integration tests
- Test end-to-end với 1 case mẫu
- Verify output schema
- Verify handoff giữa agents

### Validation
- Cross-check output với dữ liệu CSV nguồn
- Verify math: payment_total = item_total + freight_total
- Verify evidence IDs tồn tại

---

## 10. Cam kết về kiến trúc

✅ Phân công agent rõ ràng theo domain  
✅ Handoff thực sự giữa các agent (không phải 1 agent làm tất)  
✅ Quyền truy cập dữ liệu được kiểm soát  
✅ Evidence dựa trên dữ liệu thực, không tự tạo ra  
✅ Trace đầy đủ để audit  
✅ Model ≤ 10B parameters (Qwen3.5-9B)  

---

**Document version**: 1.0  
**Last updated**: 2026-08-05  
**Author**: K3-Day9-B8-D304 Team
