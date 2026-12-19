# ai-software-factory

## Description

**`ai-software-factory`** is a **production-grade reference build** of a governed AI software factory that takes a written feature specification through context retrieval, planning, branch-isolated implementation, automated testing, deterministic security/CI scanning, code review, container/release packaging, and versioned release notes—with explicit **human approval checkpoints** and a fail-closed control plane at every stage.

It is intentionally built as a reference architecture (not a live production deployment): it ships with no real secrets, deploys nothing, runs completely offline via a deterministic mock LLM for reproducible testing, and includes an environment-configured adapter for real LLM providers (`ANTHROPIC_API_KEY` or `OPENAI_API_KEY`).

---

## Objective

Demonstrate how platform engineering teams can move beyond ad-hoc coding-agent scripts to an auditable, least-privilege software delivery pipeline where:

- **Context is grounded and cited** — agents receive role-scoped bundles from the target repository, specs, ADRs, and service catalogue, with line-level citations recorded on every decision.
- **Workflows are stateful and human-gated** — a LangGraph state machine with SQLite checkpointing enforces three explicit human checkpoints (plan, pull request, release) and bounded rework loops.
- **Verification is deterministic** — lint (`ruff`), unit tests and coverage delta (`pytest --cov`), SAST (`bandit`), dependency auditing (`pip-audit`), and secret scanning (regex + Shannon entropy) run outside model control.
- **Governance fails closed** — per-agent RBAC identities, token/cost hard caps, an emergency kill switch, a SHA-256 hash-chained audit log, and non-overridable policy rules block unsafe merges even if a human attempts to override them.

---

## Use Cases

1. **Regulated Financial Services Change Control** — Deliver low-to-medium risk API enhancements (new fields, validation rules, filter endpoints) on internal banking or ledger services while producing tamper-evident, hash-chained audit trails linking every diff line back to an approved spec, ADR, CI scan, and named human approver for SOX/PCI evidence packages.
2. **Platform Engineering API Evolution** — Standardize repetitive microservice updates across dozens of FastAPI/Python repositories owned by a platform team. Engineers author specs; the factory drafts ADR-aligned plans, writes code and tests under separate least-privilege identities, opens policy-verified PRs, and drafts SemVer release notes.
3. **Legacy Service Test-Coverage & Security Remediation** — Process backlog specs that close missing endpoint coverage or modernize deprecated handlers while strictly enforcing a zero-coverage-drop ratchet, clean SAST (`bandit`), and clean secret scanning before any human spends review time.
4. **Internal Developer Portal (IDP) Self-Service Delivery** — Back an internal portal (e.g., Backstage) where product engineers submit structured feature specs against the service catalogue (`catalogue/services.yaml`). The platform enforces per-team token/USD cost caps, an org-wide kill switch, and mandatory tech-lead sign-off before release tagging.
5. **Governed AI Pilot Evaluation & Security Benchmarking** — Give security, risk, and DevSecOps teams a safe, reproducible sandbox (`FACTORY_MODE=local` with built-in fault injection for secrets, coverage drops, SAST findings, budget breaches, and kill-switch drills) to validate policy gates before authorizing live model API spend.

---

## Quick Start

### Prerequisites
- Python `3.11+` (verified locally on Python `3.14.6`; CI runs `3.12`)
- `git`
- Optional: `docker`, `terraform` (`>= 1.6`), and `checkov` for local container/IaC checks (all also wired into GitHub Actions CI)

### Local Setup (No API Key Required)

```bash
git clone <your-repo-url> ai-software-factory
cd ai-software-factory

python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

### Run the Test Suite (Unit, Integration, and All 3 Sample Specs E2E)

```bash
.venv/bin/pytest demo_app/tests --cov=demo_app/src/task_api --cov-report=term-missing
.venv/bin/pytest tests
.venv/bin/ruff check src demo_app/src demo_app/tests tests
.venv/bin/bandit -r src demo_app/src -q
```

### Inspect Context Retrieval With Citations

```bash
.venv/bin/factory index
.venv/bin/factory query "priority filter ADR" --role planner
```

### Run a Feature Spec Step-by-Step (With Human Checkpoints)

```bash
# 1. Start run — pauses at the Plan human checkpoint
.venv/bin/factory run --spec specs/001-priority-filter.md --run-id demo-001

# 2. Approve plan — coder, tester, CI, policy engine, reviewer run; pauses at PR checkpoint
.venv/bin/factory approve --run-id demo-001 --checkpoint plan --decision approve --actor "Venugopal A.R."

# 3. Approve PR — merges isolated branch and drafts release notes; pauses at Release checkpoint
.venv/bin/factory approve --run-id demo-001 --checkpoint pr --decision approve --actor "Venugopal A.R."

# 4. Approve release — bumps SemVer, builds manifest/image, tags v0.2.0, writes release notes
.venv/bin/factory approve --run-id demo-001 --checkpoint release --decision approve --actor "Venugopal A.R."

# 5. Verify the SHA-256 hash-chained audit log
.venv/bin/factory audit --run-id demo-001 --verify
```

For a single-command scripted walkthrough (explicitly recorded as `actor="demo-auto-approver"`):

```bash
.venv/bin/factory run --spec specs/002-task-comments.md --auto-approve-demo
```

### Emergency Kill Switch

```bash
.venv/bin/factory kill --reason "incident containment drill" --actor "oncall"
.venv/bin/factory resume-kill --actor "oncall"
```

### Real LLM Mode (Environment Key Only)

```bash
export FACTORY_MODE=real
export FACTORY_LLM_PROVIDER=anthropic   # or openai
export FACTORY_LLM_MODEL=claude-sonnet-4-5
export ANTHROPIC_API_KEY=<your-key>     # never commit secrets
.venv/bin/factory run --spec specs/001-priority-filter.md
```

---

## 3-Minute Demo Procedure

```bash
# Re-install editable package if .venv is fresh
.venv/bin/pip install -e ".[dev]"
```

1. **Minute 0:00–0:45 — Index & Citation Retrieval:** Run `.venv/bin/factory index` followed by `.venv/bin/factory query "priority filter ADR" --role planner`. Show role-scoped retrieval returning exact file and line citations.
2. **Minute 0:45–1:45 — Governed Feature Run (3 Human Checkpoints):**
   - `.venv/bin/factory run --spec specs/001-priority-filter.md --run-id demo-001` → pauses at **`plan`**.
   - `.venv/bin/factory approve --run-id demo-001 --checkpoint plan --decision approve --actor "Venugopal A.R."` → coder, tester, CI (`ruff`, `pytest --cov`, `bandit`, secret scan), policy engine, and reviewer run; pauses at **`pr`**.
   - `.venv/bin/factory approve --run-id demo-001 --checkpoint pr --decision approve --actor "Venugopal A.R."` → merges isolated branch and pauses at **`release`**.
   - `.venv/bin/factory approve --run-id demo-001 --checkpoint release --decision approve --actor "Venugopal A.R."` → tags `v0.2.0` and writes `RELEASE_NOTES.md`.
3. **Minute 1:45–2:30 — Tamper-Evident Audit Chain:** Run `.venv/bin/factory audit --run-id demo-001 --verify` and show `valid: true` across every agent step and human approval.
4. **Minute 2:30–3:00 — Kill Switch Containment Drill:** Run `.venv/bin/factory kill --reason "drill" --actor "oncall"` and then `.venv/bin/factory resume-kill --actor "oncall"`.

---

## How It Works

The factory separates probabilistic model calls from deterministic governance across four layers:

1. **Context Layer (`src/factory/context/`)** — AST-chunks Python source/tests, heading-chunks specs and ADRs, and entry-chunks `catalogue/services.yaml` with SHA-256 incremental caching. A pluggable BM25 retriever serves role-scoped, token-trimmed bundles with line-level citations.
2. **Orchestration Layer (`src/factory/orchestration/`)** — A LangGraph `StateGraph` with SQLite checkpointing routes work across five roles (`planner`, `coder`, `tester`, `reviewer`, `release_manager`), deterministic steps (`index_context`, `create_branch`, `run_ci`, `evaluate_policy`, `open_pr`, `merge_branch`, `build_and_release`), bounded rework loops, and three `interrupt()` human checkpoints (`plan`, `pr`, `release`).
3. **Execution Layer (`src/factory/execution/`)** — Runs on an isolated per-run Git clone (`.factory/runs/<run_id>/repo`) so `main` is never modified until approved. `WorkspaceWriter` blocks path traversal and unauthorized paths. `CIRunner` runs `ruff`, `pytest --cov`, `bandit`, `pip-audit`, and the built-in regex/entropy secret scanner. `ReleaseExecutor` bumps SemVer, creates a container build (or deterministic dry-run SHA-256 manifest when Docker is absent), tags the release, and writes `RELEASE_NOTES.md`.
4. **Control Layer (`src/factory/control/`)** — Enforces default-deny RBAC (`policies/permissions.yaml`), per-role and per-run token/cost hard caps (`policies/budgets.yaml`), an env/file kill switch, a SHA-256 hash-chained JSONL audit log, and declarative blocking policies (`policies/rules.yaml`). Blocking gates cannot be bypassed by model commentary or accidental approval clicks.

### Sample Target Service & Feature Specs

- **`demo_app/`** — Minimal FastAPI Task Tracker API with `100%` baseline unit-test coverage.
- **`specs/001-priority-filter.md`** — Adds `priority` (`low|medium|high`) and query filtering on `GET /tasks`.
- **`specs/002-task-comments.md`** — Adds `POST`/`GET /tasks/{id}/comments` with `404`/`422` validation and cascade delete.
- **`specs/003-due-date-overdue.md`** — Adds optional `due_date`, computed `is_overdue`, and `GET /tasks/overdue`.

### Repository Layout

- `src/factory/` — Core four-layer implementation, LLM gateway, prompts, and CLI
- `policies/` — Declarative RBAC, budget caps, and blocking policy rules
- `demo_app/` — Sample FastAPI target service + hardened Dockerfile
- `specs/` — Three end-to-end sample feature specs
- `catalogue/services.yaml` — Service catalogue indexed by the context layer
- `docs/architecture.md` & `docs/adrs/` — Architect-voice design doc, Mermaid diagram, risk register, cost model, and 6 ADRs
- `terraform/` — AWS ECS Fargate, ECR, KMS, VPC endpoints, CloudWatch, and Secrets Manager shell (validated only, never applied)
- `.github/workflows/ci.yml` — Lint, SAST, dependency audit, tests, secret scan, Docker build check, `terraform validate`, and Checkov scan
- `PLAN.md` — Initial design and test plan approved prior to implementation

### Infrastructure Validation (Do Not Apply)

```bash
terraform -chdir=terraform fmt -check -recursive
terraform -chdir=terraform init -backend=false
terraform -chdir=terraform validate
checkov -d terraform --framework terraform
```

Read [docs/architecture.md](docs/architecture.md) for the full Mermaid architecture diagram, ADR summary, risk register, and cost model.
