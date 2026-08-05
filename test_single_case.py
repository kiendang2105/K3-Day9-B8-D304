"""
Test script for running a single case with LLM
Useful for debugging and development
"""
import json
import sys
import os
from dotenv import load_dotenv

load_dotenv()

# Check for API key
if not os.getenv("HF_API_TOKEN"):
    print("❌ ERROR: HF_API_TOKEN not found in .env file!")
    print("Please add your Hugging Face API token to .env")
    print("Get it from: https://huggingface.co/settings/tokens")
    sys.exit(1)

from src.workflow import MultiAgentWorkflow


def main():
    if len(sys.argv) < 2:
        print("Usage: python test_single_case.py EC_001")
        print("       python test_single_case.py EC_001 --show-state")
        sys.exit(1)
    
    case_id = sys.argv[1]
    show_state = "--show-state" in sys.argv
    
    print(f"🧪 Testing single case: {case_id}")
    print(f"🤖 Using LLM: Qwen/Qwen2.5-7B-Instruct via Hugging Face API")
    print()
    
    try:
        # Initialize workflow
        workflow = MultiAgentWorkflow()
        
        # Process case
        print(f"Processing {case_id}...")
        state = workflow.process_case(case_id)
        
        print(f"\n{'='*70}")
        print(f"Results for {case_id}")
        print(f"{'='*70}\n")
        
        if state.output:
            output = state.output
            print(f"✅ Primary Issue: {output.assessment.primary_issue}")
            print(f"   Case Status: {output.assessment.case_status}")
            print(f"   Confidence: {output.assessment.confidence:.2f}")
            print(f"\n💰 Financial:")
            print(f"   Item Total: R$ {output.financial_resolution.item_total_brl:.2f}")
            print(f"   Freight Total: R$ {output.financial_resolution.freight_total_brl:.2f}")
            print(f"   Payment Total: R$ {output.financial_resolution.payment_total_brl:.2f}")
            print(f"   Recommended Refund: R$ {output.financial_resolution.recommended_refund_brl:.2f}")
            print(f"\n🎯 Actions:")
            for action in output.resolution_actions:
                print(f"   - {action}")
            print(f"\n👥 Responsible Parties:")
            for party in output.root_cause_analysis.responsible_parties:
                print(f"   - {party.party_type}: {party.party_id}")
            print(f"\n📋 Evidence IDs ({len(output.evidence_ids)}):")
            for eid in output.evidence_ids[:5]:
                print(f"   - {eid}")
            if len(output.evidence_ids) > 5:
                print(f"   ... and {len(output.evidence_ids) - 5} more")
        
        if state.errors:
            print(f"\n⚠️  Errors:")
            for error in state.errors:
                print(f"   - {error}")
        
        if show_state:
            print(f"\n{'='*70}")
            print("Full State (debug)")
            print(f"{'='*70}\n")
            print(json.dumps(state.dict(), indent=2, default=str))
        
        # Show output file
        output_file = f"output/{case_id}.json"
        print(f"\n📁 Output written to: {output_file}")
        
    except Exception as e:
        print(f"\n❌ Error: {str(e)}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
