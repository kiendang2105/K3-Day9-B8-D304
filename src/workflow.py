"""
Multi-agent workflow orchestration using simple sequential execution
(Simplified version without LangGraph dependency for easier setup)
"""
from typing import List
import time
from src.agents.coordinator_agent import CoordinatorAgent
from src.agents.order_seller_agent import OrderSellerAgent
from src.agents.payment_agent import PaymentAgent
from src.agents.delivery_agent import DeliveryAgent
from src.agents.policy_agent import PolicyAgent
from src.agents.reviewer_agent import ReviewerAgent
from src.agents.verifier_agent import VerifierAgent
from src.config.constants import MAX_REFLECTION_ATTEMPTS
from src.utils.data_loader import DataLoader
from src.utils.logger import TraceLogger, MetadataLogger
from src.models.schemas import AgentState


class MultiAgentWorkflow:
    """Orchestrates the multi-agent workflow with LLM reflection and critique loop"""
    
    def __init__(self):
        # Initialize loggers
        self.trace_logger = TraceLogger()
        self.metadata_logger = MetadataLogger()
        
        # Initialize data loader (singleton)
        self.data_loader = DataLoader()
        
        # Initialize agents
        self.coordinator = CoordinatorAgent(self.trace_logger)
        self.order_seller_agent = OrderSellerAgent(self.data_loader, self.trace_logger)
        self.payment_agent = PaymentAgent(self.data_loader, self.trace_logger)
        self.delivery_agent = DeliveryAgent(self.trace_logger)
        self.policy_agent = PolicyAgent(self.trace_logger)
        self.reviewer_agent = ReviewerAgent(self.trace_logger)
        self.verifier_agent = VerifierAgent(self.data_loader, self.trace_logger)
    
    def process_case(self, case_id: str) -> AgentState:
        """
        Process a single case through the multi-agent pipeline
        
        Workflow:
        1. Coordinator: Load case and initialize state
        2. Order & Seller Agent: Investigate order, items, sellers
        3. Payment Agent: Investigate payments
        4. Delivery Agent: Analyze delivery timeline
        5. Policy Agent & Reviewer Agent: Apply policy with LLM critique/reflection loop
        6. Verifier Agent: Validate and generate output
        7. Coordinator: Finalize
        
        Returns:
            Final AgentState
        """
        start_time = time.time()
        
        try:
            # Step 1: Initialize
            state = self.coordinator.initialize_state(case_id)
            
            # Step 2: Order & Seller investigation
            state = self.order_seller_agent.investigate(state)
            
            # Step 3: Payment investigation
            state = self.payment_agent.investigate(state)
            
            # Step 4: Delivery analysis
            state = self.delivery_agent.investigate(state)
            
            # Step 5: Policy application & LLM Reflection Loop
            for reflection_idx in range(MAX_REFLECTION_ATTEMPTS + 1):
                state.reflection_count = reflection_idx
                state = self.policy_agent.apply_policy(state)
                
                approved, feedback = self.reviewer_agent.review_resolution(state)
                if approved or reflection_idx >= MAX_REFLECTION_ATTEMPTS:
                    break
                
                print(f"  🔄 Reflection {reflection_idx + 1}/{MAX_REFLECTION_ATTEMPTS}: Reviewer feedback: {feedback[:100]}...")
                state.review_feedback = feedback
            
            # Step 6: Verification and output
            state = self.verifier_agent.verify_and_output(state)
            
            # Step 7: Finalize
            state = self.coordinator.finalize(state)
            
            # Record duration
            duration = time.time() - start_time
            self.metadata_logger.record_case(duration)
            
            return state
            
        except Exception as e:
            print(f"❌ Error processing {case_id}: {str(e)}")
            self.trace_logger.log(
                case_id=case_id,
                agent="workflow",
                action="error",
                error=str(e)
            )
            raise
    
    def process_all_cases(self, case_ids: List[str], skip_existing: bool = False) -> None:
        """
        Process all cases sequentially
        
        Args:
            case_ids: List of case IDs to process (e.g., ["EC_001", "EC_002", ...])
            skip_existing: Whether to skip cases that already have an output JSON
        """
        import os
        from src.config.constants import OUTPUT_DIR
        
        print(f"\n🚀 Starting multi-agent workflow for {len(case_ids)} cases\n")
        
        for idx, case_id in enumerate(case_ids, 1):
            out_file = os.path.join(OUTPUT_DIR, f"{case_id}.json")
            if skip_existing and os.path.exists(out_file) and os.path.getsize(out_file) > 100:
                print(f"[{idx}/{len(case_ids)}] ⏩ {case_id} already completed (found {out_file}), skipping...")
                continue

            print(f"[{idx}/{len(case_ids)}] Processing {case_id}...")
            
            try:
                state = self.process_case(case_id)
                
                if state.output:
                    print(f"  ✅ {case_id} completed - {state.output.assessment.primary_issue}")
                else:
                    print(f"  ⚠️  {case_id} completed with issues")
                    
            except Exception as e:
                print(f"  ❌ {case_id} failed: {str(e)}")
                continue
            
            # Sleep 4 seconds after every 9 cases for API rate limit recovery
            if idx % 9 == 0 and idx < len(case_ids):
                print(f"  ⏳ Processed {idx} cases. Sleeping 4s for API rate limit recovery...")
                time.sleep(4)
        
        print(f"\n✅ All cases processed!\n")
        
        # Save metadata
        from src.config.constants import MODEL_NAME
        metadata = self.metadata_logger.save(MODEL_NAME)
        print(f"📊 Metadata saved:")
        print(f"  - Total duration: {metadata['runtime']['total_duration_seconds']}s")
        print(f"  - Avg case duration: {metadata['performance']['avg_case_duration_seconds']}s")
        print(f"  - Success rate: {metadata['performance']['success_rate'] * 100}%")
