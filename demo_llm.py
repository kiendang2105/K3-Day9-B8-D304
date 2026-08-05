#!/usr/bin/env python3
"""
Demo script to show LLM reasoning in action
Tests the LLM client directly
"""
import os
from dotenv import load_dotenv

load_dotenv()

# Check API key
if not os.getenv("HF_API_TOKEN"):
    print("❌ HF_API_TOKEN not found in .env file!")
    print("Run: python check_api_key.py")
    exit(1)

from src.utils.llm_client import HuggingFaceLLM
from src.config.constants import MODEL_NAME

print("=" * 70)
print("🤖 LLM Demo - Hugging Face Inference API")
print("=" * 70)
print()
print(f"Model: {MODEL_NAME}")
print()

# Initialize LLM
print("Initializing LLM client...")
llm = HuggingFaceLLM(model_name=MODEL_NAME)
print("✅ LLM client ready")
print()

# Test prompt
prompt = """You are an e-commerce dispute resolution expert.

**Case:**
- Order Status: delivered
- Payment: R$ 115.00 (paid)
- Delivery: 5 days late
- Seller handoff: 2 days after deadline
- Freight: R$ 15.00

**Question:** Who is responsible and what refund should be given?

**Answer in JSON format:**
{
  "responsible": "seller",
  "reason": "...",
  "refund": 15.00
}"""

print("🎯 Test Prompt:")
print("-" * 70)
print(prompt)
print("-" * 70)
print()

print("🤖 Calling LLM...")
print("   (First time may take 20-30 seconds for model loading)")
print()

try:
    response = llm.generate(
        prompt=prompt,
        max_new_tokens=300,
        temperature=0.1
    )
    
    print("✅ LLM Response:")
    print("-" * 70)
    print(response)
    print("-" * 70)
    print()
    
    # Try to parse JSON
    parsed = llm.parse_json_response(response)
    if parsed:
        print("✅ Parsed JSON:")
        import json
        print(json.dumps(parsed, indent=2))
        print()
    else:
        print("⚠️  Could not parse JSON from response")
        print()
    
    print("=" * 70)
    print("🎉 LLM is working correctly!")
    print("=" * 70)
    print()
    print("Next: Run the full system with:")
    print("  python test_single_case.py EC_001")
    print()
    
except Exception as e:
    print(f"❌ Error: {e}")
    print()
    print("Troubleshooting:")
    print("  1. Check API key: python check_api_key.py")
    print("  2. Check internet connection")
    print("  3. Wait a bit and try again (model might be loading)")
    print()
