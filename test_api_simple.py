import os
import requests
import json
from dotenv import load_dotenv

load_dotenv()

api_token = os.getenv("HF_API_TOKEN")
if not api_token:
    print("❌ HF_API_TOKEN not found in .env")
    exit(1)
url = "https://router.huggingface.co/hf-inference/models/Qwen/Qwen2.5-7B-Instruct"
headers = {"Authorization": f"Bearer {api_token}"}

print(f"Testing Hugging Face API...")
print(f"Model: Qwen/Qwen2.5-7B-Instruct")
print(f"Token: {api_token[:10]}...{api_token[-5:]}")

try:
    response = requests.post(
        url,
        headers=headers,
        json={"inputs": "Hello, how are you?", "parameters": {"max_new_tokens": 50}},
        timeout=30
    )
    print(f"\n✅ Status Code: {response.status_code}")
    if response.status_code == 200:
        print(f"✅ Response: {json.dumps(response.json(), indent=2)[:500]}")
    else:
        print(f"❌ Error Response: {response.text[:500]}")
except Exception as e:
    print(f"\n❌ Exception: {e}")
    import traceback
    traceback.print_exc()
