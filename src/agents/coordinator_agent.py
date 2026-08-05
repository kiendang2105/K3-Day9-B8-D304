"""
Coordinator Agent
Orchestrates the multi-agent workflow
"""
import json
import os
from typing import Dict, Any
from src.models.schemas import InputCase, AgentState
from src.utils.logger import TraceLogger
from src.config.constants import INPUT_DIR


class CoordinatorAgent:
    """Agent responsible for workflow orchestration"""
    
    def __init__(self, trace_logger: TraceLogger):
        self.trace_logger = trace_logger
    
    def load_case(self, case_id: str) -> InputCase:
        """Load case from input directory"""
        input_file = os.path.join(INPUT_DIR, f"{case_id}.json")
        
        with open(input_file, 'r') as f:
            case_data = json.load(f)
        
        return InputCase(**case_data)
    
    def initialize_state(self, case_id: str) -> AgentState:
        """
        Initialize investigation state for a case
        
        Returns:
            Initial AgentState with case_id and order_id
        """
        self.trace_logger.log(
            case_id=case_id,
            agent="coordinator",
            action="load_case"
        )
        
        # Load case
        case = self.load_case(case_id)
        order_id = case.customer_request.claimed_order_id
        
        self.trace_logger.log(
            case_id=case_id,
            agent="coordinator",
            action="initialize_state",
            order_id=order_id
        )
        
        # Initialize state
        state = AgentState(
            case_id=case_id,
            order_id=order_id
        )
        
        return state
    
    def finalize(self, state: AgentState) -> AgentState:
        """Finalize the investigation"""
        self.trace_logger.log(
            case_id=state.case_id,
            agent="coordinator",
            action="finalize",
            has_output=state.output is not None,
            error_count=len(state.errors)
        )
        
        if state.errors:
            print(f"  ⚠️  Errors: {', '.join(state.errors)}")
        
        return state
