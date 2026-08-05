from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from dispute_agents import (
    MODEL_NAME,
    MODEL_PARAMETER_SIZE,
    POLICY_VERSION,
    CoordinatorAgent,
    DataHub,
)


AGENT_NAMES = [
    "CoordinatorAgent",
    "OrderSellerAgent",
    "PaymentAgent",
    "DeliveryAgent",
    "PolicyAgent",
    "LLMReviewAgent",
    "VerifierAgent",
]


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def write_metadata(
    logging_dir: Path,
    input_count: int,
    output_count: int,
    coordinator: CoordinatorAgent,
) -> None:
    reviewer = coordinator.llm_review_agent
    metadata = {
        "lab": "K3 Day 09 - Multi-Agent E-commerce Dispute Resolution",
        "policy_version": POLICY_VERSION,
        "model": {
            "name": MODEL_NAME,
            "parameter_size": MODEL_PARAMETER_SIZE,
            "under_10b": True,
            "backend_model": "qwen3:8b",
            "role": "independent policy reviewer; deterministic agents own scored fields",
            "review_mode": reviewer.mode,
            "calls_attempted": reviewer.calls_attempted,
            "reviews_completed": reviewer.reviews_completed,
            "invoked_in_latest_run": reviewer.model_invoked,
        },
        "framework": "Python stdlib modular multi-agent pipeline",
        "runtime": "local",
        "input_cases": input_count,
        "output_cases": output_count,
        "agents": AGENT_NAMES,
        "verification": {
            "policy_recomputed_independently": True,
            "financials_recomputed": True,
            "evidence_references_checked": True,
        },
    }
    write_json(logging_dir / "metadata.json", metadata)


def run(root: Path, llm_review_mode: str = "auto") -> None:
    input_dir = root / "input"
    output_dir = root / "output"
    logging_dir = root / "logging"
    output_dir.mkdir(exist_ok=True)
    logging_dir.mkdir(exist_ok=True)

    input_paths = sorted(input_dir.glob("EC_*.json"))
    if not input_paths:
        raise ValueError("no input cases found")

    coordinator = CoordinatorAgent(
        DataHub(root / "data"),
        llm_review_mode=llm_review_mode,
    )
    trace_rows: list[dict[str, Any]] = []
    staged_results: list[tuple[Path, dict[str, Any]]] = []

    for case_path in input_paths:
        result, events = coordinator.run_case(case_path)
        staged_results.append((output_dir / case_path.name, result))
        trace_rows.extend(events)

    # Outputs are written only after all 50 cases pass the verifier.
    for output_path, result in staged_results:
        write_json(output_path, result)

    trace_path = logging_dir / "trace.jsonl"
    trace_path.write_text(
        "".join(
            json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
            for row in trace_rows
        ),
        encoding="utf-8",
    )
    write_metadata(
        logging_dir,
        input_count=len(input_paths),
        output_count=len(staged_results),
        coordinator=coordinator,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate verified EC_POLICY_V1 dispute outputs."
    )
    parser.add_argument(
        "--llm-review",
        choices=("auto", "required", "off"),
        default="auto",
        help=(
            "auto uses local Ollama when available; required fails without it; "
            "off disables model review"
        ),
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    run(Path(__file__).resolve().parents[1], llm_review_mode=args.llm_review)
