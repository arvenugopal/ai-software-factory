"""CLI entry point for ai-software-factory."""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path
from typing import Literal

from factory.config import FactorySettings
from factory.context import ContextService
from factory.control import AuditLogger, KillSwitch
from factory.orchestration import FactoryEngine, FactoryRuntime


def _cmd_index(args: argparse.Namespace) -> int:
    settings = FactorySettings.from_env(Path(args.repo_root))
    svc = ContextService(repo_root=settings.repo_root, cache_path=settings.index_cache_path)
    stats = svc.index()
    print(json.dumps(stats.model_dump(), indent=2))
    return 0


def _cmd_query(args: argparse.Namespace) -> int:
    settings = FactorySettings.from_env(Path(args.repo_root))
    svc = ContextService(repo_root=settings.repo_root, cache_path=settings.index_cache_path)
    bundle = svc.retrieve(args.query, role=args.role, top_k=args.top_k)
    print(
        json.dumps(
            {
                "role": bundle.role,
                "estimated_tokens": bundle.estimated_tokens,
                "citations": [c.model_dump() for c in bundle.citations],
            },
            indent=2,
        )
    )
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    settings = FactorySettings.from_env(Path(args.repo_root), mode=args.mode)
    run_id = args.run_id or f"run-{uuid.uuid4().hex[:8]}"
    spec_path = Path(args.spec)
    if not spec_path.is_absolute():
        spec_path = (settings.repo_root / spec_path).resolve()
    runtime = FactoryRuntime.create(run_id=run_id, settings=settings)
    engine = FactoryEngine(runtime)
    try:
        state = engine.start(spec_path)
        if args.auto_approve_demo:
            while pending := engine.pending_checkpoint():
                state = engine.resume(
                    decision="approve",
                    actor="demo-auto-approver",
                    comment=f"Auto-approved {pending['checkpoint']} checkpoint in demo mode",
                )
        summary = {
            "run_id": run_id,
            "status": state.get("status"),
            "pending_checkpoint": engine.pending_checkpoint(),
            "coverage_percent": (state.get("ci_report") or {}).get("coverage_percent"),
            "policy_passed": (state.get("policy_evaluation") or {}).get("passed"),
            "release_tag": (state.get("release_artifact") or {}).get("tag"),
            "audit_log": str(runtime.audit.log_path),
        }
        print(json.dumps(summary, indent=2))
    finally:
        engine.close()
    return 0


def _cmd_approve(args: argparse.Namespace) -> int:
    settings = FactorySettings.from_env(Path(args.repo_root))
    runtime = FactoryRuntime.create(
        run_id=args.run_id,
        settings=settings,
        reuse_existing_workspace=True,
    )
    engine = FactoryEngine(runtime)
    try:
        pending = engine.pending_checkpoint()
        if pending is None:
            print(f"No pending checkpoint for run {args.run_id}", file=sys.stderr)
            return 1
        decision: Literal["approve", "reject", "revise"] = args.decision
        state = engine.resume(decision=decision, actor=args.actor, comment=args.comment or "")
        print(
            json.dumps(
                {
                    "run_id": args.run_id,
                    "status": state.get("status"),
                    "pending_checkpoint": engine.pending_checkpoint(),
                    "policy_passed": (state.get("policy_evaluation") or {}).get("passed"),
                    "release_tag": (state.get("release_artifact") or {}).get("tag"),
                },
                indent=2,
            )
        )
    finally:
        engine.close()
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    settings = FactorySettings.from_env(Path(args.repo_root))
    runtime = FactoryRuntime.create(
        run_id=args.run_id,
        settings=settings,
        reuse_existing_workspace=True,
    )
    engine = FactoryEngine(runtime)
    try:
        state = engine.get_state()
        print(
            json.dumps(
                {
                    "run_id": args.run_id,
                    "status": state.get("status"),
                    "pending_checkpoint": engine.pending_checkpoint(),
                    "iteration": state.get("iteration"),
                    "approved_checkpoints": state.get("approved_checkpoints"),
                    "budget_snapshot": state.get("budget_snapshot"),
                    "policy_evaluation": state.get("policy_evaluation"),
                    "release_artifact": state.get("release_artifact"),
                },
                indent=2,
            )
        )
    finally:
        engine.close()
    return 0


def _cmd_audit(args: argparse.Namespace) -> int:
    settings = FactorySettings.from_env(Path(args.repo_root))
    log_path = settings.audit_dir / f"{args.run_id}.jsonl"
    if args.verify:
        ok, err = AuditLogger.verify_chain(log_path)
        print(json.dumps({"log_path": str(log_path), "valid": ok, "error": err}, indent=2))
        return 0 if ok else 1
    logger = AuditLogger(log_path=log_path, run_id=args.run_id)
    print(json.dumps([e.model_dump() for e in logger.read_all()], indent=2))
    return 0


def _cmd_kill(args: argparse.Namespace) -> int:
    settings = FactorySettings.from_env(Path(args.repo_root))
    ks = KillSwitch(switch_file=settings.kill_switch_file)
    ks.engage(reason=args.reason, actor=args.actor)
    print(json.dumps({"kill_switch": "engaged", "file": str(settings.kill_switch_file)}))
    return 0


def _cmd_resume_kill(args: argparse.Namespace) -> int:
    settings = FactorySettings.from_env(Path(args.repo_root))
    ks = KillSwitch(switch_file=settings.kill_switch_file)
    ks.clear(actor=args.actor)
    print(json.dumps({"kill_switch": "cleared"}))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="factory",
        description="AI Software Factory (production-grade reference build).",
    )
    parser.add_argument("--repo-root", default=".", help="Path to repository root.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_index = sub.add_parser("index", help="Index target repo, specs, ADRs, and catalogue.")
    p_index.set_defaults(func=_cmd_index)

    p_query = sub.add_parser("query", help="Retrieve role-scoped context with citations.")
    p_query.add_argument("query")
    p_query.add_argument(
        "--role",
        default="planner",
        choices=["planner", "coder", "tester", "reviewer", "release_manager"],
    )
    p_query.add_argument("--top-k", type=int, default=5)
    p_query.set_defaults(func=_cmd_query)

    p_run = sub.add_parser("run", help="Start a factory run for a feature spec.")
    p_run.add_argument("--spec", required=True)
    p_run.add_argument("--mode", choices=["local", "real"], default="local")
    p_run.add_argument("--run-id", default=None)
    p_run.add_argument(
        "--auto-approve-demo",
        action="store_true",
        help="Auto-approve all 3 human checkpoints as demo-auto-approver.",
    )
    p_run.set_defaults(func=_cmd_run)

    p_approve = sub.add_parser("approve", help="Resume a paused human checkpoint.")
    p_approve.add_argument("--run-id", required=True)
    p_approve.add_argument(
        "--checkpoint",
        required=True,
        choices=["plan", "pr", "release"],
    )
    p_approve.add_argument(
        "--decision",
        required=True,
        choices=["approve", "reject", "revise"],
    )
    p_approve.add_argument("--actor", required=True)
    p_approve.add_argument("--comment", default="")
    p_approve.set_defaults(func=_cmd_approve)

    p_status = sub.add_parser("status", help="Inspect current state of a run.")
    p_status.add_argument("--run-id", required=True)
    p_status.set_defaults(func=_cmd_status)

    p_audit = sub.add_parser("audit", help="Inspect or verify a run's hash-chained audit log.")
    p_audit.add_argument("--run-id", required=True)
    p_audit.add_argument("--verify", action="store_true")
    p_audit.set_defaults(func=_cmd_audit)

    p_kill = sub.add_parser("kill", help="Engage the emergency kill switch.")
    p_kill.add_argument("--reason", required=True)
    p_kill.add_argument("--actor", required=True)
    p_kill.set_defaults(func=_cmd_kill)

    p_resume = sub.add_parser("resume-kill", help="Clear the emergency kill switch.")
    p_resume.add_argument("--actor", required=True)
    p_resume.set_defaults(func=_cmd_resume_kill)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
