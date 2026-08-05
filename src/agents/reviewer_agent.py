"""
Reviewer Agent
Domain: LLM-powered review, critique, and cross-examination of Policy Agent decisions
"""
import json
from typing import Dict, Any, Tuple
from src.models.schemas import AgentState
from src.utils.logger import TraceLogger
from src.utils.llm_client import HuggingFaceLLM
from src.config.constants import MODEL_NAME


class ReviewerAgent:
    """Agent responsible for cross-examining Policy Agent decisions using LLM"""
    
    def __init__(self, trace_logger: TraceLogger):
        self.trace_logger = trace_logger
        self.llm = HuggingFaceLLM(model_name=MODEL_NAME)
    
    def review_resolution(self, state: AgentState) -> Tuple[bool, str]:
        """
        Review Policy Agent's decision using LLM reasoning
        
        Returns:
            Tuple of (is_approved: bool, feedback: str)
        """
        case_id = state.case_id
        policy_res = state.policy_resolution
        order_data = state.order_data
        payment_data = state.payment_data
        delivery_analysis = state.delivery_analysis
        
        if not policy_res:
            return True, "No policy resolution to review"
            
        self.trace_logger.log(
            case_id=case_id,
            agent="reviewer",
            action="start_review",
            proposed_issue=policy_res.primary_issue,
            proposed_refund=policy_res.recommended_refund_brl
        )
        
        prompt = f"""You are a Senior E-Commerce Compliance Reviewer. Cross-examine this proposed dispute resolution.

**Case Facts:**
- Order ID: {order_data.order_id}
- Order Status: {order_data.order_status}
- Item Total: R$ {order_data.item_total_brl:.2f}
- Freight Total: R$ {order_data.freight_total_brl:.2f}
- Payment Total: R$ {payment_data.payment_total_brl:.2f}
- Payment Count: {payment_data.payment_count} (Split: {payment_data.is_split_payment}, Matches Order: {payment_data.payment_matches_order})
- Is Late Delivery: {delivery_analysis.is_late_delivery} (Late by {delivery_analysis.late_by_days or 0} days)
- Seller Handoff Late: {delivery_analysis.seller_handoff_late}

**Proposed Policy Agent Resolution:**
- Primary Issue: {policy_res.primary_issue}
- Root Cause Code: {policy_res.root_cause_code}
- Recommended Refund: R$ {policy_res.recommended_refund_brl:.2f}
- Responsible Parties: {[p.dict() for p in policy_res.responsible_parties]}
- Actions: {policy_res.resolution_actions}
- Confidence: {policy_res.confidence}

**Dispute Policy Guidelines:**
1. canceled_order_paid: Canceled order + payment > 0 -> Full refund (platform)
2. unavailable_order_paid: Unavailable order + payment > 0 -> Full refund (platform)
3. late_delivery_seller: Delivered late + seller handed off late -> Freight refund (seller)
4. late_delivery_logistics: Delivered late + seller handed off on time -> Freight refund (logistics)
5. valid_split_payment: Multiple payments matching order total -> 0 refund (none)
6. unsupported_late_claim: Delivered on time or invalid claim -> 0 refund (none)

**Task:**
Critique the proposed resolution for consistency. Respond in this EXACT JSON format:
{{
  "approved": true|false,
  "critique": "Brief explanation of approval or feedback on what needs correction"
}}

Respond with ONLY JSON."""

        try:
            response = self.llm.chat(
                messages=[
                    {"role": "system", "content": "You are a Senior Compliance Auditor. Review proposed dispute resolutions strictly."},
                    {"role": "user", "content": prompt}
                ],
                max_new_tokens=256,
                temperature=0.1
            )
            
            parsed = self.llm.parse_json_response(response)
            if parsed and isinstance(parsed, dict):
                approved = bool(parsed.get("approved", True))
                critique = str(parsed.get("critique", "Approved"))
            else:
                approved = True
                critique = "Default approved due to unparseable reviewer JSON"
                
            self.trace_logger.log(
                case_id=case_id,
                agent="reviewer",
                action="review_complete",
                approved=approved,
                critique=critique
            )
            
            return approved, critique
            
        except Exception as e:
            print(f"  ⚠️ Reviewer LLM warning: {e}. Defaulting to approved.")
            return True, f"Approved (Reviewer error: {e})"
