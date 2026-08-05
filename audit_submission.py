"""Run strict README-aligned checks before submitting the repository and ZIP."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import zipfile
from collections import Counter
from pathlib import Path

from src.ecommerce_dispute.config import (
    MODEL_CALLS_PER_CASE,
    MODEL_NAME,
    PARAMETER_SIZE_BILLION,
)
from src.ecommerce_dispute.validate_cli import main as validate_outputs


EXPECTED_CASES = [f"EC_{index:03d}" for index in range(1, 51)]
EXPECTED_JSON = [f"{case_id}.json" for case_id in EXPECTED_CASES]
EXPECTED_MODEL_AGENTS = {
    "coordinator_agent",
    "order_seller_agent",
    "payment_agent",
    "delivery_agent",
    "policy_agent",
    "verifier_agent",
}
SECRET_PATTERNS = (
    re.compile(r"sk-or-v1-[A-Za-z0-9_-]{20,}"),
    re.compile(r"(?:api[_-]?key|authorization)\s*[:=]\s*['\"]?[A-Za-z0-9_.-]{20,}", re.I),
)
PERSONAL_PLACEHOLDERS = ("CẦN ĐIỀN", "5SoCuoiMHV", "HoVaTen")


def _read_json(path: Path) -> dict:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return value


def _audit_zip(zip_path: Path, output_dir: Path) -> None:
    if not zip_path.is_file():
        raise ValueError(f"Missing submission ZIP: {zip_path}")
    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
        if names != EXPECTED_JSON:
            raise ValueError(
                "ZIP must contain exactly EC_001.json..EC_050.json at its root; "
                f"found {len(names)} entries"
            )
        bad_entry = archive.testzip()
        if bad_entry is not None:
            raise ValueError(f"Corrupt ZIP entry: {bad_entry}")
        for name in EXPECTED_JSON:
            if archive.read(name) != (output_dir / name).read_bytes():
                raise ValueError(f"ZIP entry differs from output file: {name}")


def _audit_metadata(path: Path) -> None:
    metadata = _read_json(path)
    model = metadata.get("model", {})
    if model.get("name") != MODEL_NAME:
        raise ValueError("metadata model name does not match source code")
    if model.get("parameter_size_billion") != PARAMETER_SIZE_BILLION:
        raise ValueError("metadata parameter size does not match source code")
    if not 0 < float(model.get("parameter_size_billion", 0)) <= 10:
        raise ValueError("metadata model exceeds the assignment's 10B limit")
    if metadata.get("runtime", {}).get("cases_processed") != 50:
        raise ValueError("metadata must record exactly 50 processed cases")
    inference = metadata.get("inference", {})
    expected_calls = 50 * MODEL_CALLS_PER_CASE
    if inference.get("mode") != "provider_api" or inference.get("calls") != expected_calls:
        raise ValueError("metadata must describe the real provider run and all model calls")
    resolved = inference.get("resolved_models", {})
    if set(resolved) != {MODEL_NAME} or resolved.get(MODEL_NAME) != expected_calls:
        raise ValueError("all resolved model calls must use the declared <=10B model")


def _audit_trace(path: Path) -> None:
    records = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not records or records[0].get("event") != "run_started":
        raise ValueError("trace must start with run_started")
    if records[-1].get("event") != "run_completed":
        raise ValueError("trace must end with run_completed")

    event_cases: dict[str, set[str]] = {}
    for event in ("case_received", "verification_passed", "output_written"):
        event_cases[event] = {
            record.get("case_id") for record in records if record.get("event") == event
        }
        if event_cases[event] != set(EXPECTED_CASES):
            raise ValueError(f"trace {event} coverage is not exactly 50 cases")

    calls = [record for record in records if record.get("event") == "model_inference_completed"]
    expected_calls = 50 * MODEL_CALLS_PER_CASE
    if len(calls) != expected_calls:
        raise ValueError(f"trace must contain {expected_calls} model calls")
    calls_by_agent = Counter(record.get("agent") for record in calls)
    if set(calls_by_agent) != EXPECTED_MODEL_AGENTS or any(
        calls_by_agent[agent] != 50 for agent in EXPECTED_MODEL_AGENTS
    ):
        raise ValueError("every declared agent must have exactly 50 traced model calls")
    if any(
        record.get("payload", {}).get("resolved_model") != MODEL_NAME for record in calls
    ):
        raise ValueError("trace contains a resolved model other than the declared <=10B model")


def _audit_personal_report(root: Path) -> None:
    reports = sorted(root.glob("individual_*.md"))
    if len(reports) != 1:
        raise ValueError("repo root must contain exactly one individual_*.md report")
    report = reports[0]
    text = report.read_text(encoding="utf-8")
    if any(marker in report.name or marker in text for marker in PERSONAL_PLACEHOLDERS):
        raise ValueError("personal report still contains name/MSSV placeholders")
    if not re.fullmatch(r"individual_\d{5}_[A-Za-z0-9_]+\.md", report.name):
        raise ValueError("personal report filename must follow individual_<5 digits>_<HoVaTen>.md")


def _audit_no_tracked_secrets(root: Path) -> None:
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    tracked = [Path(item.decode("utf-8")) for item in result.stdout.split(b"\0") if item]
    if any(path.name == ".env" for path in tracked):
        raise ValueError(".env must not be tracked by Git")
    offenders: list[str] = []
    for relative in tracked:
        path = root / relative
        if not path.is_file() or path.suffix.lower() in {".zip", ".csv"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if any(pattern.search(text) for pattern in SECRET_PATTERNS):
            offenders.append(relative.as_posix())
    if offenders:
        raise ValueError(f"possible secret found in tracked files: {offenders}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args()
    root = args.root.resolve()

    required = [root / "architecture.md", root / "trace.jsonl", root / "metadata.json"]
    missing = [path.name for path in required if not path.is_file()]
    if missing:
        raise ValueError(f"missing required root artifacts: {missing}")

    validate_outputs(
        [
            "--input-dir", str(root / "input"),
            "--data-dir", str(root / "data"),
            "--output-dir", str(root / "output"),
        ]
    )
    _audit_zip(root / "output.zip", root / "output")
    _audit_metadata(root / "metadata.json")
    _audit_trace(root / "trace.jsonl")
    _audit_personal_report(root)
    _audit_no_tracked_secrets(root)
    print("PASS: README hard gates, 50 scored outputs, model limit, audit artifacts and ZIP")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
