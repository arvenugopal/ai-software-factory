"""LangGraph StateGraph wiring agents, deterministic steps, rework loops, and checkpoints."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Literal

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from factory.control.policy import PolicyContext
from factory.llm import LLMRequest
from factory.models import (
    AgentRole,
    CIReport,
    CodeChangeSet,
    HumanDecision,
    PlanArtifact,
    ReviewReport,
    TestChangeSet,
)
from factory.orchestration.runtime import FactoryRuntime
from factory.orchestration.state import FactoryState
from factory.prompts.role_prompts import ROLE_SYSTEM_PROMPTS


def _invoke_llm(
    runtime: FactoryRuntime,
    *,
    role: AgentRole,
    task: str,
    user_prompt: str,
    state: FactoryState,
    citations: list[Any],
    metadata: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], str, dict[str, Any]]:
    runtime.kill_switch.assert_active(f"llm:{role}")
    runtime.permissions.authorize_tool(role, "llm.generate")
    req = LLMRequest(
        role=role,
        task=task,
        system_prompt=ROLE_SYSTEM_PROMPTS[role],
        user_prompt=user_prompt,
        spec_id=state["spec_id"],
        spec_path=state["spec_path"],
        spec_text=state["spec_text"],
        revision=state.get("plan_revision", 1),
        iteration=state.get("iteration", 1),
        feedback=state.get("human_feedback", ""),
        citations=citations,
        metadata=metadata or {},
    )
    resp = runtime.llm.generate(req)
    snapshot = runtime.budget.check_and_record(
        role=role,
        model=resp.model,
        prompt_tokens=resp.prompt_tokens,
        completion_tokens=resp.completion_tokens,
    )
    runtime.audit.record(
        event_type="agent_decision",
        actor=f"svc-factory-{role}",
        role=role,
        action=task,
        decision="info",
        details={
            "model": resp.model,
            "provider": resp.provider,
            "prompt_tokens": resp.prompt_tokens,
            "completion_tokens": resp.completion_tokens,
            "summary": resp.content[:300],
        },
        citations=citations,
    )
    return resp.structured_data, resp.content, snapshot.model_dump()


def _parse_decision(raw: Any, checkpoint: Literal["plan", "pr", "release"]) -> HumanDecision:
    if isinstance(raw, dict):
        return HumanDecision(
            checkpoint=checkpoint,
            decision=raw.get("decision", "reject"),
            actor=str(raw.get("actor", "unknown")),
            comment=str(raw.get("comment", "")),
        )
    if isinstance(raw, str):
        return HumanDecision(checkpoint=checkpoint, decision=raw, actor="human")  # type: ignore[arg-type]
    return HumanDecision(checkpoint=checkpoint, decision="reject", actor="unknown")


def build_factory_graph(runtime: FactoryRuntime, checkpointer: SqliteSaver) -> Any:
    """Builds and compiles the four-layer LangGraph workflow."""

    def index_context(state: FactoryState) -> dict[str, Any]:
        runtime.kill_switch.assert_active("node:index_context")
        stats = runtime.context.index()
        return {"index_stats": stats.model_dump(), "status": "indexed"}

    def planner(state: FactoryState) -> dict[str, Any]:
        runtime.kill_switch.assert_active("node:planner")
        revision = state.get("plan_revision", 0) + 1
        bundle = runtime.context.retrieve(
            f"{state['spec_id']} {state['spec_text'][:400]}", role="planner", top_k=6
        )
        data, _, budget_snap = _invoke_llm(
            runtime,
            role="planner",
            task="plan.create",
            user_prompt=(
                f"Create implementation plan for {state['spec_id']}.\n\n{state['spec_text']}"
            ),
            state={**state, "plan_revision": revision},
            citations=bundle.citations,
        )
        plan = PlanArtifact(**data, citations=bundle.citations)
        return {
            "plan": plan.model_dump(),
            "plan_revision": revision,
            "budget_snapshot": budget_snap,
            "status": "awaiting_plan_approval",
        }

    def approve_plan(state: FactoryState) -> dict[str, Any]:
        runtime.kill_switch.assert_active("checkpoint:approve_plan")
        plan = state["plan"]
        raw = interrupt(
            {
                "checkpoint": "plan",
                "run_id": state["run_id"],
                "spec_id": state["spec_id"],
                "summary": plan["summary"],
                "target_files": plan["target_files"],
                "revision": state.get("plan_revision", 1),
            }
        )
        decision = _parse_decision(raw, "plan")
        runtime.audit.record(
            event_type="human_checkpoint",
            actor=decision.actor,
            action="checkpoint.plan",
            decision="allow" if decision.decision == "approve" else "deny",
            details=decision.model_dump(),
        )
        decisions = [*state.get("human_decisions", []), decision.model_dump()]
        approved = set(state.get("approved_checkpoints", []))
        if decision.decision == "approve":
            approved.add("plan")
            return {
                "human_decisions": decisions,
                "approved_checkpoints": sorted(approved),
                "human_feedback": "",
                "status": "plan_approved",
            }
        if decision.decision == "revise":
            return {
                "human_decisions": decisions,
                "approved_checkpoints": sorted(approved),
                "human_feedback": decision.comment or "Please refine the plan.",
                "status": "plan_revision_requested",
            }
        return {
            "human_decisions": decisions,
            "approved_checkpoints": sorted(approved),
            "status": "halted_plan_rejected",
        }

    def route_after_plan(state: FactoryState) -> str:
        status = state.get("status")
        if status == "plan_approved":
            return "create_branch"
        if status == "plan_revision_requested" and state.get("plan_revision", 1) <= state.get(
            "max_iterations", 2
        ):
            return "planner"
        return END

    def create_branch(state: FactoryState) -> dict[str, Any]:
        runtime.kill_switch.assert_active("node:create_branch")
        branch = f"factory/{state['spec_id']}"
        if runtime.git_mgr.current_branch() != branch:
            runtime.git_mgr.create_branch(branch, role="coder")
        return {"branch_name": branch, "status": "branch_created"}

    def coder(state: FactoryState) -> dict[str, Any]:
        runtime.kill_switch.assert_active("node:coder")
        iteration = state.get("iteration", 0) + 1
        plan = state["plan"]
        bundle = runtime.context.retrieve(
            f"{state['spec_id']} {plan['summary']} {' '.join(plan['target_files'])}",
            role="coder",
            top_k=6,
        )
        data, _, budget_snap = _invoke_llm(
            runtime,
            role="coder",
            task="code.implement",
            user_prompt=f"Implement approved plan:\n{json.dumps(plan)}",
            state={**state, "iteration": iteration},
            citations=bundle.citations,
            metadata={"plan_summary": plan["summary"]},
        )
        changes = CodeChangeSet(**data, citations=bundle.citations)
        runtime.writer.apply_edits("coder", changes.edits)
        if changes.edits:
            runtime.git_mgr.commit_all(
                changes.commit_message,
                role="coder",
                paths=[e.path for e in changes.edits],
            )
        return {
            "code_changes": changes.model_dump(),
            "iteration": iteration,
            "budget_snapshot": budget_snap,
            "status": "coded",
        }

    def tester(state: FactoryState) -> dict[str, Any]:
        runtime.kill_switch.assert_active("node:tester")
        plan = state["plan"]
        bundle = runtime.context.retrieve(
            f"{state['spec_id']} {' '.join(plan['test_files'])}", role="tester", top_k=5
        )
        data, _, budget_snap = _invoke_llm(
            runtime,
            role="tester",
            task="tests.write",
            user_prompt=f"Write pytest coverage for plan:\n{json.dumps(plan)}",
            state=state,
            citations=bundle.citations,
        )
        test_changes = TestChangeSet(**data, citations=bundle.citations)
        runtime.writer.apply_edits("tester", test_changes.edits)
        if test_changes.edits:
            runtime.git_mgr.commit_all(
                test_changes.commit_message,
                role="tester",
                paths=[e.path for e in test_changes.edits],
            )
        return {
            "test_changes": test_changes.model_dump(),
            "budget_snapshot": budget_snap,
            "status": "tested",
        }

    def run_ci(state: FactoryState) -> dict[str, Any]:
        runtime.kill_switch.assert_active("node:run_ci")
        report = runtime.ci_runner.run_all()
        return {"ci_report": report.model_dump(), "status": "ci_completed"}

    def evaluate_policy(state: FactoryState) -> dict[str, Any]:
        runtime.kill_switch.assert_active("node:evaluate_policy")
        ci_report = CIReport.model_validate(state["ci_report"])
        ctx = PolicyContext(
            ci_report=ci_report,
            budget_exceeded=runtime.budget.exceeded,
            permission_violations=list(runtime.permissions.violations),
            approved_checkpoints=set(state.get("approved_checkpoints", [])),
            required_checkpoints={"plan"},
        )
        evaluation = runtime.policy.evaluate(ctx)
        return {"policy_evaluation": evaluation.model_dump(), "status": "policy_evaluated"}

    def reviewer(state: FactoryState) -> dict[str, Any]:
        runtime.kill_switch.assert_active("node:reviewer")
        policy_eval = state["policy_evaluation"]
        bundle = runtime.context.retrieve(f"{state['spec_id']} ADR policy review", role="reviewer")
        data, _, budget_snap = _invoke_llm(
            runtime,
            role="reviewer",
            task="pr.review",
            user_prompt=f"Review diff and policy evaluation:\n{json.dumps(policy_eval)}",
            state=state,
            citations=bundle.citations,
            metadata={
                "policy_passed": policy_eval["passed"],
                "blocking_failures": policy_eval["blocking_failures"],
            },
        )
        report = ReviewReport(**data, citations=bundle.citations)
        return {
            "review_report": report.model_dump(),
            "budget_snapshot": budget_snap,
            "status": "reviewed",
        }

    def route_after_review(state: FactoryState) -> str:
        review = state["review_report"]
        iteration = state.get("iteration", 1)
        max_iter = state.get("max_iterations", 2)
        if review["recommendation"] == "changes_requested" and iteration < max_iter:
            return "coder"
        return "open_pr"

    def open_pr(state: FactoryState) -> dict[str, Any]:
        runtime.kill_switch.assert_active("node:open_pr")
        pr_dir = runtime.settings.runs_dir / state["run_id"]
        pr_dir.mkdir(parents=True, exist_ok=True)
        diff_text = runtime.git_mgr.diff("main")
        pr_artifact = {
            "title": f"feat: {state['spec_id']} — {state['plan']['summary']}",
            "branch": state["branch_name"],
            "base": "main",
            "policy_passed": state["policy_evaluation"]["passed"],
            "blocking_failures": state["policy_evaluation"]["blocking_failures"],
            "coverage_percent": state["ci_report"]["coverage_percent"],
            "review_recommendation": state["review_report"]["recommendation"],
            "diff_lines": len(diff_text.splitlines()),
        }
        (pr_dir / "pull_request.json").write_text(
            json.dumps(pr_artifact, indent=2) + "\n", encoding="utf-8"
        )
        runtime.audit.record(
            event_type="pr_opened",
            actor="orchestrator",
            action="pr.open",
            decision="pass" if pr_artifact["policy_passed"] else "fail",
            details=pr_artifact,
        )
        return {"pr_artifact": pr_artifact, "status": "awaiting_pr_approval"}

    def approve_pr(state: FactoryState) -> dict[str, Any]:
        runtime.kill_switch.assert_active("checkpoint:approve_pr")
        pr = state["pr_artifact"]
        raw = interrupt(
            {
                "checkpoint": "pr",
                "run_id": state["run_id"],
                "title": pr["title"],
                "policy_passed": pr["policy_passed"],
                "blocking_failures": pr["blocking_failures"],
                "coverage_percent": pr["coverage_percent"],
            }
        )
        decision = _parse_decision(raw, "pr")
        decisions = [*state.get("human_decisions", []), decision.model_dump()]
        approved = set(state.get("approved_checkpoints", []))

        if decision.decision == "approve" and not pr["policy_passed"]:
            runtime.audit.record(
                event_type="human_checkpoint",
                actor=decision.actor,
                action="checkpoint.pr",
                decision="deny",
                details={
                    "reason": "Blocked by policy gate(s) despite approval attempt",
                    "blocking_failures": pr["blocking_failures"],
                },
            )
            return {
                "human_decisions": decisions,
                "approved_checkpoints": sorted(approved),
                "status": "blocked_by_policy",
                "error": "; ".join(pr["blocking_failures"]),
            }

        runtime.audit.record(
            event_type="human_checkpoint",
            actor=decision.actor,
            action="checkpoint.pr",
            decision="allow" if decision.decision == "approve" else "deny",
            details=decision.model_dump(),
        )
        if decision.decision == "approve":
            approved.add("pr")
            return {
                "human_decisions": decisions,
                "approved_checkpoints": sorted(approved),
                "status": "pr_approved",
            }
        if decision.decision == "revise":
            return {
                "human_decisions": decisions,
                "approved_checkpoints": sorted(approved),
                "human_feedback": decision.comment or "PR revision requested.",
                "status": "pr_revision_requested",
            }
        return {
            "human_decisions": decisions,
            "approved_checkpoints": sorted(approved),
            "status": "halted_pr_rejected",
        }

    def route_after_pr(state: FactoryState) -> str:
        status = state.get("status")
        if status == "pr_approved":
            return "merge_branch"
        if status == "pr_revision_requested" and state.get("iteration", 1) < state.get(
            "max_iterations", 2
        ):
            return "coder"
        return END

    def merge_branch(state: FactoryState) -> dict[str, Any]:
        runtime.kill_switch.assert_active("node:merge_branch")
        # Final deterministic gate before merging.
        ci_report = CIReport.model_validate(state["ci_report"])
        final_eval = runtime.policy.evaluate(
            PolicyContext(
                ci_report=ci_report,
                budget_exceeded=runtime.budget.exceeded,
                permission_violations=list(runtime.permissions.violations),
                approved_checkpoints=set(state.get("approved_checkpoints", [])),
                required_checkpoints={"plan", "pr"},
            )
        )
        if not final_eval.passed:
            return {
                "policy_evaluation": final_eval.model_dump(),
                "status": "blocked_by_policy",
                "error": "; ".join(final_eval.blocking_failures),
            }
        runtime.git_mgr.merge_to_main(
            state["branch_name"],
            commit_message=f"merge: {state['branch_name']} (approved)",
        )
        return {"policy_evaluation": final_eval.model_dump(), "status": "merged"}

    def release_manager(state: FactoryState) -> dict[str, Any]:
        runtime.kill_switch.assert_active("node:release_manager")
        bundle = runtime.context.retrieve(
            f"{state['spec_id']} task-api catalogue release", role="release_manager", top_k=4
        )
        data, content, budget_snap = _invoke_llm(
            runtime,
            role="release_manager",
            task="release.draft_notes",
            user_prompt=f"Draft release notes for {state['spec_id']}.",
            state=state,
            citations=bundle.citations,
            metadata={
                "plan_summary": state["plan"]["summary"],
                "coverage_percent": state["ci_report"]["coverage_percent"],
            },
        )
        notes = str(data.get("notes_markdown") or content)
        return {
            "release_notes_draft": notes,
            "release_citations": [c.model_dump() for c in bundle.citations],
            "budget_snapshot": budget_snap,
            "status": "awaiting_release_approval",
        }

    def approve_release(state: FactoryState) -> dict[str, Any]:
        runtime.kill_switch.assert_active("checkpoint:approve_release")
        raw = interrupt(
            {
                "checkpoint": "release",
                "run_id": state["run_id"],
                "spec_id": state["spec_id"],
                "semver_bump": state["plan"]["semver_bump"],
                "coverage_percent": state["ci_report"]["coverage_percent"],
            }
        )
        decision = _parse_decision(raw, "release")
        runtime.audit.record(
            event_type="human_checkpoint",
            actor=decision.actor,
            action="checkpoint.release",
            decision="allow" if decision.decision == "approve" else "deny",
            details=decision.model_dump(),
        )
        decisions = [*state.get("human_decisions", []), decision.model_dump()]
        approved = set(state.get("approved_checkpoints", []))
        if decision.decision == "approve":
            approved.add("release")
            return {
                "human_decisions": decisions,
                "approved_checkpoints": sorted(approved),
                "status": "release_approved",
            }
        return {
            "human_decisions": decisions,
            "approved_checkpoints": sorted(approved),
            "status": "halted_release_rejected",
        }

    def route_after_release_approval(state: FactoryState) -> str:
        return "build_and_release" if state.get("status") == "release_approved" else END

    def build_and_release(state: FactoryState) -> dict[str, Any]:
        runtime.kill_switch.assert_active("node:build_and_release")
        plan = PlanArtifact.model_validate(state["plan"])
        ci_report = CIReport.model_validate(state["ci_report"])
        from factory.models import Citation

        citations = [Citation.model_validate(c) for c in state.get("release_citations", [])]
        approved = set(state.get("approved_checkpoints", []))
        artifact = runtime.release_exec.build_and_release(
            plan=plan,
            ci_report=ci_report,
            notes_markdown=state["release_notes_draft"],
            citations=citations,
            release_approved="release" in approved,
        )
        return {"release_artifact": artifact.model_dump(), "status": "released"}

    builder: StateGraph = StateGraph(FactoryState)
    builder.add_node("index_context", index_context)
    builder.add_node("planner", planner)
    builder.add_node("approve_plan", approve_plan)
    builder.add_node("create_branch", create_branch)
    builder.add_node("coder", coder)
    builder.add_node("tester", tester)
    builder.add_node("run_ci", run_ci)
    builder.add_node("evaluate_policy", evaluate_policy)
    builder.add_node("reviewer", reviewer)
    builder.add_node("open_pr", open_pr)
    builder.add_node("approve_pr", approve_pr)
    builder.add_node("merge_branch", merge_branch)
    builder.add_node("release_manager", release_manager)
    builder.add_node("approve_release", approve_release)
    builder.add_node("build_and_release", build_and_release)

    builder.add_edge(START, "index_context")
    builder.add_edge("index_context", "planner")
    builder.add_edge("planner", "approve_plan")
    builder.add_conditional_edges(
        "approve_plan",
        route_after_plan,
        {"create_branch": "create_branch", "planner": "planner", END: END},
    )
    builder.add_edge("create_branch", "coder")
    builder.add_edge("coder", "tester")
    builder.add_edge("tester", "run_ci")
    builder.add_edge("run_ci", "evaluate_policy")
    builder.add_edge("evaluate_policy", "reviewer")
    builder.add_conditional_edges(
        "reviewer",
        route_after_review,
        {"coder": "coder", "open_pr": "open_pr"},
    )
    builder.add_edge("open_pr", "approve_pr")
    builder.add_conditional_edges(
        "approve_pr",
        route_after_pr,
        {"merge_branch": "merge_branch", "coder": "coder", END: END},
    )
    builder.add_edge("merge_branch", "release_manager")
    builder.add_edge("release_manager", "approve_release")
    builder.add_conditional_edges(
        "approve_release",
        route_after_release_approval,
        {"build_and_release": "build_and_release", END: END},
    )
    builder.add_edge("build_and_release", END)

    return builder.compile(checkpointer=checkpointer)


class FactoryEngine:
    """High-level facade managing SQLite checkpointer lifecycle for a factory run."""

    def __init__(self, runtime: FactoryRuntime) -> None:
        self.runtime = runtime
        self._conn = sqlite3.connect(str(runtime.checkpoint_db_path), check_same_thread=False)
        self._saver = SqliteSaver(self._conn)
        self.graph = build_factory_graph(runtime, self._saver)
        self._config = {"configurable": {"thread_id": runtime.run_id}}

    def close(self) -> None:
        self._conn.close()

    def start(self, spec_path: Path) -> dict[str, Any]:
        spec_text = spec_path.read_text(encoding="utf-8")
        spec_id = spec_path.stem
        initial: FactoryState = {
            "run_id": self.runtime.run_id,
            "spec_id": spec_id,
            "spec_path": spec_path.as_posix(),
            "spec_text": spec_text,
            "max_iterations": self.runtime.settings.max_iterations,
            "iteration": 0,
            "plan_revision": 0,
            "human_feedback": "",
            "human_decisions": [],
            "approved_checkpoints": [],
            "status": "starting",
        }
        return self.graph.invoke(initial, config=self._config)

    def resume(
        self,
        *,
        decision: Literal["approve", "reject", "revise"],
        actor: str,
        comment: str = "",
    ) -> dict[str, Any]:
        cmd = Command(resume={"decision": decision, "actor": actor, "comment": comment})
        return self.graph.invoke(cmd, config=self._config)

    def get_state(self) -> dict[str, Any]:
        snapshot = self.graph.get_state(self._config)
        return dict(snapshot.values or {})

    def pending_checkpoint(self) -> dict[str, Any] | None:
        snapshot = self.graph.get_state(self._config)
        for task in getattr(snapshot, "tasks", ()) or ():
            interrupts = getattr(task, "interrupts", ()) or ()
            if interrupts:
                return dict(interrupts[0].value)
        return None
