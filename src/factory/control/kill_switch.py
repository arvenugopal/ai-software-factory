"""Emergency kill switch checked before every workflow node, LLM call, and tool execution."""

from __future__ import annotations

import json
import os
from pathlib import Path

from factory.control.audit import AuditLogger
from factory.models import utc_now_iso


class KillSwitchEngagedError(RuntimeError):
    """Raised immediately when the kill switch is engaged."""


class KillSwitch:
    """Supports env-var (`FACTORY_KILL_SWITCH=1`) and persistent file triggers."""

    def __init__(self, switch_file: Path, audit: AuditLogger | None = None) -> None:
        self.switch_file = switch_file
        self._audit = audit

    def is_engaged(self) -> tuple[bool, str | None]:
        env_val = os.environ.get("FACTORY_KILL_SWITCH", "0").strip().lower()
        if env_val in {"1", "true", "yes", "on"}:
            return True, "FACTORY_KILL_SWITCH environment variable is enabled"
        if self.switch_file.exists():
            try:
                payload = json.loads(self.switch_file.read_text(encoding="utf-8"))
                reason = str(payload.get("reason") or "kill switch file present")
            except (json.JSONDecodeError, OSError):
                reason = "kill switch file present"
            return True, reason
        return False, None

    def assert_active(self, component: str) -> None:
        engaged, reason = self.is_engaged()
        if engaged:
            if self._audit is not None:
                self._audit.record(
                    event_type="kill_switch",
                    actor="control-plane",
                    action=f"halt:{component}",
                    decision="halt",
                    details={"reason": reason, "component": component},
                )
            raise KillSwitchEngagedError(f"Kill switch engaged at {component}: {reason}")

    def engage(self, reason: str, actor: str) -> None:
        self.switch_file.parent.mkdir(parents=True, exist_ok=True)
        payload = {"reason": reason, "actor": actor, "timestamp": utc_now_iso()}
        self.switch_file.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        if self._audit is not None:
            self._audit.record(
                event_type="kill_switch",
                actor=actor,
                action="engage",
                decision="halt",
                details=payload,
            )

    def clear(self, actor: str) -> None:
        if self.switch_file.exists():
            self.switch_file.unlink()
        if self._audit is not None:
            self._audit.record(
                event_type="kill_switch",
                actor=actor,
                action="clear",
                decision="allow",
                details={"timestamp": utc_now_iso()},
            )
