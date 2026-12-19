"""Permission-guarded, path-traversal-safe workspace writer."""

from __future__ import annotations

from pathlib import Path

from factory.control.identity import PermissionGuard
from factory.control.kill_switch import KillSwitch
from factory.models import AgentRole, FileEdit


class WorkspaceWriter:
    """Applies structured file edits inside an isolated repo root under RBAC enforcement."""

    def __init__(
        self,
        repo_root: Path,
        permissions: PermissionGuard,
        kill_switch: KillSwitch | None = None,
        max_bytes_per_file: int = 200_000,
    ) -> None:
        self.repo_root = repo_root.resolve()
        self.permissions = permissions
        self.kill_switch = kill_switch
        self.max_bytes_per_file = max_bytes_per_file

    def apply_edits(self, role: AgentRole, edits: list[FileEdit]) -> list[str]:
        written: list[str] = []
        for edit in edits:
            if self.kill_switch is not None:
                self.kill_switch.assert_active(f"workspace_writer:{role}")
            self.permissions.authorize_tool(role, "repo.write")
            rel = self.permissions.authorize_write(role, edit.path)
            encoded = edit.content.encode("utf-8")
            if len(encoded) > self.max_bytes_per_file:
                raise ValueError(
                    f"Edit for {rel} exceeds max file size ({len(encoded)} > "
                    f"{self.max_bytes_per_file})"
                )
            target = (self.repo_root / rel).resolve()
            if not target.is_relative_to(self.repo_root):
                raise PermissionError(f"Resolved path escapes workspace root: {rel}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(encoded)
            written.append(rel)
        return written
