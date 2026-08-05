#!/usr/bin/env python3
"""
Quick script to check if Hugging Face API key is configured correctly
"""
import os
from dotenv import load_dotenv

load_dotenv()

print("=" * 70)
print("🔑 Hugging Face API Key Checker")
print("=" * 70)
print()

api_key = os.getenv("HF_API_TOKEN")

if not api_key:
    print("❌ HF_API_TOKEN not found!")
    print()
    print("To fix:")
    print("  1. Create .env file: cp .env.example .env")
    print("  2. Get token: https://huggingface.co/settings/tokens")
    print("  3. Add to .env: HF_API_TOKEN=hf_your_token_here")
    print()
elif not api_key.startswith("hf_"):
    print("⚠️  Token format looks incorrect")
    print(f"   Current value: {api_key[:10]}...")
    print()
    print("Expected format: hf_AbCdEf... (starts with 'hf_')")
    print()
else:
    print("✅ HF_API_TOKEN found!")
    print(f"   Token: {api_key[:10]}...{api_key[-5:]}")
    print()
    
    # Try to validate token
    print("Testing token validity...")
    try:
        import requests
        response = requests.get(
            "https://huggingface.co/api/whoami-v2",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=10
        )
        
        if response.status_code == 200:
            user_info = response.json()
            print(f"✅ Token is VALID!")
            print(f"   User: {user_info.get('name', 'Unknown')}")
            print()
        else:
            print(f"❌ Token validation failed (status: {response.status_code})")
            print("   Token might be expired or invalid")
            print()
    except Exception as e:
        print(f"⚠️  Could not validate token: {e}")
        print("   (This is OK if you have network issues)")
        print()

print("=" * 70)
print("Next steps:")
print("  1. If token is valid: python test_single_case.py EC_001")
print("  2. If not: Check SETUP_API_KEY.md for instructions")
print("=" * 70)
