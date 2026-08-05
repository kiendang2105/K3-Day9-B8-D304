from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.ecommerce_dispute.cli import main as run_main
from src.ecommerce_dispute.model_client import ScriptedModelClient
from src.ecommerce_dispute.repository import load_cases
from src.ecommerce_dispute.tracing import TraceWriter
from src.ecommerce_dispute.validate_cli import main as validate_main


ROOT = Path(__file__).resolve().parents[1]


class PipelineTests(unittest.TestCase):
    def test_official_input_contract(self) -> None:
        cases = load_cases(ROOT / "input")
        self.assertEqual(50, len(cases))
        self.assertEqual(50, len({case.order_id for case in cases}))

    def test_end_to_end_generation_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            output = temp / "output"
            trace = temp / "trace.jsonl"
            metadata = temp / "metadata.json"
            common = [
                "--input-dir",
                str(ROOT / "input"),
                "--data-dir",
                str(ROOT / "data"),
                "--output-dir",
                str(output),
            ]
            scripted_model = ScriptedModelClient(TraceWriter(trace))
            self.assertEqual(
                0,
                run_main(
                    common
                    + ["--trace-file", str(trace), "--metadata-file", str(metadata)],
                    model_client=scripted_model,
                ),
            )
            self.assertEqual(0, validate_main(common))
            self.assertEqual(50, len(list(output.glob("EC_*.json"))))
            self.assertEqual(50, json.loads(metadata.read_text())["runtime"]["cases_processed"])
            trace_records = [json.loads(line) for line in trace.read_text().splitlines()]
            self.assertEqual("run_started", trace_records[0]["event"])
            self.assertEqual("run_completed", trace_records[-1]["event"])
            verified_cases = {
                record["case_id"]
                for record in trace_records
                if record["event"] == "verification_passed"
            }
            self.assertEqual(50, len(verified_cases))
            model_calls = [
                record
                for record in trace_records
                if record["event"] == "model_inference_completed"
            ]
            self.assertEqual(300, len(model_calls))
            agents_using_models = {record["agent"] for record in model_calls}
            self.assertEqual(
                {
                    "coordinator_agent",
                    "order_seller_agent",
                    "payment_agent",
                    "delivery_agent",
                    "policy_agent",
                    "verifier_agent",
                },
                agents_using_models,
            )

            tampered_path = output / "EC_001.json"
            tampered = json.loads(tampered_path.read_text(encoding="utf-8"))
            tampered["assessment"]["primary_issue"] = "late_delivery_logistics"
            tampered_path.write_text(json.dumps(tampered), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "violates EC_POLICY_V1 priority"):
                validate_main(common)

            tampered["assessment"]["primary_issue"] = "late_delivery_seller"
            tampered["evidence_ids"].append("policy:DELIVERY_WITHIN_ESTIMATE")
            tampered_path.write_text(json.dumps(tampered), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "invalid evidence IDs"):
                validate_main(common)

            tampered["evidence_ids"].pop()
            tampered["assessment"]["explanation"] = "unexpected field"
            tampered_path.write_text(json.dumps(tampered), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "keys do not exactly match"):
                validate_main(common)


if __name__ == "__main__":
    unittest.main()
