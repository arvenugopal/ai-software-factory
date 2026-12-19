"""End-to-end tests running all three sample feature specs through all three human checkpoints."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from factory.config import FactorySettings
from factory.control import AuditLogger
from factory.orchestration import FactoryEngine, FactoryRuntime


@pytest.mark.parametrize(
    "spec_filename",
    [
        "001-priority-filter.md",
        "002-task-comments.md",
        "003-due-date-overdue.md",
    ],
)
def test_spec_end_to_end(factory_settings: FactorySettings, spec_filename: str) -> None:
    settings = replace(factory_settings, enable_dep_audit=False)
    spec_path = settings.specs_dir / spec_filename
    run_id = f"e2e-{spec_path.stem}"
    runtime = FactoryRuntime.create(run_id=run_id, settings=settings)
    engine = FactoryEngine(runtime)
    try:
        engine.start(spec_path)
        assert engine.pending_checkpoint()["checkpoint"] == "plan"  # type: ignore[index]

        state = engine.resume(decision="approve", actor="Venugopal A.R.")
        assert engine.pending_checkpoint()["checkpoint"] == "pr"  # type: ignore[index]
        assert state["ci_report"]["unit_tests"]["status"] == "pass"
        assert state["ci_report"]["lint"]["status"] == "pass"
        assert state["ci_report"]["sast"]["status"] == "pass"
        assert state["ci_report"]["secret_scan"]["status"] == "pass"
        assert state["ci_report"]["coverage_percent"] >= settings.baseline_coverage
        assert state["policy_evaluation"]["passed"] is True

        state = engine.resume(decision="approve", actor="Venugopal A.R.")
        assert engine.pending_checkpoint()["checkpoint"] == "release"  # type: ignore[index]

        state = engine.resume(decision="approve", actor="Venugopal A.R.")
        assert state["status"] == "released"
        release = state["release_artifact"]
        assert release["tag"] == "v0.2.0"
        assert release["tag"] in runtime.git_mgr.list_tags()
        notes_file = Path(runtime.git_mgr.repo_path) / release["release_notes_path"]
        assert notes_file.exists()

        # Verify commit history uses Venugopal A.R. only with no AI trailers
        log_out = runtime.git_mgr._raw_git("log", "--format=%an|%s|%b")
        assert "co-authored-by" not in log_out.lower()
        assert "generated with" not in log_out.lower()
        for line in log_out.splitlines():
            if "|" in line:
                assert line.split("|", 1)[0] == "Venugopal A.R."

        # Verify tamper-evident audit chain
        ok, err = AuditLogger.verify_chain(runtime.audit.log_path)
        assert ok, err
        entries = runtime.audit.read_all()
        assert any(e.event_type == "agent_decision" and e.citations for e in entries)
        assert sum(1 for e in entries if e.event_type == "human_checkpoint") == 3
    finally:
        engine.close()
