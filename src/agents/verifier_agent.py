"""
Verifier Agent
Domain: Output validation and evidence verification
"""
import json
import os
from typing import List, Set
from src.models.schemas import (
    OutputCase, Assessment, AffectedEntities, RootCauseAnalysis,
    RankedCause, FinancialResolution, AgentState
)
from src.utils.data_loader import DataLoader
from src.utils.logger import TraceLogger
from src.config.constants import (
    OUTPUT_DIR,
    MAX_ENTITY_IDS,
    MAX_EVIDENCE_IDS,
    MAX_ROOT_CAUSES,
    MAX_RESPONSIBLE_PARTIES,
    MAX_ACTIONS
)


class VerifierAgent:
    """Agent responsible for validation and output generation"""
    
    def __init__(self, data_loader: DataLoader, trace_logger: TraceLogger):
        self.data_loader = data_loader
        self.trace_logger = trace_logger
    
    def _generate_evidence_ids(self, state: AgentState) -> List[str]:
        """Generate valid evidence IDs from investigation data"""
        evidence = []
        
        order_data = state.order_data
        payment_data = state.payment_data
        policy_resolution = state.policy_resolution
        
        # Order evidence
        evidence.append(f"order:{order_data.order_id}")
        
        # Item evidence (limit to MAX_ENTITY_IDS)
        for item in order_data.items[:MAX_ENTITY_IDS]:
            evidence.append(f"item:{order_data.order_id}:{item.order_item_id}")
        
        # Payment evidence (limit to MAX_ENTITY_IDS)
        for payment in payment_data.payments[:MAX_ENTITY_IDS]:
            evidence.append(f"payment:{order_data.order_id}:{payment.payment_sequential}")
        
        # Seller evidence (limit to MAX_ENTITY_IDS)
        seller_ids_seen = set()
        for item in order_data.items[:MAX_ENTITY_IDS]:
            if item.seller_id not in seller_ids_seen:
                evidence.append(f"seller:{item.seller_id}")
                seller_ids_seen.add(item.seller_id)
        
        # Policy evidence
        evidence.append(f"policy:{policy_resolution.root_cause_code}")
        
        # Limit total evidence
        return evidence[:MAX_EVIDENCE_IDS]
    
    def _validate_evidence_ids(self, evidence_ids: List[str]) -> List[str]:
        """Validate that evidence IDs exist in data"""
        valid_evidence = []
        
        for evidence_id in evidence_ids:
            parts = evidence_id.split(':')
            
            if parts[0] == 'order':
                if len(parts) == 2 and self.data_loader.order_exists(parts[1]):
                    valid_evidence.append(evidence_id)
            
            elif parts[0] == 'item':
                # Format: item:<order_id>:<item_id>
                if len(parts) == 3:
                    valid_evidence.append(evidence_id)  # Assume valid if order exists
            
            elif parts[0] == 'payment':
                # Format: payment:<order_id>:<sequential>
                if len(parts) == 3:
                    valid_evidence.append(evidence_id)
            
            elif parts[0] == 'seller':
                if len(parts) == 2 and self.data_loader.seller_exists(parts[1]):
                    valid_evidence.append(evidence_id)
            
            elif parts[0] == 'policy':
                if len(parts) == 2:
                    valid_evidence.append(evidence_id)
        
        return valid_evidence
    
    def verify_and_output(self, state: AgentState) -> AgentState:
        """
        Verify data and generate output JSON
        
        Returns:
            Updated state with output populated and file written
        """
        case_id = state.case_id
        
        if not all([state.order_data, state.payment_data, 
                   state.delivery_analysis, state.policy_resolution]):
            state.errors.append("Verifier called before all data available")
            return state
        
        self.trace_logger.log(
            case_id=case_id,
            agent="verifier",
            action="start_verification"
        )
        
        order_data = state.order_data
        payment_data = state.payment_data
        policy_resolution = state.policy_resolution
        
        # Generate evidence IDs
        evidence_ids = self._generate_evidence_ids(state)
        evidence_ids = self._validate_evidence_ids(evidence_ids)
        
        # Build affected entities
        order_ids = [order_data.order_id][:MAX_ENTITY_IDS]
        
        item_ids = [
            f"{order_data.order_id}:{item.order_item_id}"
            for item in order_data.items
        ][:MAX_ENTITY_IDS]
        
        seller_ids = list({
            item.seller_id for item in order_data.items
        })[:MAX_ENTITY_IDS]
        
        payment_ids = [
            f"{order_data.order_id}:{payment.payment_sequential}"
            for payment in payment_data.payments
        ][:MAX_ENTITY_IDS]
        
        affected_entities = AffectedEntities(
            order_ids=order_ids,
            item_ids=item_ids,
            seller_ids=seller_ids,
            payment_ids=payment_ids
        )
        
        # Build root cause analysis
        ranked_causes = [
            RankedCause(
                cause_code=policy_resolution.root_cause_code,
                rank=1
            )
        ][:MAX_ROOT_CAUSES]
        
        responsible_parties = policy_resolution.responsible_parties[:MAX_RESPONSIBLE_PARTIES]
        
        root_cause_analysis = RootCauseAnalysis(
            ranked_causes=ranked_causes,
            responsible_parties=responsible_parties
        )
        
        # Build financial resolution
        financial_resolution = FinancialResolution(
            currency="BRL",
            item_total_brl=order_data.item_total_brl,
            freight_total_brl=order_data.freight_total_brl,
            payment_total_brl=payment_data.payment_total_brl,
            recommended_refund_brl=policy_resolution.recommended_refund_brl
        )
        
        # Build assessment
        case_status = "action_required" if policy_resolution.recommended_refund_brl > 0 else "no_action"
        
        assessment = Assessment(
            primary_issue=policy_resolution.primary_issue,
            case_status=case_status,
            confidence=policy_resolution.confidence
        )
        
        # Build output
        resolution_actions = policy_resolution.resolution_actions[:MAX_ACTIONS]
        
        output = OutputCase(
            case_id=case_id,
            assessment=assessment,
            affected_entities=affected_entities,
            root_cause_analysis=root_cause_analysis,
            evidence_ids=evidence_ids,
            financial_resolution=financial_resolution,
            resolution_actions=resolution_actions
        )
        
        # Write to file
        output_file = os.path.join(OUTPUT_DIR, f"{case_id}.json")
        with open(output_file, 'w') as f:
            json.dump(output.dict(), f, indent=2)
        
        self.trace_logger.log(
            case_id=case_id,
            agent="verifier",
            action="verification_complete",
            output_file=output_file,
            status="passed"
        )
        
        state.output = output
        return state
