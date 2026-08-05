"""Standalone validation command for submission outputs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .agents import DeliveryAgent, OrderSellerAgent, PaymentAgent
from .model_client import ScriptedModelClient
from .config import POLICY_VERSION
from .repository import OlistRepository, load_cases
from .tracing import TraceWriter
from .verifier import VerifierAgent


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--input-dir", type=Path, default=Path("input"))
    result.add_argument("--data-dir", type=Path, default=Path("data"))
    result.add_argument("--output-dir", type=Path, default=Path("output"))
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    cases = load_cases(args.input_dir)
    if any(case.policy_version != POLICY_VERSION for case in cases):
        raise ValueError(f"Every input must use {POLICY_VERSION}")
    expected_names = {f"EC_{index:03d}.json" for index in range(1, 51)}
    actual_names = {path.name for path in args.output_dir.glob("*.json")}
    if actual_names != expected_names:
        raise ValueError(
            "Output directory must contain exactly EC_001.json..EC_050.json; "
            f"missing={sorted(expected_names - actual_names)}, "
            f"extra={sorted(actual_names - expected_names)}"
        )

    repository = OlistRepository(args.data_dir, (case.order_id for case in cases))
    silent_trace = TraceWriter(None)
    validation_model = ScriptedModelClient(silent_trace)
    order_agent = OrderSellerAgent(repository, silent_trace, validation_model)
    payment_agent = PaymentAgent(repository, silent_trace, validation_model)
    delivery_agent = DeliveryAgent(silent_trace, validation_model)

    for case in cases:
        output = json.loads(
            (args.output_dir / f"{case.case_id}.json").read_text(encoding="utf-8")
        )
        order_finding = order_agent.analyze(case)
        payment_finding = payment_agent.analyze(
            case, order_finding["item_total"], order_finding["freight_total"]
        )
        delivery_finding = delivery_agent.analyze(case, order_finding["order"])
        VerifierAgent.validate(
            output, case, order_finding, payment_finding, delivery_finding
        )

    print("PASS: exactly 50 outputs satisfy schema, references, money and policy")
    return 0
