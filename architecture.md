# Multi-Agent Architecture - E-commerce Dispute Resolution

## Model choice

- Declared model: `Qwen/Qwen2.5-7B-Instruct`
- Parameter size: 7B, under the 10B lab limit
- Usage strategy: use the model for reasoning/compliance explanation if needed, but produce scored JSON fields with deterministic data agents. This avoids hallucinated evidence IDs and unstable refund calculations.

## Agents

| Agent | Data access | Responsibility | Handoff output |
| --- | --- | --- | --- |
| CoordinatorAgent | Input JSON | Reads `case_id`, `opened_at`, `claimed_order_id`, `policy_version`; orchestrates the workflow | Case context |
| OrderSellerAgent | `olist_orders_dataset.csv`, `olist_order_items_dataset.csv`, `olist_sellers_dataset.csv` | Loads order status, items, sellers, item total, freight total | Order/item/seller facts |
| PaymentAgent | `olist_order_payments_dataset.csv` | Computes payment rows, payment IDs, payment total, split-payment reconciliation | Payment facts |
| DeliveryAgent | Order and item facts | Compares customer delivery date vs estimated date and carrier handoff date vs item shipping limit | Delivery-delay facts |
| PolicyAgent | Facts from prior agents | Applies `EC_POLICY_V1` in priority order and determines issue, root cause, party, refund, action | Policy decision |
| VerifierAgent | CSV indexes and final JSON | Checks schema limits, valid entity IDs, confidence range, evidence count and output consistency | Final JSON |

## Handoff flow

1. CoordinatorAgent receives one `input/EC_*.json` case.
2. OrderSellerAgent joins the claimed order with item and seller rows.
3. PaymentAgent reconciles payment rows against item plus freight total.
4. DeliveryAgent checks late delivery and whether seller handoff happened after `shipping_limit_date`.
5. PolicyAgent applies the official priority order:
   - `canceled_order_paid`
   - `unavailable_order_paid`
   - `late_delivery_seller`
   - `late_delivery_logistics`
   - `valid_split_payment`
   - `unsupported_late_claim`
6. VerifierAgent validates output before writing `output/EC_*.json`.
7. Each agent writes a trace event to `logging/trace.jsonl`.

## Evidence policy

Only evidence IDs directly derivable from CSV rows are emitted:

- `order:<order_id>`
- `item:<order_id>:<order_item_id>`
- `payment:<order_id>:<payment_sequential>`
- `seller:<seller_id>`
- `policy:<root_cause_code>`

The verifier enforces maximum 10 evidence IDs per case and maximum 5 affected IDs for each entity set.

## Financial logic

- `item_total_brl` is the sum of `price` from order items.
- `freight_total_brl` is the sum of `freight_value` from order items.
- `payment_total_brl` is the sum of `payment_value` from payment rows.
- Full-refund issues refund `payment_total_brl`.
- Late-delivery issues refund `freight_total_brl`.
- No-action issues refund `0.00`.
- All values are rounded to two decimals.

## Reproducibility

Run:

```bash
python src/multi_agent_dispute.py
python src/validate_outputs.py
```

Artifacts:

- `output/EC_001.json` to `output/EC_050.json`
- `logging/trace.jsonl`
- `logging/metadata.json`
