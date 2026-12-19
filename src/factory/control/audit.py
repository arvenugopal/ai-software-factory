"""Append-only SHA-256 hash-chained JSONL audit logger."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from factory.models import AgentRole, AuditEntry, Citation, DecisionOutcome, utc_now_iso

GENESIS_HASH = "0" * 64


def _compute_entry_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


class AuditLogger:
    """Writes tamper-evident audit records chained by SHA-256."""

    def __init__(self, log_path: Path, run_id: str) -> None:
        self.log_path = log_path
        self.run_id = run_id
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._seq = 0
        self._prev_hash = GENESIS_HASH
        self._sync_tail()

    def _sync_tail(self) -> None:
        if not self.log_path.exists():
            return
        lines = [line for line in self.log_path.read_text(encoding="utf-8").splitlines() if line]
        if not lines:
            return
        last = json.loads(lines[-1])
        self._seq = int(last["seq"])
        self._prev_hash = str(last["entry_hash"])

    def record(
        self,
        *,
        event_type: str,
        actor: str,
        action: str,
        decision: DecisionOutcome,
        role: AgentRole | None = None,
        details: dict[str, Any] | None = None,
        citations: list[Citation] | None = None,
    ) -> AuditEntry:
        self._seq += 1
        citation_dicts = [c.model_dump() for c in (citations or [])]
        body: dict[str, Any] = {
            "seq": self._seq,
            "timestamp": utc_now_iso(),
            "run_id": self.run_id,
            "event_type": event_type,
            "actor": actor,
            "role": role,
            "action": action,
            "decision": decision,
            "details": details or {},
            "citations": citation_dicts,
            "prev_hash": self._prev_hash,
        }
        entry_hash = _compute_entry_hash(body)
        entry = AuditEntry(**body, entry_hash=entry_hash)
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(entry.model_dump_json() + "\n")
        self._prev_hash = entry_hash
        return entry

    def read_all(self) -> list[AuditEntry]:
        if not self.log_path.exists():
            return []
        entries: list[AuditEntry] = []
        for line in self.log_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                entries.append(AuditEntry.model_validate_json(line))
        return entries

    @staticmethod
    def verify_chain(log_path: Path) -> tuple[bool, str | None]:
        if not log_path.exists():
            return False, f"Audit log does not exist: {log_path}"
        expected_prev = GENESIS_HASH
        expected_seq = 1
        for line_no, raw in enumerate(
            log_path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            if not raw.strip():
                continue
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                return False, f"Line {line_no}: invalid JSON ({exc})"

            if data.get("seq") != expected_seq:
                return (
                    False,
                    f"Line {line_no}: expected seq {expected_seq}, got {data.get('seq')}",
                )
            if data.get("prev_hash") != expected_prev:
                return False, f"Line {line_no}: prev_hash mismatch"

            stored_hash = data.pop("entry_hash", None)
            recomputed = _compute_entry_hash(data)
            if stored_hash != recomputed:
                return False, f"Line {line_no}: entry_hash mismatch (record tampered)"

            expected_prev = stored_hash
            expected_seq += 1

        return True, None
