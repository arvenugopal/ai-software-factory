"""Runtime configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

FactoryMode = Literal["local", "real"]


@dataclass(frozen=True)
class FactorySettings:
    """Immutable settings for a factory run."""

    repo_root: Path
    workspace_root: Path
    mode: FactoryMode
    llm_provider: str
    llm_model: str
    baseline_coverage: float
    max_iterations: int
    kill_switch_env: bool
    policies_dir: Path
    target_repo_dir: Path
    specs_dir: Path
    adrs_dir: Path
    catalogue_path: Path
    author_name: str = "Venugopal A.R."
    author_email: str = "venugopal.ar@gmail.com"
    enable_dep_audit: bool = True

    @property
    def kill_switch_file(self) -> Path:
        return self.workspace_root / "KILL_SWITCH"

    @property
    def audit_dir(self) -> Path:
        return self.workspace_root / "audit"

    @property
    def state_dir(self) -> Path:
        return self.workspace_root / "state"

    @property
    def runs_dir(self) -> Path:
        return self.workspace_root / "runs"

    @property
    def index_cache_path(self) -> Path:
        return self.workspace_root / "context_index.json"

    @classmethod
    def from_env(
        cls,
        repo_root: Path | None = None,
        *,
        mode: FactoryMode | None = None,
        workspace_root: Path | None = None,
    ) -> FactorySettings:
        root = (repo_root or Path.cwd()).resolve()
        ws_env = os.environ.get("FACTORY_WORKSPACE_ROOT", ".factory")
        ws = (workspace_root or (root / ws_env)).resolve()
        raw_mode = (mode or os.environ.get("FACTORY_MODE", "local")).strip().lower()
        resolved_mode: FactoryMode = "real" if raw_mode == "real" else "local"
        kill_raw = os.environ.get("FACTORY_KILL_SWITCH", "0").strip().lower()
        kill_on = kill_raw in {"1", "true", "yes", "on"}
        dep_audit_raw = os.environ.get("FACTORY_ENABLE_DEP_AUDIT", "1").strip().lower()
        return cls(
            repo_root=root,
            workspace_root=ws,
            mode=resolved_mode,
            llm_provider=os.environ.get("FACTORY_LLM_PROVIDER", "anthropic").strip().lower(),
            llm_model=os.environ.get("FACTORY_LLM_MODEL", "mock-factory-v1"),
            baseline_coverage=float(os.environ.get("FACTORY_BASELINE_COVERAGE", "90.0")),
            max_iterations=int(os.environ.get("FACTORY_MAX_ITERATIONS", "2")),
            kill_switch_env=kill_on,
            policies_dir=root / "policies",
            target_repo_dir=root / "demo_app",
            specs_dir=root / "specs",
            adrs_dir=root / "docs" / "adrs",
            catalogue_path=root / "catalogue" / "services.yaml",
            enable_dep_audit=dep_audit_raw not in {"0", "false", "no", "off"},
        )
