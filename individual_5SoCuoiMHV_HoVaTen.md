# Member Role Report - Day 9 Multi-Agent E-commerce Dispute Resolution

## 1. Thong tin ca nhan

| Thong tin | Noi dung |
| --- | --- |
| Ho va ten | [Dien ho va ten] |
| MSSV | [Dien MSSV] |
| Khoa/Lop | K3 |
| Vai tro chinh | Multi-agent pipeline, policy logic, output verification |
| Ngay hoan thanh | 2026-08-05 |

## 2. Vai tro va pham vi cong viec

| Module/deliverable | File/ham phu trach | Input nhan vao | Output ban giao | Trang thai |
| --- | --- | --- | --- | --- |
| Multi-agent orchestration | `src/multi_agent_dispute.py` | `input/EC_*.json`, Olist CSV | 50 JSON trong `output/` | Hoan thanh |
| Output validation | `src/validate_outputs.py` | 50 output JSON, CSV reference | Bao cao validation, issue distribution | Hoan thanh |
| Architecture documentation | `architecture.md` | Source code va lab policy | Mo ta agent, handoff, evidence, model | Hoan thanh |
| Runtime trace/metadata | `logging/trace.jsonl`, `logging/metadata.json` | Ket qua chay pipeline | Trace tung agent va model metadata | Hoan thanh |

## 3. Ket qua theo vai tro

| Nhiem vu da thuc hien | Artifact lien quan | Ket qua ban giao | Cach xac minh |
| --- | --- | --- | --- |
| Doi chieu order, item, seller | `OrderSellerAgent` | Item total, freight total, seller IDs | Trace agent va output JSON |
| Doi soat thanh toan | `PaymentAgent` | Payment total, split-payment status | `python src/validate_outputs.py` |
| Xac dinh cham giao | `DeliveryAgent` | Seller handoff late/on-time, delivered after estimate | Trace agent |
| Ap dung policy uu tien | `PolicyAgent` | Primary issue, root cause, refund, action | 50 output JSON |
| Kiem tra truoc khi nop | `VerifierAgent`, `src/validate_outputs.py` | 0 validation error | Validator summary |

Output validation:

```bash
python src/multi_agent_dispute.py
python src/validate_outputs.py
```

Ket qua:

```json
{
  "output_file_count": 50,
  "issue_counts": {
    "canceled_order_paid": 8,
    "late_delivery_logistics": 8,
    "late_delivery_seller": 8,
    "unavailable_order_paid": 8,
    "unsupported_late_claim": 9,
    "valid_split_payment": 9
  },
  "error_count": 0
}
```

## 4. Giai thich ky thuat

### Van de can giai quyet

Moi case la mot khieu nai cua khach hang ve mot order Olist. He thong phai join nhieu bang CSV, xac dinh issue chinh, ben chiu trach nhiem, evidence IDs, so tien hoan va action theo `EC_POLICY_V1`.

### Cach trien khai

Pipeline duoc chia thanh 6 agent. Moi agent chi tao fact trong pham vi cua minh, sau do handoff cho agent tiep theo. PolicyAgent ap dung rule theo dung thu tu uu tien trong README. VerifierAgent kiem tra schema/entity/evidence truoc khi ghi file.

### Ly do chon deterministic multi-agent

Lab gioi han model duoi 10B. Model duoc khai bao la `Qwen/Qwen2.5-7B-Instruct` vi nho hon 10B va ho tro tieng Viet tot. Tuy nhien cac truong duoc cham diem nhu refund, evidence ID va responsible party duoc sinh bang rule-based agents de tranh LLM tu tao su kien khong co trong CSV.

## 5. Quyet dinh ky thuat quan trong

- Boi canh: Leaderboard cham theo output JSON, evidence va so tien.
- Phuong an 1: Goi LLM cho tung case de tu suy luan.
- Phuong an 2: Dung multi-agent deterministic, LLM chi dung cho thuyet minh/compliance neu can.
- Phuong an da chon: Phuong an 2.
- Ly do: Chinh xac, lap lai duoc, khong hallucinate evidence, khong ton API key, phu hop policy ro rang.
- Bang chung: Validator doc lap tra ve 50 output file va 0 loi.

## 6. Loi/blocker da xu ly

- Trieu chung: File bao cao mau co noi dung khong khop lab e-commerce va co cau hoi tu lab Crossref/vector index.
- Nguyen nhan goc: Template chung chua duoc cap nhat theo de bai ngay 09.
- Cach xu ly: Thay bang report dung workflow Olist dispute resolution.
- Cach xac minh: Doc `individual_5SoCuoiMHV_HoVaTen.md` va doi chieu voi `architecture.md`.

## 7. Hieu biet ve luong end-to-end

1. Input case cung cap `claimed_order_id`.
2. CoordinatorAgent tao context va giao cho cac domain agents.
3. OrderSellerAgent doc order/items/sellers; PaymentAgent doc payments; DeliveryAgent so sanh delivery timestamps.
4. PolicyAgent ap dung `EC_POLICY_V1` theo thu tu uu tien.
5. VerifierAgent kiem tra schema va evidence ID.
6. Pipeline ghi output JSON, trace va metadata.
7. Khi nop leaderboard chi nen zip 50 file JSON trong `output/`.

## 8. Cam ket

- [x] Noi dung bao cao phan anh dung phan viec da lam.
- [x] Co the giai thich luong end-to-end cua pipeline.
- [x] Ket qua da duoc kiem chung bang validator.
- [x] Bao cao khong chua `.env`, API key, token hoac secret.
- [x] Bao cao khong sao chep bao cao cua thanh vien khac.

**Ho va ten:** [Dien ho va ten]  
**Ngay xac nhan:** 2026-08-05
