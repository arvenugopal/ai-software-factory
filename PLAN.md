# PLAN: `ai-software-factory`

> **Classification:** Production-grade reference build (not a live production deployment).  
> **Target path:** `/Users/venugopalar/.gemini/antigravity/scratch/ai-software-factory`  
> **Git commit identity:** `Venugopal A.R.` only (no co-author trailers, no generator attribution).  
> **Safety guardrails:** No real secrets anywhere. Nothing is deployed (`terraform apply` is never executed).

---

## 1. Architecture Overview (Four Layers)

1. **Context Layer (`src/factory/context/`)** — Indexes the sample target repo (`demo_app/`), feature specs (`specs/`), ADRs (`docs/adrs/`), and service catalogue (`catalogue/services.yaml`). Serves role-scoped context bundles with line-level citations and token-budget trimming.
2. **Orchestration Layer (`src/factory/orchestration/`)** — LangGraph `StateGraph` with durable SQLite checkpointing routing work across 5 agent roles (`planner`, `coder`, `tester`, `reviewer`, `release_manager`), deterministic steps (`index_context`, `create_branch`, `run_ci`, `evaluate_policy`, `open_pr`, `merge_branch`, `build_and_release`), bounded rework loops, and 3 human checkpoints (`approve_plan`, `approve_pr`, `approve_release`) implemented via LangGraph `interrupt()`.
3. **Execution Layer (`src/factory/execution/`)** — Isolated feature-branch Git operations, allowlisted code and test file writers, deterministic CI runner (lint, unit tests + coverage delta, SAST, dependency scan, secret scan), and release packager (container build or local dry-run manifest, SemVer tagging, release notes generation).
4. **Control Layer (`src/factory/control/`)** — Default-deny per-agent identity and permission guard, per-agent and per-run token/cost budgets, emergency kill switch, hash-chained append-only JSONL audit log, and declarative policy gate engine.

**Design choice — LangGraph over Temporal:** Chosen for single-process local execution without requiring external workflow servers in local mode, native conditional rework edges, and built-in interrupt/resume checkpointing. Trade-offs vs. Temporal (multi-day durability, polyglot workers, replay determinism) are recorded in `docs/adrs/0002-langgraph-orchestration.md`.

**Design choice — AWS ECS Fargate over EKS:** Chosen for lower operational surface area, straightforward IAM task-role isolation, and cleaner Checkov baseline for a reference build. Trade-offs are recorded in `docs/adrs/0006-ecs-fargate-target.md`.

---

## 2. Folder Layout

```text
ai-software-factory/
├── PLAN.md
├── README.md
├── pyproject.toml
├── .env.example
├── .gitignore
├── .dockerignore
├── Dockerfile                          # Factory runner image (multi-stage, non-root)
├── .github/
│   └── workflows/
│       └── ci.yml                      # Lint, tests, SAST, dep scan, secret scan, Docker, TF validate + checkov
├── catalogue/
│   └── services.yaml                   # Service catalogue (owner, tier, SLA, dependencies, classification)
├── docs/
│   ├── architecture.md                 # Architect-voice design doc, Mermaid diagrams, risks, cost notes
│   └── adrs/
│       ├── 0001-four-layer-architecture.md
│       ├── 0002-langgraph-orchestration.md
│       ├── 0003-deterministic-control-plane.md
│       ├── 0004-least-privilege-agent-identities.md
│       ├── 0005-mock-and-real-llm-gateway.md
│       └── 0006-ecs-fargate-target.md
├── policies/
│   ├── permissions.yaml                # Per-agent RBAC: tools, readable/writable paths, git ops
│   ├── budgets.yaml                    # Per-agent/per-run token & USD caps + model pricing table
│   └── rules.yaml                      # Policy rules (coverage drop, secrets, SAST, deps, approvals, budget)
├── specs/
│   ├── 001-priority-filter.md          # Add task priority field & ?priority= filtering
│   ├── 002-task-comments.md            # Add task comment endpoints & 404 validation
│   └── 003-due-date-overdue.md         # Add due_date, is_overdue flag & GET /tasks/overdue
├── demo_app/                           # Sample FastAPI target service processed end to end
│   ├── Dockerfile                      # Multi-stage non-root image for target service
│   ├── pyproject.toml
│   ├── src/
│   │   └── task_api/
│   │       ├── __init__.py
│   │       ├── main.py
│   │       ├── models.py
│   │       └── store.py
│   └── tests/
│       ├── conftest.py
│       └── test_tasks.py               # Baseline test suite (>=90% coverage baseline)
├── src/
│   └── factory/
│       ├── __init__.py
│       ├── config.py                   # Settings loaded from env (mode, paths, limits, providers)
│       ├── models.py                   # Pydantic schemas for state, artifacts, reports, citations
│       ├── cli.py                      # `factory` CLI (index, query, run, approve, status, audit, kill)
│       ├── context/
│       │   ├── __init__.py
│       │   ├── indexer.py              # Python AST, Markdown heading, YAML entry chunkers + hash cache
│       │   ├── retriever.py            # Deterministic BM25/TF-IDF retriever with citations
│       │   └── service.py              # Role-scoped context pack builder with token budget trimming
│       ├── control/
│       │   ├── __init__.py
│       │   ├── audit.py                # Append-only SHA-256 hash-chained JSONL audit log + verifier
│       │   ├── budget.py               # Token & cost reservation, reconciliation, hard cap enforcement
│       │   ├── identity.py             # AgentIdentity + default-deny PermissionGuard
│       │   ├── kill_switch.py          # Env/file emergency stop checked at every node & tool call
│       │   └── policy.py               # Declarative policy engine producing PolicyEvaluation
│       ├── execution/
│       │   ├── __init__.py
│       │   ├── git_ops.py              # Isolated workspace/branch manager, diff, commit, tag, merge
│       │   ├── workspace_writer.py     # Path-traversal-guarded, permission-checked file edits
│       │   ├── ci.py                   # Lint (ruff), pytest+cov, SAST (bandit), dep scan (pip-audit), secrets
│       │   ├── secret_scanner.py       # Regex + Shannon entropy secret detector
│       │   └── release.py              # Container build / dry-run manifest, SemVer bump, release notes
│       ├── llm/
│       │   ├── __init__.py
│       │   ├── base.py                 # LLMClient protocol + LLMResponse
│       │   ├── mock_client.py          # Deterministic local LLM + fault-injection hooks for tests
│       │   └── real_client.py          # Env-key provider adapter (Anthropic / OpenAI via httpx)
│       ├── orchestration/
│       │   ├── __init__.py
│       │   ├── state.py                # FactoryState TypedDict / Pydantic state schema
│       │   ├── agents.py               # planner, coder, tester, reviewer, release_manager nodes
│       │   ├── nodes.py                # Deterministic steps + human checkpoint interrupt nodes
│       │   └── graph.py                # LangGraph StateGraph wiring, routing, SQLite checkpointer
│       └── prompts/
│           └── role_prompts.py         # Versioned system prompts for each agent role
├── terraform/                          # AWS reference IaC (validated, never applied)
│   ├── versions.tf
│   ├── variables.tf
│   ├── outputs.tf
│   ├── kms.tf                          # Customer-managed KMS key with rotation
│   ├── vpc.tf                          # VPC, private subnets, flow logs, endpoints, security groups
│   ├── ecr.tf                          # Immutable encrypted ECR repos + scan-on-push + lifecycle
│   ├── secrets.tf                      # KMS-encrypted Secrets Manager shells (no secret values)
│   ├── cloudwatch.tf                   # Encrypted log groups, retention, metric alarms
│   ├── iam.tf                          # Least-privilege execution & task roles
│   └── ecs.tf                          # ECS cluster, Fargate task definition & service
└── tests/
    ├── conftest.py
    ├── unit/
    │   ├── test_context_layer.py
    │   ├── test_identity_permissions.py
    │   ├── test_budgets.py
    │   ├── test_kill_switch.py
    │   ├── test_audit_chain.py
    │   ├── test_secret_scanner.py
    │   ├── test_policy_engine.py
    │   └── test_git_and_release.py
    ├── integration/
    │   ├── test_ci_runner.py
    │   ├── test_checkpoints_and_rework.py
    │   └── test_policy_blocks_and_faults.py
    └── e2e/
        └── test_three_specs_e2e.py     # All 3 specs processed end to end on isolated repo copies
```

---

## 3. Component Design & Core Interfaces

### 3.1 Context Layer

```python
class DocumentChunk(BaseModel):
    chunk_id: str
    doc_type: Literal["source", "test", "spec", "adr", "catalogue"]
    source_path: str
    symbol_or_heading: str
    start_line: int
    end_line: int
    content: str
    content_hash: str

class Citation(BaseModel):
    chunk_id: str
    source_path: str
    doc_type: str
    start_line: int
    end_line: int
    score: float
    snippet: str

class ContextBundle(BaseModel):
    role: AgentRole
    query: str
    chunks: list[DocumentChunk]
    citations: list[Citation]
    estimated_tokens: int

class ContextRetriever(Protocol):
    def index(self, roots: Sequence[Path]) -> IndexStats: ...
    def retrieve(
        self,
        query: str,
        *,
        role: AgentRole,
        doc_types: set[str] | None = None,
        top_k: int = 8,
        max_tokens: int = 4000,
    ) -> ContextBundle: ...
```

- **Role scoping:** `planner` receives specs + ADRs + catalogue + relevant source; `coder` receives approved plan + source + ADRs; `tester` receives approved plan + diff + existing tests; `reviewer` receives diff + CI report + ADRs + specs; `release_manager` receives spec + approved PR + catalogue + changelog history.
- **Pluggability:** BM25 lexical scoring runs locally with zero external dependencies. The `ContextRetriever` protocol allows swapping in an embedding/hybrid store without touching orchestration.

### 3.2 Control Layer

```python
AgentRole = Literal["planner", "coder", "tester", "reviewer", "release_manager"]

class AgentIdentity(BaseModel):
    role: AgentRole
    service_account: str
    allowed_tools: frozenset[str]
    readable_globs: tuple[str, ...]
    writable_globs: tuple[str, ...]
    allowed_git_ops: frozenset[str]
    can_trigger_release: bool = False

class PermissionGuard:
    def authorize_read(self, role: AgentRole, rel_path: str) -> None: ...
    def authorize_write(self, role: AgentRole, rel_path: str) -> None: ...
    def authorize_tool(self, role: AgentRole, tool: str) -> None: ...
    def authorize_git(self, role: AgentRole, op: str) -> None: ...

class BudgetTracker:
    def check_and_record(
        self, role: AgentRole, model: str, prompt_tokens: int, completion_tokens: int
    ) -> BudgetSnapshot: ...  # Raises BudgetExceededError on cap breach

class KillSwitch:
    def is_engaged(self) -> tuple[bool, str | None]: ...
    def assert_active(self, component: str) -> None: ...  # Raises KillSwitchEngagedError
    def engage(self, reason: str, actor: str) -> None: ...
    def clear(self, actor: str) -> None: ...

class AuditLogger:
    def record(
        self,
        *,
        event_type: str,
        actor: str,
        role: AgentRole | None = None,
        action: str,
        decision: Literal["allow", "deny", "pass", "fail", "halt", "info"],
        details: dict[str, Any],
        citations: list[Citation] | None = None,
    ) -> AuditEntry: ...
    @staticmethod
    def verify_chain(log_path: Path) -> tuple[bool, str | None]: ...

class PolicyEngine:
    def evaluate(self, ctx: PolicyContext) -> PolicyEvaluation: ...
```

**Default agent permission matrix (`policies/permissions.yaml`):**

| Role | Writable paths | Allowed Git ops | Release |
|---|---|---|---|
| `planner` | None (read-only) | `status`, `diff`, `log` | No |
| `coder` | `demo_app/src/**`, `demo_app/pyproject.toml` | `branch`, `status`, `diff`, `add`, `commit` | No |
| `tester` | `demo_app/tests/**` | `status`, `diff`, `add`, `commit` | No |
| `reviewer` | None (read-only) | `status`, `diff`, `log` | No |
| `release_manager` | `releases/**` | `status`, `diff`, `log`, `tag` (post-approval) | Yes (post-approval) |

**Blocking policy rules (`policies/rules.yaml`):**
- `no_secrets_found` — blocks PR approval/merge if secret scanner flags any finding in diff or target workspace.
- `no_coverage_drop` — blocks merge if `new_coverage < baseline_coverage`.
- `sast_no_high_or_critical` — blocks merge on HIGH/CRITICAL `bandit` findings.
- `dependency_vulns_block` — blocks merge on HIGH/CRITICAL vulnerabilities from `pip-audit` (explicitly marked `skipped_offline` when offline, never silently reported as `pass`).
- `lint_clean` — blocks merge on `ruff` failures.
- `budget_within_cap` — blocks run continuation/merge if token or cost cap is exceeded.
- `permission_violations_zero` — blocks merge if any unauthorized tool/path/git access occurred.
- `human_approvals_complete` — requires explicit recorded approval for `plan`, `pr`, and `release` before advancing/merging/releasing.

### 3.3 Orchestration Layer (LangGraph)

```text
index_context
    │
    ▼
planner ──► [HUMAN: approve_plan] ──(revise, <= max)──► planner
                    │ (reject) ──► END (halted)
                    ▼ (approve)
              create_branch
                    │
                    ▼
                  coder ◄─────────────────────────────────────────┐
                    │                                             │
                    ▼                                             │
                 tester                                           │ (rework, <= max_iterations)
                    │                                             │
                    ▼                                             │
                  run_ci (ruff, pytest+cov, bandit, pip-audit,    │
                    │     secret_scanner)                         │
                    ▼                                             │
              evaluate_policy                                     │
                    │                                             │
                    ▼                                             │
                 reviewer ──(changes_requested)───────────────────┘
                    │
                    ▼
                 open_pr
                    │
                    ▼
           [HUMAN: approve_pr] ──(policy blocked)──► coder (or halt)
                    │ (reject) ──► END (halted)
                    ▼ (approve, policies pass)
              merge_branch
                    │
                    ▼
            release_manager
                    │
                    ▼
          [HUMAN: approve_release] ──(reject)──► END (halted)
                    │ (approve)
                    ▼
     build_and_release (image/manifest, SemVer tag, release notes)
                    │
                    ▼
                   END
```

- **Isolation:** Factory runs operate against an isolated git clone/worktree of the target repo inside `.factory/runs/<run_id>/repo`, keeping the main repository clean until approved/merged.
- **Checkpointing:** `langgraph-checkpoint-sqlite` stores run state at `.factory/state/<run_id>.sqlite` so CLI commands (`factory approve ...`) resume paused runs across separate processes.
- **Kill switch:** Checked before every node transition, every LLM call, and every write/CI/release execution.

### 3.4 Execution Layer & LLM Gateway

- **`LLMClient` protocol:**
  - `mode=local` (`MockLLMClient`): deterministic spec-aware generation for `001-priority-filter`, `002-task-comments`, and `003-due-date-overdue` (plus generic fallback). Supports fault injection (`inject_secret`, `drop_coverage`, `exceed_budget`, `force_lint_error`, `force_sast_issue`) for deterministic negative testing.
  - `mode=real` (`RealLLMClient`): reads `FACTORY_LLM_PROVIDER` (`anthropic` or `openai`), `FACTORY_LLM_MODEL`, and API key from env (`ANTHROPIC_API_KEY` or `OPENAI_API_KEY`). No keys stored in repo or Terraform.
- **CI runner (`execution/ci.py`):** executes subprocesses with timeouts and parses structured outputs (`ruff`, `pytest --cov`, `bandit`, `pip-audit`, and built-in `secret_scanner`).
- **Release executor (`execution/release.py`):** computes SemVer bump (`minor` for feature specs, `patch` for fixes), builds `demo_app/Dockerfile` via `docker build` when Docker is available (or writes a deterministic dry-run build manifest with source SHA digest when Docker is unavailable), creates git tag `vX.Y.Z`, and writes `releases/vX.Y.Z/RELEASE_NOTES.md`.

### 3.5 CLI Interface (`factory`)

- `factory index` — index target repo, specs, ADRs, and service catalogue; print counts.
- `factory query "<text>" --role <role>` — retrieve scoped context and print citations.
- `factory run --spec <path> [--mode local|real] [--auto-approve-demo]` — execute workflow until the next human checkpoint (or through completion with `--auto-approve-demo`, logged explicitly as `demo-auto-approver`).
- `factory approve --run-id <id> --checkpoint plan|pr|release --decision approve|reject|revise --actor <name> [--comment "..."]` — resume a paused checkpoint.
- `factory status --run-id <id>` — show stage, pending checkpoint, budget usage, CI and policy summary.
- `factory audit --run-id <id> [--verify]` — print audit entries and verify SHA-256 hash chain.
- `factory kill --reason "<reason>" --actor <name>` / `factory resume-kill --actor <name>` — manage kill switch.

---

## 4. Test Plan

| Tier | File(s) | What is verified |
|---|---|---|
| **Demo app baseline** | `demo_app/tests/test_tasks.py` | CRUD, validation, health check, baseline coverage >= 90% |
| **Unit — Context** | `tests/unit/test_context_layer.py` | AST/heading/YAML chunking, incremental hash skip, citations with valid line ranges, role scoping, token trimming |
| **Unit — Identity** | `tests/unit/test_identity_permissions.py` | Default-deny reads/writes/tools/git ops, path-traversal blocking (`../`), audit entries on allow & deny |
| **Unit — Budgets** | `tests/unit/test_budgets.py` | Per-agent cap, per-run cap, cost calculation, `BudgetExceededError` hard stop |
| **Unit — Kill switch** | `tests/unit/test_kill_switch.py` | Env var trigger, file trigger, clear/resume, immediate halt before next action |
| **Unit — Audit log** | `tests/unit/test_audit_chain.py` | Append-only JSONL hash chain valid on normal writes, detects tampered line or deleted line |
| **Unit — Secrets** | `tests/unit/test_secret_scanner.py` | Catches synthetic test patterns (AWS key format, token prefix, high-entropy string, PEM header) with no real secrets; ignores benign code |
| **Unit — Policy** | `tests/unit/test_policy_engine.py` | Every blocking rule independently triggers `BLOCK` and passes when clean |
| **Unit — Git & Release** | `tests/unit/test_git_and_release.py` | Branch creation, diff generation, commit author `Venugopal A.R.`, SemVer bump, release notes with citations, dry-run manifest |
| **Integration — CI** | `tests/integration/test_ci_runner.py` | Subprocess execution of `ruff`, `pytest --cov`, `bandit`, `secret_scanner`, coverage delta computation |
| **Integration — Orchestration** | `tests/integration/test_checkpoints_and_rework.py` | Pause & resume across all 3 checkpoints with SQLite persistence; `revise` loops back to `planner`; `changes_requested` loops back to `coder` and halts at `max_iterations` |
| **Integration — Policy blocks** | `tests/integration/test_policy_blocks_and_faults.py` | Fault-injected coverage drop blocks merge; fault-injected fake secret blocks merge; budget breach halts run; kill switch mid-run preserves checkpoint |
| **E2E** | `tests/e2e/test_three_specs_e2e.py` | Runs all 3 specs (`001`, `002`, `003`) end-to-end in local mode on isolated git copies; verifies tests pass, coverage >= baseline, policy passes, SemVer tag + release notes created, audit hash chain intact |
| **Static / IaC checks** | CLI & GitHub Actions | `ruff check`, `bandit -r src demo_app`, `pip-audit`, `terraform fmt -check`, `terraform validate`, `checkov -d terraform/` |

---

## 5. Build Sequence (Small Steps, Tests After Each)

1. **Repo bootstrap:** `git init`, `.gitignore`, `.env.example`, `pyproject.toml`, local venv (Python 3.14.6), commit identity `Venugopal A.R.`.
2. **Sample target app & specs:** `demo_app/` + baseline tests + `specs/001..003` + `catalogue/services.yaml` + `docs/adrs/`. Run `demo_app` tests with coverage.
3. **Control layer:** `policies/*.yaml`, `identity.py`, `budget.py`, `kill_switch.py`, `audit.py`, `policy.py` + unit tests.
4. **Context layer:** `indexer.py`, `retriever.py`, `service.py` + unit tests.
5. **Execution layer & LLM gateway:** `secret_scanner.py`, `git_ops.py`, `workspace_writer.py`, `ci.py`, `release.py`, `llm/{base,mock_client,real_client}.py` + unit & CI integration tests.
6. **Orchestration layer & CLI:** `state.py`, `agents.py`, `nodes.py`, `graph.py`, `cli.py` + checkpoint, rework, policy-block, and 3-spec E2E tests.
7. **Container, CI & Terraform:** `Dockerfile`, `demo_app/Dockerfile`, `.github/workflows/ci.yml`, `terraform/*.tf` + validation (`terraform validate`, `checkov` — see Section 6).
8. **Docs & final verification:** `docs/architecture.md`, `README.md`, full suite test/lint/SAST pass, clean commit history check (no co-authors or generator lines).

---

## 6. Environment Notes & Open Items Before Starting

Detected in this environment:
- **Available:** Python `3.14.6` (recommended for `.venv`), Python `3.15.2`, `git`, `gh`, `pip3`.
- **Not currently installed locally:** `docker`, `terraform`, `checkov`, `ruff`, `pytest`, `bandit`, `pip-audit` (`ruff`, `pytest`, `pytest-cov`, `bandit`, `pip-audit` will be installed inside the project `.venv`).

Please confirm:
1. Approve this `PLAN.md` (or request changes to layout, stack, or scope).
2. Should I install `terraform` and `checkov` locally (e.g., `checkov` in `.venv` or separate venv, `terraform` via Homebrew) so I can run `terraform validate` and `checkov` directly on this machine, or only configure them for GitHub Actions?
3. What git email should I use for local commits as `Venugopal A.R.`? (Default from global config is `venugopal.ar@gmail.com`.)
