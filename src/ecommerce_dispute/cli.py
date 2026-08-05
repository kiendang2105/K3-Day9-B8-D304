"""Run all official cases and write reproducible artifacts."""

from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from .config import (
    MODEL_CALLS_PER_CASE,
    MODEL_NAME,
    MODEL_PROVIDER,
    MODEL_TYPE,
    PARAMETER_SIZE_BASIS,
    PARAMETER_SIZE_BILLION,
    POLICY_VERSION,
)
from .model_client import AgentModelClient, OpenRouterModelClient
from .orchestrator import CoordinatorAgent
from .repository import OlistRepository, load_cases
from .tracing import TraceWriter


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--input-dir", type=Path, default=Path("input"))
    result.add_argument("--data-dir", type=Path, default=Path("data"))
    result.add_argument("--output-dir", type=Path, default=Path("output"))
    result.add_argument(
        "--trace-file", type=Path, default=Path("logging/trace.jsonl")
    )
    result.add_argument(
        "--metadata-file", type=Path, default=Path("logging/metadata.json")
    )
    return result


def main(
    argv: list[str] | None = None,
    model_client: AgentModelClient | None = None,
) -> int:
    args = parser().parse_args(argv)
    started_at = datetime.now(timezone.utc)
    started_clock = time.perf_counter()
    trace = TraceWriter(args.trace_file)
    if model_client is None:
        model_client = OpenRouterModelClient(trace)
    trace.reset()
    trace.emit(
        event="run_started",
        agent="runtime",
        payload={
            "model": MODEL_NAME,
            "model_provider": MODEL_PROVIDER,
            "parameter_size_billion": PARAMETER_SIZE_BILLION,
            "policy_version": POLICY_VERSION,
        },
    )

    cases = load_cases(args.input_dir)
    if any(case.policy_version != POLICY_VERSION for case in cases):
        raise ValueError(f"Every input must use {POLICY_VERSION}")
    repository = OlistRepository(args.data_dir, (case.order_id for case in cases))
    coordinator = CoordinatorAgent(repository, trace, model_client)
    args.output_dir.mkdir(parents=True, exist_ok=True)

    issue_counts: Counter[str] = Counter()
    for case in cases:
        output = coordinator.process(case)
        issue_counts[output["assessment"]["primary_issue"]] += 1
        destination = args.output_dir / f"{case.case_id}.json"
        destination.write_text(
            json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        trace.emit(
            event="output_written",
            agent=coordinator.name,
            case_id=case.case_id,
            payload={"path": destination.as_posix()},
        )

    inference_metadata = model_client.metadata()
    expected_model_calls = len(cases) * MODEL_CALLS_PER_CASE
    if inference_metadata.get("calls") != expected_model_calls:
        raise ValueError(
            f"Expected {expected_model_calls} agent model calls, got "
            f"{inference_metadata.get('calls')}"
        )

    completed_at = datetime.now(timezone.utc)
    duration = round(time.perf_counter() - started_clock, 6)
    trace.emit(
        event="run_completed",
        agent="runtime",
        payload={
            "cases_processed": len(cases),
            "issue_counts": dict(sorted(issue_counts.items())),
            "duration_seconds": duration,
        },
    )
    metadata = {
        "model": {
            "name": MODEL_NAME,
            "type": MODEL_TYPE,
            "provider": MODEL_PROVIDER,
            "parameter_size_billion": PARAMETER_SIZE_BILLION,
            "parameter_size_basis": PARAMETER_SIZE_BASIS,
            "assignment_limit_billion": 10.0,
        },
        "framework": {
            "name": "custom_typed_multi_agent_orchestration",
            "dependencies": "Python standard library only",
        },
        "runtime": {
            "python_version": platform.python_version(),
            "platform": platform.platform(),
            "started_at": started_at.isoformat(),
            "completed_at": completed_at.isoformat(),
            "duration_seconds": duration,
            "cases_processed": len(cases),
        },
        "policy_version": POLICY_VERSION,
        "entrypoint": "python run.py",
        "inference": inference_metadata,
        "issue_counts": dict(sorted(issue_counts.items())),
    }
    args.metadata_file.parent.mkdir(parents=True, exist_ok=True)
    args.metadata_file.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Generated and verified {len(cases)} outputs in {duration:.3f}s")
    for issue, count in sorted(issue_counts.items()):
        print(f"  {issue}: {count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

