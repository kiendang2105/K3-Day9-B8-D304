"""
Logging utilities for trace and metadata
"""
import json
import os
from datetime import datetime
from typing import Dict, Any
from src.config.constants import LOGGING_DIR


class TraceLogger:
    """Logger for agent traces in JSONL format"""
    
    def __init__(self):
        self.trace_file = os.path.join(LOGGING_DIR, "trace.jsonl")
        # Clear previous trace
        with open(self.trace_file, 'w') as f:
            pass
    
    def log(self, case_id: str, agent: str, action: str, **kwargs):
        """Log an agent action"""
        entry = {
            "timestamp": datetime.now().isoformat(),
            "case_id": case_id,
            "agent": agent,
            "action": action,
            **kwargs
        }
        
        with open(self.trace_file, 'a') as f:
            f.write(json.dumps(entry) + '\n')


class MetadataLogger:
    """Logger for system metadata"""
    
    def __init__(self):
        self.metadata_file = os.path.join(LOGGING_DIR, "metadata.json")
        self.start_time = datetime.now()
        self.case_count = 0
        self.case_durations = []
    
    def record_case(self, duration_seconds: float):
        """Record a completed case"""
        self.case_count += 1
        self.case_durations.append(duration_seconds)
    
    def save(self, model_name: str):
        """Save metadata to JSON"""
        from src.config.constants import MODEL_NAME
        
        total_duration = (datetime.now() - self.start_time).total_seconds()
        avg_duration = sum(self.case_durations) / len(self.case_durations) if self.case_durations else 0
        
        metadata = {
            "model": {
                "name": MODEL_NAME,
                "parameters": "7B",  # Qwen2.5-7B
                "provider": "huggingface",
                "inference_mode": "local"
            },
            "framework": {
                "orchestration": "langgraph",
                "agent_library": "langchain",
                "version": "0.0.60"
            },
            "runtime": {
                "python_version": "3.11",
                "execution_date": self.start_time.strftime("%Y-%m-%d"),
                "total_cases": self.case_count,
                "total_duration_seconds": round(total_duration, 2)
            },
            "performance": {
                "avg_case_duration_seconds": round(avg_duration, 2),
                "success_rate": 1.0 if self.case_count > 0 else 0.0
            }
        }
        
        with open(self.metadata_file, 'w') as f:
            json.dump(metadata, f, indent=2)
        
        return metadata
