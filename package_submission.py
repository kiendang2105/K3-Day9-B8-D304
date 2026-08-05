"""Create a submission ZIP containing only the 50 verified output JSON files."""

from __future__ import annotations

import argparse
import zipfile
from pathlib import Path

from src.ecommerce_dispute.validate_cli import main as validate_outputs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=Path("input"))
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--output-dir", type=Path, default=Path("output"))
    parser.add_argument("--zip-file", type=Path, default=Path("output.zip"))
    args = parser.parse_args()

    validation_args = [
        "--input-dir",
        str(args.input_dir),
        "--data-dir",
        str(args.data_dir),
        "--output-dir",
        str(args.output_dir),
    ]
    validate_outputs(validation_args)

    expected = [f"EC_{index:03d}.json" for index in range(1, 51)]
    with zipfile.ZipFile(
        args.zip_file, mode="w", compression=zipfile.ZIP_DEFLATED
    ) as archive:
        for name in expected:
            archive.write(args.output_dir / name, arcname=name)

    with zipfile.ZipFile(args.zip_file, mode="r") as archive:
        entries = archive.namelist()
        if entries != expected or archive.testzip() is not None:
            raise ValueError("ZIP integrity or entry list check failed")
    print(f"PASS: {args.zip_file} contains exactly 50 verified JSON files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

