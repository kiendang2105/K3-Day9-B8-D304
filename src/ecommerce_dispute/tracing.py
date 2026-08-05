"""Structured JSONL tracing for agent activity and handoffs."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class TraceWriter:
    def __init__(self, path: Path | None) -> None:
        self.path = path

    def reset(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("", encoding="utf-8")

    def emit(
        self,
        *,
        event: str,
        agent: str,
        case_id: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        if self.path is None:
            return
        record: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event": event,
            "agent": agent,
        }
        if case_id is not None:
            record["case_id"] = case_id
        if payload is not None:
            record["payload"] = payload
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")))
            handle.write("\n")

    def handoff(
        self,
        *,
        case_id: str,
        from_agent: str,
        to_agent: str,
        artifact: str,
    ) -> None:
        self.emit(
            event="handoff",
            agent=from_agent,
            case_id=case_id,
            payload={"to_agent": to_agent, "artifact": artifact},
        )

