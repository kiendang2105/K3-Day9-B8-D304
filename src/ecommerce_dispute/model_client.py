"""Model gateway used by every agent.

Production runs call an 8B Llama model through OpenRouter. Tests use the scripted
client, which has the same contract but never accesses the network.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

from .config import (
    MODEL_API_KEY_ENV,
    MODEL_API_URL,
    MODEL_MAX_OUTPUT_TOKENS,
    MODEL_NAME,
    MODEL_PROVIDER,
    MODEL_TIMEOUT_SECONDS,
    PARAMETER_SIZE_BASIS,
    PARAMETER_SIZE_BILLION,
)
from .tracing import TraceWriter


TASK_INSTRUCTIONS = {
    "route_case": (
        "Return {\"route\":[\"order_seller_agent\",\"payment_agent\","
        "\"delivery_agent\",\"policy_agent\",\"verifier_agent\"]}."
    ),
    "assess_order_seller": (
        "Review the order status, item seller IDs and carrier handoff versus each "
        "shipping limit. Return JSON with keys summary and reviewed=true."
    ),
    "assess_payment": (
        "Review payment row count, payment total, item plus freight total and the "
        "0.10 BRL tolerance. Return JSON with keys summary and reviewed=true."
    ),
    "assess_delivery": (
        "Review delivered and estimated timestamps. Return JSON with keys summary "
        "and reviewed=true. Never invent a missing timestamp."
    ),
    "apply_policy": (
        "Apply the supplied EC_POLICY_V1 facts in this exact priority and copy "
        "exactly one allowed_primary_issues value: canceled_order_paid, "
        "unavailable_order_paid, late_delivery_seller, late_delivery_logistics, "
        "valid_split_payment, unsupported_late_claim. Return only "
        "{\"primary_issue\":\"<exact enum>\",\"summary\":\"<short reason>\"}."
    ),
    "verify_resolution": (
        "Independently review the candidate after deterministic schema, reference, "
        "financial and policy checks passed. Return only {\"approved\":true,"
        "\"summary\":\"<short reason>\"}."
    ),
}


def _json_default(value: Any):
    if isinstance(value, Decimal):
        return float(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    raise TypeError(f"Cannot JSON encode {type(value).__name__}")


def load_env_file(path: Path) -> None:
    """Load simple KEY=VALUE entries without overriding process environment."""
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


class AgentModelClient(Protocol):
    def complete(
        self,
        *,
        agent: str,
        case_id: str,
        task: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]: ...

    def metadata(self) -> dict[str, Any]: ...


@dataclass
class Usage:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class OpenRouterModelClient:
    """Minimal OpenAI-compatible client with JSON responses and safe tracing."""

    def __init__(self, trace: TraceWriter, env_file: Path = Path(".env")) -> None:
        load_env_file(env_file)
        self.api_key = os.environ.get(MODEL_API_KEY_ENV, "").strip()
        if not self.api_key:
            raise ValueError(
                f"Missing {MODEL_API_KEY_ENV}. Copy .env.example to .env and add "
                "your OpenRouter API key; never commit .env."
            )
        self.trace = trace
        self.usage = Usage()
        self.providers: Counter[str] = Counter()
        self.resolved_models: Counter[str] = Counter()

    @staticmethod
    def _parse_content(content: str) -> dict[str, Any]:
        text = content.strip()
        if text.startswith("```"):
            lines = text.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            text = "\n".join(lines).strip()
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end < start:
            raise ValueError("Model response does not contain a JSON object")
        parsed = json.loads(text[start : end + 1])
        if not isinstance(parsed, dict):
            raise ValueError("Model response must be a JSON object")
        return parsed

    def complete(
        self,
        *,
        agent: str,
        case_id: str,
        task: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        if task not in TASK_INSTRUCTIONS:
            raise ValueError(f"Unknown model task: {task}")
        user_message = json.dumps(
            {
                "task": task,
                "instruction": TASK_INSTRUCTIONS[task],
                "data": payload,
            },
            ensure_ascii=False,
            separators=(",", ":"),
            default=_json_default,
        )
        body = json.dumps(
            {
                "model": MODEL_NAME,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            f"You are {agent} in an audited e-commerce dispute "
                            "pipeline. Use only supplied facts. Reply with one JSON "
                            "object and no markdown."
                        ),
                    },
                    {"role": "user", "content": user_message},
                ],
                "temperature": 0,
                "max_tokens": MODEL_MAX_OUTPUT_TOKENS,
                "response_format": {"type": "json_object"},
            },
            ensure_ascii=False,
        ).encode("utf-8")
        request = urllib.request.Request(
            MODEL_API_URL,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "X-Title": "K3 Multi-Agent E-commerce Dispute Resolution",
            },
        )

        response_data: dict[str, Any] | None = None
        started = time.perf_counter()
        for attempt in range(1, 4):
            try:
                with urllib.request.urlopen(
                    request, timeout=MODEL_TIMEOUT_SECONDS
                ) as response:
                    response_data = json.loads(response.read().decode("utf-8"))
                break
            except urllib.error.HTTPError as exc:
                retryable = exc.code == 429 or 500 <= exc.code < 600
                detail = exc.read().decode("utf-8", errors="replace")[:300]
                if not retryable or attempt == 3:
                    raise RuntimeError(
                        f"OpenRouter HTTP {exc.code} for {agent}/{case_id}: {detail}"
                    ) from exc
                self.trace.emit(
                    event="model_inference_retry",
                    agent=agent,
                    case_id=case_id,
                    payload={"task": task, "attempt": attempt, "status": exc.code},
                )
                time.sleep(attempt)
            except urllib.error.URLError as exc:
                if attempt == 3:
                    raise RuntimeError(
                        f"OpenRouter network error for {agent}/{case_id}: {exc.reason}"
                    ) from exc
                self.trace.emit(
                    event="model_inference_retry",
                    agent=agent,
                    case_id=case_id,
                    payload={"task": task, "attempt": attempt, "status": "network"},
                )
                time.sleep(attempt)

        if response_data is None:
            raise RuntimeError("Model request ended without a response")
        try:
            choice = response_data["choices"][0]
            content = choice["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ValueError("OpenRouter response is missing assistant content") from exc
        result = self._parse_content(content)
        latency = round(time.perf_counter() - started, 6)
        usage = response_data.get("usage", {})
        prompt_tokens = int(usage.get("prompt_tokens", 0) or 0)
        completion_tokens = int(usage.get("completion_tokens", 0) or 0)
        total_tokens = int(
            usage.get("total_tokens", prompt_tokens + completion_tokens) or 0
        )
        self.usage.calls += 1
        self.usage.prompt_tokens += prompt_tokens
        self.usage.completion_tokens += completion_tokens
        self.usage.total_tokens += total_tokens
        provider = str(response_data.get("provider") or MODEL_PROVIDER)
        resolved_model = str(response_data.get("model") or MODEL_NAME)
        self.providers[provider] += 1
        self.resolved_models[resolved_model] += 1
        self.trace.emit(
            event="model_inference_completed",
            agent=agent,
            case_id=case_id,
            payload={
                "task": task,
                "request_id": response_data.get("id"),
                "configured_model": MODEL_NAME,
                "resolved_model": resolved_model,
                "provider": provider,
                "parameter_size_billion": PARAMETER_SIZE_BILLION,
                "parameter_size_basis": PARAMETER_SIZE_BASIS,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
                "latency_seconds": latency,
                "response_sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
            },
        )
        return result

    def metadata(self) -> dict[str, Any]:
        return {
            "mode": "provider_api",
                "api_url": MODEL_API_URL,
            "api_key_environment_variable": MODEL_API_KEY_ENV,
            "calls": self.usage.calls,
            "prompt_tokens": self.usage.prompt_tokens,
            "completion_tokens": self.usage.completion_tokens,
            "total_tokens": self.usage.total_tokens,
            "providers": dict(self.providers),
            "resolved_models": dict(self.resolved_models),
        }


class ScriptedModelClient:
    """Deterministic model-contract double used only by automated tests."""

    def __init__(self, trace: TraceWriter) -> None:
        self.trace = trace
        self.calls = 0

    @staticmethod
    def _policy_issue(payload: dict[str, Any]) -> str:
        if payload["order_status"] == "canceled" and payload["paid"]:
            return "canceled_order_paid"
        if payload["order_status"] == "unavailable" and payload["paid"]:
            return "unavailable_order_paid"
        if payload["is_late"] and payload["violating_seller_ids"]:
            return "late_delivery_seller"
        if payload["is_late"]:
            return "late_delivery_logistics"
        if payload["is_split"] and payload["is_reconciled"]:
            return "valid_split_payment"
        return "unsupported_late_claim"

    def complete(
        self,
        *,
        agent: str,
        case_id: str,
        task: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        if task == "route_case":
            result = {
                "route": [
                    "order_seller_agent",
                    "payment_agent",
                    "delivery_agent",
                    "policy_agent",
                    "verifier_agent",
                ]
            }
        elif task == "apply_policy":
            result = {
                "primary_issue": self._policy_issue(payload),
                "summary": "Scripted policy agreement",
            }
        elif task == "verify_resolution":
            result = {"approved": True, "summary": "Scripted verification"}
        else:
            result = {"reviewed": True, "summary": "Scripted domain review"}
        self.calls += 1
        self.trace.emit(
            event="model_inference_completed",
            agent=agent,
            case_id=case_id,
            payload={
                "task": task,
                "request_id": f"test-{self.calls}",
                "configured_model": MODEL_NAME,
                "resolved_model": MODEL_NAME,
                "provider": "scripted_test_double",
                "parameter_size_billion": PARAMETER_SIZE_BILLION,
                "parameter_size_basis": PARAMETER_SIZE_BASIS,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "latency_seconds": 0.0,
                "response_sha256": hashlib.sha256(
                    json.dumps(result, sort_keys=True).encode("utf-8")
                ).hexdigest(),
            },
        )
        return result

    def metadata(self) -> dict[str, Any]:
        return {"mode": "scripted_test_double", "calls": self.calls}
