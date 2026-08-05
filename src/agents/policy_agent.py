"""
Policy Agent
Domain: Business rules and policy application using LLM
"""
from typing import List
import json
from src.models.schemas import PolicyResolution, ResponsibleParty, AgentState
from src.utils.logger import TraceLogger
from src.utils.llm_client import HuggingFaceLLM
from src.config.constants import (
    MODEL_NAME,
    ROOT_CAUSE_CODES,
    RESOLUTION_ACTIONS
)


class PolicyAgent:
    """Agent responsible for applying business rules (EC_POLICY_V1) using LLM"""
    
    def __init__(self, trace_logger: TraceLogger):
        self.trace_logger = trace_logger
        self.llm = HuggingFaceLLM(model_name=MODEL_NAME)
    
    def apply_policy(self, state: AgentState) -> AgentState:
        """
        Apply EC_POLICY_V1 rules using LLM to determine resolution
        
        Returns:
            Updated state with policy_resolution populated
        """
        case_id = state.case_id
        
        if not all([state.order_data, state.payment_data, state.delivery_analysis]):
            state.errors.append("Policy agent called before all prerequisite data available")
            return state
        
        self.trace_logger.log(
            case_id=case_id,
            agent="policy",
            action="start_policy_application_with_llm"
        )
        
        order_data = state.order_data
        payment_data = state.payment_data
        delivery_analysis = state.delivery_analysis
        
        # Build prompt for LLM
        prompt = self._build_policy_prompt(order_data, payment_data, delivery_analysis, state.review_feedback)
        
        try:
            # Call LLM
            response = self.llm.chat(
                messages=[
                    {
                        "role": "system",
                        "content": "You are an expert e-commerce dispute resolution agent. Analyze cases and apply business rules accurately."
                    },
                    {
                        "role": "user",
                        "content": prompt
                    }
                ],
                max_new_tokens=500,
                temperature=0.1
            )
            
            # Parse LLM response
            decision = self._parse_llm_response(response, order_data, payment_data, delivery_analysis)
            
            # Create policy resolution
            policy_resolution = PolicyResolution(
                primary_issue=decision["primary_issue"],
                root_cause_code=decision["root_cause_code"],
                responsible_parties=decision["responsible_parties"],
                recommended_refund_brl=decision["recommended_refund"],
                resolution_actions=decision["resolution_actions"],
                confidence=decision["confidence"]
            )
            
            self.trace_logger.log(
                case_id=case_id,
                agent="policy",
                action="policy_applied_via_llm",
                primary_issue=decision["primary_issue"],
                refund=decision["recommended_refund"],
                llm_response_length=len(response)
            )
            
            state.policy_resolution = policy_resolution
            
        except Exception as e:
            error_msg = f"LLM policy decision failed: {e}"
            print(f"  ❌ {error_msg}")
            state.errors.append(error_msg)
            self.trace_logger.log(
                case_id=case_id,
                agent="policy",
                action="llm_failed",
                error=str(e)
            )
            raise RuntimeError(f"Policy Agent requires LLM but LLM failed: {e}")
        
        return state
    
    def _build_policy_prompt(self, order_data, payment_data, delivery_analysis, review_feedback: str = None) -> str:
        """Build prompt for LLM policy decision"""
        # Add review feedback section if this is a reflection iteration
        feedback_section = ""
        if review_feedback:
            feedback_section = f"""\n**Previous Review Feedback (Refine your decision accordingly):**\n{review_feedback}\n"""

        prompt = f"""Analyze this e-commerce dispute case and determine the appropriate resolution.
{feedback_section}
**Order Information:**
- Order ID: {order_data.order_id}
- Order Status: {order_data.order_status}
- Number of Items: {len(order_data.items)}
- Item Total: R$ {order_data.item_total_brl:.2f}
- Freight Total: R$ {order_data.freight_total_brl:.2f}

**Payment Information:**
- Number of Payments: {payment_data.payment_count}
- Payment Total: R$ {payment_data.payment_total_brl:.2f}
- Is Split Payment: {payment_data.is_split_payment}
- Payment Matches Order: {payment_data.payment_matches_order}

**Delivery Information:**
- Is Late Delivery: {delivery_analysis.is_late_delivery}
- Seller Handoff Late: {delivery_analysis.seller_handoff_late}
- Responsible Party: {delivery_analysis.responsible_party or "N/A"}
- Responsible Seller: {delivery_analysis.responsible_seller_id or "N/A"}

**Business Rules (EC_POLICY_V1) - Apply in Priority Order:**

1. **canceled_order_paid**: If order status is "canceled" AND payment > 0
   → Responsible: platform (OLIST_PLATFORM)
   → Refund: Full payment amount
   → Action: issue_full_refund

2. **unavailable_order_paid**: If order status is "unavailable" AND payment > 0
   → Responsible: platform (OLIST_PLATFORM)
   → Refund: Full payment amount
   → Action: issue_full_refund

3. **late_delivery_seller**: If delivered late AND seller handed off late
   → Responsible: seller (specific seller_id)
   → Refund: Freight total
   → Action: refund_freight

4. **late_delivery_logistics**: If delivered late BUT seller handed off on time
   → Responsible: logistics_provider (LOGISTICS_PROVIDER)
   → Refund: Freight total
   → Action: refund_freight

5. **valid_split_payment**: If ≥2 payments AND payment matches order total
   → Responsible: None
   → Refund: 0
   → Action: explain_valid_split_payment

6. **unsupported_late_claim**: If none of above apply (default)
   → Responsible: None
   → Refund: 0
   → Action: reject_late_refund

**Task:**
Determine which rule applies and respond in this EXACT JSON format:
{{
  "primary_issue": "rule_name",
  "responsible_party_type": "platform|seller|logistics_provider|none",
  "responsible_party_id": "ID or N/A",
  "recommended_refund": 0.00,
  "confidence": 0.95
}}

Respond with ONLY the JSON, no additional text."""

        return prompt
    
    def _parse_llm_response(self, response: str, order_data, payment_data, delivery_analysis) -> dict:
        """Parse LLM response into structured decision"""
        # Try to parse JSON from LLM response
        parsed = self.llm.parse_json_response(response)
        
        if not parsed:
            # No fallback - fail if LLM doesn't return valid JSON
            error_msg = f"LLM did not return valid JSON. Response: {response[:200]}"
            print(f"  ❌ {error_msg}")
            raise ValueError(error_msg)
        
        primary_issue = parsed.get("primary_issue", "unsupported_late_claim")
        
        # Build responsible parties
        responsible_parties = []
        party_type = parsed.get("responsible_party_type", "none")
        party_id = parsed.get("responsible_party_id", "N/A")
        
        if party_type != "none":
            responsible_parties.append(
                ResponsibleParty(party_type=party_type, party_id=party_id)
            )
        
        return {
            "primary_issue": primary_issue,
            "root_cause_code": ROOT_CAUSE_CODES.get(primary_issue, "DELIVERY_WITHIN_ESTIMATE"),
            "responsible_parties": responsible_parties,
            "recommended_refund": round(float(parsed.get("recommended_refund", 0.0)), 2),
            "resolution_actions": RESOLUTION_ACTIONS.get(primary_issue, ["reject_late_refund"]),
            "confidence": float(parsed.get("confidence", 0.9))
        }

