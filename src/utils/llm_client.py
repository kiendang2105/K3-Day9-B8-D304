"""
LLM Client using Hugging Face Inference API
"""
import os
import json
from typing import Optional, Dict, Any, List
from dotenv import load_dotenv
from huggingface_hub import InferenceClient

load_dotenv()


class HuggingFaceLLM:
    """Client for Hugging Face Inference API using huggingface_hub with token rotation"""
    
    def __init__(self, model_name: str):
        self.model_name = model_name
        raw_tokens = os.getenv("HF_API_TOKEN", "")
        self.api_tokens = [t.strip() for t in raw_tokens.replace(";", ",").split(",") if t.strip()]
        
        if not self.api_tokens:
            raise ValueError(
                "HF_API_TOKEN not found in environment. "
                "Please set it in .env file. "
                "Get your free token at: https://huggingface.co/settings/tokens"
            )
        
        self.current_token_idx = 0
        self._init_client()
    
    def _init_client(self):
        token = self.api_tokens[self.current_token_idx]
        self.client = InferenceClient(api_key=token)
    
    def rotate_token(self):
        if len(self.api_tokens) > 1:
            self.current_token_idx = (self.current_token_idx + 1) % len(self.api_tokens)
            print(f"  🔄 Switching to HuggingFace API Token #{self.current_token_idx + 1}")
            self._init_client()
    
    def generate(
        self, 
        prompt: str, 
        max_new_tokens: int = 512,
        temperature: float = 0.1,
        top_p: float = 0.9,
        return_full_text: bool = False
    ) -> str:
        """
        Generate text using Hugging Face Inference API
        """
        try:
            res = self.client.text_generation(
                prompt=prompt,
                model=self.model_name,
                max_new_tokens=max_new_tokens,
                temperature=temperature,
                top_p=top_p,
                return_full_text=return_full_text
            )
            return res
        except Exception as e:
            try:
                res = self.client.chat.completions.create(
                    model=self.model_name,
                    messages=[{"role": "user", "content": prompt}],
                    max_tokens=max_new_tokens,
                    temperature=temperature
                )
                return res.choices[0].message.content or ""
            except Exception as e2:
                print(f"  ❌ LLM API Error: {e2}")
                raise e2
    
    def chat(
        self,
        messages: List[Dict[str, str]],
        max_new_tokens: int = 512,
        temperature: float = 0.1
    ) -> str:
        """
        Chat completion using HuggingFace InferenceClient with persistent while loop retry
        """
        import time
        attempt = 0
        while True:
            attempt += 1
            try:
                res = self.client.chat.completions.create(
                    model=self.model_name,
                    messages=messages,
                    max_tokens=max_new_tokens,
                    temperature=temperature
                )
                return res.choices[0].message.content or ""
            except Exception as e:
                if len(self.api_tokens) > 1:
                    self.rotate_token()
                print(f"  ⏳ Hugging Face API call attempt #{attempt} failed: {e}. Retrying in 5 seconds...")
                time.sleep(5)
    
    def parse_json_response(self, text: str) -> Optional[Dict[str, Any]]:
        """Extract JSON from LLM response"""
        try:
            start = text.find('{')
            end = text.rfind('}') + 1
            
            if start != -1 and end > start:
                json_str = text[start:end]
                return json.loads(json_str)
            
            return None
        except json.JSONDecodeError:
            return None

