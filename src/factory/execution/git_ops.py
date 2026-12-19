"""Isolated Git workspace and branch manager with permission checks."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from factory.control.audit import AuditLogger
from factory.control.identity import PermissionGuard
from factory.control.kill_switch import KillSwitch
from factory.models import AgentRole


class GitCommandError(RuntimeError):
    """Raised when a Git command fails."""


class GitWorkspaceManager:
    """Manages an isolated git repo copy so factory runs never mutate main directly."""

    def __init__(
        self,
        repo_path: Path,
        *,
        author_name: str = "Venugopal A.R.",
        author_email: str = "venugopal.ar@gmail.com",
        permissions: PermissionGuard | None = None,
        kill_switch: KillSwitch | None = None,
        audit: AuditLogger | None = None,
    ) -> None:
        self.repo_path = repo_path.resolve()
        self.author_name = author_name
        self.author_email = author_email
        self.permissions = permissions
        self.kill_switch = kill_switch
        self.audit = audit

    @classmethod
    def prepare_isolated_repo(
        cls,
        source_repo_root: Path,
        destination: Path,
        *,
        author_name: str = "Venugopal A.R.",
        author_email: str = "venugopal.ar@gmail.com",
        permissions: PermissionGuard | None = None,
        kill_switch: KillSwitch | None = None,
        audit: AuditLogger | None = None,
    ) -> GitWorkspaceManager:
        if destination.exists():
            shutil.rmtree(destination)
        destination.mkdir(parents=True, exist_ok=True)
        for rel in ("demo_app", "specs", "docs/adrs", "catalogue", "policies"):
            src = source_repo_root / rel
            if src.exists():
                dst = destination / rel
                shutil.copytree(
                    src,
                    dst,
                    ignore=shutil.ignore_patterns(
                        "__pycache__", ".pytest_cache", ".ruff_cache", "*.pyc"
                    ),
                )
        mgr = cls(
            destination,
            author_name=author_name,
            author_email=author_email,
            permissions=permissions,
            kill_switch=kill_switch,
            audit=audit,
        )
        mgr._raw_git("init", "-b", "main")
        mgr._raw_git("config", "user.name", author_name)
        mgr._raw_git("config", "user.email", author_email)
        mgr._raw_git("add", ".")
        mgr._raw_git("commit", "-m", "chore: initial baseline snapshot")
        return mgr

    def _raw_git(self, *args: str) -> str:
        proc = subprocess.run(
            ["git", *args],
            cwd=self.repo_path,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        if proc.returncode != 0:
            raise GitCommandError(
                f"git {' '.join(args)} failed (rc={proc.returncode}): {proc.stderr.strip()}"
            )
        return proc.stdout.strip()

    def _run_checked(self, role: AgentRole, op: str, *args: str) -> str:
        if self.kill_switch is not None:
            self.kill_switch.assert_active(f"git:{op}")
        if self.permissions is not None:
            self.permissions.authorize_tool(role, "git.exec")
            self.permissions.authorize_git(role, op)
        output = self._raw_git(*args)
        if self.audit is not None:
            self.audit.record(
                event_type="git_exec",
                actor=f"svc-factory-{role}",
                role=role,
                action=f"git.{op}",
                decision="allow",
                details={"args": list(args)},
            )
        return output

    def create_branch(self, branch_name: str, role: AgentRole = "coder") -> str:
        self._run_checked(role, "branch", "checkout", "-b", branch_name)
        return branch_name

    def current_branch(self) -> str:
        return self._raw_git("rev-parse", "--abbrev-ref", "HEAD")

    def diff(self, base_ref: str = "main") -> str:
        return self._raw_git("diff", base_ref)

    def commit_all(self, message: str, role: AgentRole, paths: list[str] | None = None) -> str:
        # Ensure author identity is enforced and no AI trailers exist.
        if "co-authored-by" in message.lower() or "generated with" in message.lower():
            raise ValueError("Commit message must not contain AI co-author or generator lines")
        target_args = paths if paths else ["."]
        self._run_checked(role, "add", "add", *target_args)
        staged = subprocess.run(
            ["git", "diff", "--cached", "--quiet"],
            cwd=self.repo_path,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        if staged.returncode == 0:
            return self._raw_git("rev-parse", "HEAD")
        self._run_checked(
            role,
            "commit",
            "commit",
            f"--author={self.author_name} <{self.author_email}>",
            "-m",
            message,
        )
        return self._raw_git("rev-parse", "HEAD")

    def merge_to_main(self, branch_name: str, commit_message: str) -> str:
        if self.kill_switch is not None:
            self.kill_switch.assert_active("git:merge")
        self._raw_git("checkout", "main")
        self._raw_git("merge", "--no-ff", branch_name, "-m", commit_message)
        return self._raw_git("rev-parse", "HEAD")

    def create_tag(self, tag: str, message: str, role: AgentRole = "release_manager") -> str:
        self._run_checked(role, "tag", "tag", "-a", tag, "-m", message)
        return tag

    def list_tags(self) -> list[str]:
        out = self._raw_git("tag", "--sort=-v:refname")
        return [line.strip() for line in out.splitlines() if line.strip()]

    def git_log_oneline(self, limit: int = 10) -> str:
        return self._raw_git("log", f"-n{limit}", "--oneline")
