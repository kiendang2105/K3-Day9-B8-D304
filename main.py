"""
Main entry point for the multi-agent dispute resolution system
Uses Hugging Face API for LLM-powered policy decisions
"""
import os
import sys
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Check for API key
if not os.getenv("HF_API_TOKEN"):
    print("=" * 70)
    print("❌ ERROR: HF_API_TOKEN not found!")
    print("=" * 70)
    print()
    print("This system requires a Hugging Face API token to use LLM.")
    print()
    print("To get your FREE API token:")
    print("  1. Go to: https://huggingface.co/settings/tokens")
    print("  2. Create a new token (Read access is enough)")
    print("  3. Copy the token")
    print("  4. Create a .env file in the project root:")
    print("     cp .env.example .env")
    print("  5. Add your token:")
    print("     HF_API_TOKEN=hf_your_token_here")
    print()
    print("=" * 70)
    sys.exit(1)

from src.workflow import MultiAgentWorkflow
from src.config.constants import INPUT_DIR


def get_case_ids():
    """Get all case IDs from input directory"""
    case_ids = []
    
    if not os.path.exists(INPUT_DIR):
        print(f"❌ Input directory not found: {INPUT_DIR}")
        return []
    
    for filename in sorted(os.listdir(INPUT_DIR)):
        if filename.endswith('.json') and filename.startswith('EC_'):
            case_id = filename.replace('.json', '')
            case_ids.append(case_id)
    
    return case_ids


def main():
    """Main execution function"""
    print("=" * 70)
    print("🤖 Multi-Agent E-commerce Dispute Resolution System")
    print("=" * 70)
    print()
    print("Model: Qwen/Qwen2.5-7B-Instruct (via Hugging Face API)")
    print("Architecture: 6-agent collaborative system with LLM")
    print()
    
    # Get case IDs
    case_ids = get_case_ids()
    
    if not case_ids:
        print("❌ No input cases found!")
        print()
        print("Expected: input/EC_001.json to input/EC_050.json")
        print()
        return
    
    print(f"📂 Found {len(case_ids)} cases to process")
    print(f"   Range: {case_ids[0]} to {case_ids[-1]}")
    print()
    
    # Confirm
    response = input("▶️  Start processing with LLM? (y/n): ")
    if response.lower() != 'y':
        print("❌ Aborted")
        return
    
    print()
    print("⚠️  Note: LLM processing may take 5-10 seconds per case")
    print("   Total estimated time: 5-10 minutes for 50 cases")
    print()
    
    try:
        # Initialize workflow
        workflow = MultiAgentWorkflow()
        
        # Process all cases
        workflow.process_all_cases(case_ids)
        
        print()
        print("=" * 70)
        print("✅ Processing complete!")
        print("=" * 70)
        print()
        print("📁 Output files written to: output/")
        print("📊 Trace log: logging/trace.jsonl")
        print("📋 Metadata: logging/metadata.json")
        print()
        
    except KeyboardInterrupt:
        print("\n\n⚠️  Interrupted by user")
        sys.exit(1)
    except Exception as e:
        print(f"\n\n❌ Fatal error: {str(e)}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
