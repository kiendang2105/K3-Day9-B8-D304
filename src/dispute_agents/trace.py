from __future__ import annotations

from typing import Any


class Trace:
    def __init__(self, case_id: str) -> None:
        self.case_id = case_id
        self.events: list[dict[str, Any]] = []

    def add(
        self,
        agent: str,
        action: str,
        output: dict[str, Any],
        handoff_from: str | None = None,
    ) -> None:
        event: dict[str, Any] = {
            "case_id": self.case_id,
            "sequence": len(self.events) + 1,
            "agent": agent,
            "action": action,
            "status": "completed",
            "output": output,
        }
        if handoff_from:
            event["handoff_from"] = handoff_from
        self.events.append(event)
