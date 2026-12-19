"""Release packager: SemVer bump, container build or dry-run manifest, tag, and release notes."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Literal

from factory.control.audit import AuditLogger
from factory.control.identity import PermissionGuard
from factory.control.kill_switch import KillSwitch
from factory.execution.git_ops import GitWorkspaceManager
from factory.models import CIReport, Citation, PlanArtifact, ReleaseArtifact, utc_now_iso

_VERSION_RE = re.compile(r'__version__\s*=\s*"(\d+)\.(\d+)\.(\d+)"')


def bump_semver(current: str, bump: Literal["patch", "minor", "major"]) -> str:
    major, minor, patch = (int(part) for part in current.split("."))
    if bump == "major":
        return f"{major + 1}.0.0"
    if bump == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def read_current_version(init_file: Path) -> str:
    text = init_file.read_text(encoding="utf-8")
    match = _VERSION_RE.search(text)
    if not match:
        return "0.1.0"
    return f"{match.group(1)}.{match.group(2)}.{match.group(3)}"


def update_version_file(init_file: Path, new_version: str) -> str:
    text = init_file.read_text(encoding="utf-8")
    updated, count = _VERSION_RE.subn(f'__version__ = "{new_version}"', text)
    if count == 0:
        raise ValueError(f"Could not locate __version__ in {init_file}")
    init_file.write_text(updated, encoding="utf-8")
    return updated


class ReleaseExecutor:
    """Builds release artifacts only after explicit human release approval."""

    def __init__(
        self,
        git_mgr: GitWorkspaceManager,
        permissions: PermissionGuard,
        *,
        kill_switch: KillSwitch | None = None,
        audit: AuditLogger | None = None,
        image_repo: str = "task-api",
    ) -> None:
        self.git_mgr = git_mgr
        self.permissions = permissions
        self.kill_switch = kill_switch
        self.audit = audit
        self.image_repo = image_repo

    def build_and_release(
        self,
        *,
        plan: PlanArtifact,
        ci_report: CIReport,
        notes_markdown: str,
        citations: list[Citation],
        release_approved: bool,
    ) -> ReleaseArtifact:
        if self.kill_switch is not None:
            self.kill_switch.assert_active("release_executor")
        self.permissions.authorize_release("release_manager", release_approved=release_approved)
        self.permissions.authorize_tool("release_manager", "release.build")

        init_path = self.git_mgr.repo_path / "demo_app" / "src" / "task_api" / "__init__.py"
        current_version = read_current_version(init_path)
        next_version = bump_semver(current_version, plan.semver_bump)
        tag = f"v{next_version}"

        self.permissions.authorize_write("release_manager", "demo_app/src/task_api/__init__.py")
        update_version_file(init_path, next_version)

        rel_notes_path = f"releases/{tag}/RELEASE_NOTES.md"
        self.permissions.authorize_write("release_manager", rel_notes_path)
        full_notes_path = self.git_mgr.repo_path / rel_notes_path
        full_notes_path.parent.mkdir(parents=True, exist_ok=True)
        full_notes_path.write_text(notes_markdown, encoding="utf-8")

        commit_sha = self.git_mgr.commit_all(
            f"chore(release): prepare {tag}",
            role="release_manager",
            paths=["demo_app/src/task_api/__init__.py", rel_notes_path],
        )

        image_ref = f"{self.image_repo}:{tag}"
        dockerfile_path = self.git_mgr.repo_path / "demo_app" / "Dockerfile"
        build_mode: Literal["docker", "dry_run_manifest"] = "dry_run_manifest"
        manifest_payload = {
            "image_ref": image_ref,
            "version": next_version,
            "tag": tag,
            "commit_sha": commit_sha,
            "coverage_percent": ci_report.coverage_percent,
            "dockerfile_present": dockerfile_path.exists(),
            "built_at": utc_now_iso(),
        }

        if shutil.which("docker") and dockerfile_path.exists():
            proc = subprocess.run(
                [
                    "docker",
                    "build",
                    "-t",
                    image_ref,
                    "-f",
                    str(dockerfile_path),
                    str(self.git_mgr.repo_path / "demo_app"),
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=300,
            )
            if proc.returncode == 0:
                build_mode = "docker"
                manifest_payload["docker_build"] = "succeeded"
            else:
                manifest_payload["docker_build_fallback"] = proc.stderr.strip()[:300]

        manifest_json = json.dumps(manifest_payload, sort_keys=True, indent=2)
        digest = "sha256:" + hashlib.sha256(manifest_json.encode("utf-8")).hexdigest()
        manifest_rel = f"releases/{tag}/build_manifest.json"
        self.permissions.authorize_write("release_manager", manifest_rel)
        (self.git_mgr.repo_path / manifest_rel).write_text(manifest_json + "\n", encoding="utf-8")

        self.git_mgr.create_tag(tag, f"Release {tag} ({plan.spec_id})", role="release_manager")

        artifact = ReleaseArtifact(
            version=next_version,
            tag=tag,
            image_ref=image_ref,
            build_mode=build_mode,
            manifest_digest=digest,
            release_notes_path=rel_notes_path,
            notes_markdown=notes_markdown,
            citations=citations,
        )
        if self.audit is not None:
            self.audit.record(
                event_type="release_created",
                actor="svc-factory-release",
                role="release_manager",
                action="release.build",
                decision="pass",
                details={
                    "version": next_version,
                    "tag": tag,
                    "image_ref": image_ref,
                    "build_mode": build_mode,
                    "manifest_digest": digest,
                },
                citations=citations,
            )
        return artifact
