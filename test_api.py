import os
import requests
from dotenv import load_dotenv

load_dotenv()

api_token = os.getenv("HF_API_TOKEN")
print(f"API Token: {api_token[:10]}...{api_token[-5:]}")

# Test with simple endpoint
url = "https://router.huggingface.co/hf-inference/models/Qwen/Qwen2.5-7B-Instruct"
headers = {"Authorization": f"Bearer {api_token}"}

print(f"\nTesting URL: {url}")
print(f"Headers: Authorization: Bearer {api_token[:10]}...")

try:
    response = requests.post(
        url,
        headers=headers,
        json={"inputs": "Hello, how are you?"},
        timeout=30
    )
    print(f"\nStatus Code: {response.status_code}")
    print(f"Response: {response.text[:200]}")
except Exception as e:
    print(f"\n❌ Error: {e}")
    import traceback
    traceback.print_exc()
