"""Dependency container wiring Context, Control, Execution, and LLM layers for a run."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from factory.config import FactorySettings
from factory.context import ContextService
from factory.control import (
    AuditLogger,
    BudgetTracker,
    KillSwitch,
    PermissionGuard,
    PolicyEngine,
)
from factory.execution import (
    CIRunner,
    GitWorkspaceManager,
    ReleaseExecutor,
    WorkspaceWriter,
)
from factory.llm import FaultInjection, LLMClient, MockLLMClient, RealLLMClient


@dataclass
class FactoryRuntime:
    run_id: str
    settings: FactorySettings
    audit: AuditLogger
    permissions: PermissionGuard
    budget: BudgetTracker
    kill_switch: KillSwitch
    policy: PolicyEngine
    context: ContextService
    llm: LLMClient
    git_mgr: GitWorkspaceManager
    writer: WorkspaceWriter
    ci_runner: CIRunner
    release_exec: ReleaseExecutor

    @property
    def checkpoint_db_path(self) -> Path:
        self.settings.state_dir.mkdir(parents=True, exist_ok=True)
        return self.settings.state_dir / f"{self.run_id}.sqlite"

    @classmethod
    def create(
        cls,
        *,
        run_id: str,
        settings: FactorySettings,
        faults: FaultInjection | None = None,
        llm_client: LLMClient | None = None,
        run_max_tokens_override: int | None = None,
        run_max_cost_override: float | None = None,
        reuse_existing_workspace: bool = False,
    ) -> FactoryRuntime:
        audit_path = settings.audit_dir / f"{run_id}.jsonl"
        audit = AuditLogger(log_path=audit_path, run_id=run_id)
        permissions = PermissionGuard.from_yaml(
            settings.policies_dir / "permissions.yaml", audit=audit
        )
        budget = BudgetTracker.from_yaml(
            settings.policies_dir / "budgets.yaml",
            audit=audit,
            run_max_tokens_override=run_max_tokens_override,
            run_max_cost_override=run_max_cost_override,
        )
        kill_switch = KillSwitch(switch_file=settings.kill_switch_file, audit=audit)
        policy = PolicyEngine.from_yaml(settings.policies_dir / "rules.yaml", audit=audit)

        isolated_repo = settings.runs_dir / run_id / "repo"
        if reuse_existing_workspace and isolated_repo.exists():
            git_mgr = GitWorkspaceManager(
                isolated_repo,
                author_name=settings.author_name,
                author_email=settings.author_email,
                permissions=permissions,
                kill_switch=kill_switch,
                audit=audit,
            )
        else:
            git_mgr = GitWorkspaceManager.prepare_isolated_repo(
                source_repo_root=settings.repo_root,
                destination=isolated_repo,
                author_name=settings.author_name,
                author_email=settings.author_email,
                permissions=permissions,
                kill_switch=kill_switch,
                audit=audit,
            )

        context = ContextService(
            repo_root=isolated_repo,
            cache_path=settings.runs_dir / run_id / "context_index.json",
            permissions=permissions,
            audit=audit,
        )
        if llm_client is not None:
            llm = llm_client
        elif settings.mode == "real":
            llm = RealLLMClient(provider=settings.llm_provider, model=settings.llm_model)
        else:
            llm = MockLLMClient(faults=faults, model=settings.llm_model)

        writer = WorkspaceWriter(
            repo_root=isolated_repo,
            permissions=permissions,
            kill_switch=kill_switch,
        )
        ci_runner = CIRunner(
            target_dir=isolated_repo / "demo_app",
            baseline_coverage=settings.baseline_coverage,
            enable_dep_audit=settings.enable_dep_audit,
            kill_switch=kill_switch,
            audit=audit,
        )
        release_exec = ReleaseExecutor(
            git_mgr=git_mgr,
            permissions=permissions,
            kill_switch=kill_switch,
            audit=audit,
        )
        return cls(
            run_id=run_id,
            settings=settings,
            audit=audit,
            permissions=permissions,
            budget=budget,
            kill_switch=kill_switch,
            policy=policy,
            context=context,
            llm=llm,
            git_mgr=git_mgr,
            writer=writer,
            ci_runner=ci_runner,
            release_exec=release_exec,
        )
