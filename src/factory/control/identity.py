"""Per-agent identity and default-deny RBAC permission guard."""

from __future__ import annotations

import fnmatch
from pathlib import Path, PurePosixPath
from typing import Any

import yaml
from pydantic import BaseModel

from factory.control.audit import AuditLogger
from factory.models import AgentRole


class PermissionDeniedError(PermissionError):
    """Raised when an agent attempts an unauthorized action."""


class AgentIdentity(BaseModel):
    model_config = {"frozen": True}

    role: AgentRole
    service_account: str
    allowed_tools: frozenset[str]
    readable_globs: tuple[str, ...]
    writable_globs: tuple[str, ...]
    allowed_git_ops: frozenset[str]
    can_trigger_release: bool = False


def _normalize_rel_path(rel_path: str) -> str:
    raw = rel_path.replace("\\", "/").strip()
    if not raw or raw.startswith("/") or "\x00" in raw:
        raise PermissionDeniedError(f"Invalid or absolute path denied: {rel_path!r}")
    parts = PurePosixPath(raw).parts
    if any(part == ".." for part in parts):
        raise PermissionDeniedError(f"Path traversal denied: {rel_path!r}")
    return str(PurePosixPath(*parts))


def _matches_any(path: str, globs: tuple[str, ...]) -> bool:
    for pattern in globs:
        if fnmatch.fnmatch(path, pattern):
            return True
        # Also support matching directory prefixes like "demo_app/src/**" for direct children
        if pattern.endswith("/**"):
            prefix = pattern[:-3]
            if path == prefix or path.startswith(prefix + "/"):
                return True
    return False


class PermissionGuard:
    """Enforces least-privilege per-agent access and logs every decision."""

    def __init__(
        self,
        identities: dict[AgentRole, AgentIdentity],
        protected_globs: tuple[str, ...],
        audit: AuditLogger | None = None,
    ) -> None:
        self._identities = identities
        self._protected_globs = protected_globs
        self._audit = audit
        self.violations: list[str] = []

    @classmethod
    def from_yaml(cls, path: Path, audit: AuditLogger | None = None) -> PermissionGuard:
        raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        protected = tuple(raw.get("protected_globs", []))
        identities: dict[AgentRole, AgentIdentity] = {}
        for role_name, cfg in raw.get("agents", {}).items():
            identities[role_name] = AgentIdentity(
                role=role_name,
                service_account=str(cfg["service_account"]),
                allowed_tools=frozenset(cfg.get("allowed_tools", [])),
                readable_globs=tuple(cfg.get("readable_globs", [])),
                writable_globs=tuple(cfg.get("writable_globs", [])),
                allowed_git_ops=frozenset(cfg.get("allowed_git_ops", [])),
                can_trigger_release=bool(cfg.get("can_trigger_release", False)),
            )
        return cls(identities=identities, protected_globs=protected, audit=audit)

    def get_identity(self, role: AgentRole) -> AgentIdentity:
        if role not in self._identities:
            raise PermissionDeniedError(f"Unknown agent role: {role!r}")
        return self._identities[role]

    def _log(
        self,
        role: AgentRole,
        action: str,
        allowed: bool,
        target: str,
        reason: str = "",
    ) -> None:
        identity = self._identities.get(role)
        actor = identity.service_account if identity else f"unknown:{role}"
        if not allowed:
            self.violations.append(f"{role}:{action}:{target}:{reason}")
        if self._audit is not None:
            self._audit.record(
                event_type="permission_check",
                actor=actor,
                role=role,
                action=action,
                decision="allow" if allowed else "deny",
                details={"target": target, "reason": reason},
            )

    def authorize_read(self, role: AgentRole, rel_path: str) -> str:
        identity = self.get_identity(role)
        try:
            normalized = _normalize_rel_path(rel_path)
        except PermissionDeniedError as exc:
            self._log(role, "repo.read", False, rel_path, str(exc))
            raise
        if not _matches_any(normalized, identity.readable_globs):
            msg = f"{role} is not permitted to read {normalized}"
            self._log(role, "repo.read", False, normalized, msg)
            raise PermissionDeniedError(msg)
        self._log(role, "repo.read", True, normalized)
        return normalized

    def authorize_write(self, role: AgentRole, rel_path: str) -> str:
        identity = self.get_identity(role)
        try:
            normalized = _normalize_rel_path(rel_path)
        except PermissionDeniedError as exc:
            self._log(role, "repo.write", False, rel_path, str(exc))
            raise
        if _matches_any(normalized, self._protected_globs):
            msg = f"{normalized} is protected and cannot be modified by {role}"
            self._log(role, "repo.write", False, normalized, msg)
            raise PermissionDeniedError(msg)
        if not _matches_any(normalized, identity.writable_globs):
            msg = f"{role} is not permitted to write {normalized}"
            self._log(role, "repo.write", False, normalized, msg)
            raise PermissionDeniedError(msg)
        self._log(role, "repo.write", True, normalized)
        return normalized

    def authorize_tool(self, role: AgentRole, tool: str) -> None:
        identity = self.get_identity(role)
        if tool not in identity.allowed_tools:
            msg = f"{role} is not permitted to use tool {tool}"
            self._log(role, f"tool:{tool}", False, tool, msg)
            raise PermissionDeniedError(msg)
        self._log(role, f"tool:{tool}", True, tool)

    def authorize_git(self, role: AgentRole, op: str) -> None:
        identity = self.get_identity(role)
        if op not in identity.allowed_git_ops:
            msg = f"{role} is not permitted to execute git op {op}"
            self._log(role, f"git:{op}", False, op, msg)
            raise PermissionDeniedError(msg)
        self._log(role, f"git:{op}", True, op)

    def authorize_release(self, role: AgentRole, release_approved: bool) -> None:
        identity = self.get_identity(role)
        if not identity.can_trigger_release:
            msg = f"{role} is not permitted to trigger releases"
            self._log(role, "release.trigger", False, "release", msg)
            raise PermissionDeniedError(msg)
        if not release_approved:
            msg = "Release cannot execute without explicit human release approval"
            self._log(role, "release.trigger", False, "release", msg)
            raise PermissionDeniedError(msg)
        self._log(role, "release.trigger", True, "release")
