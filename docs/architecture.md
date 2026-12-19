# Architecture — `ai-software-factory`

> **Classification:** Production-grade reference build. Not deployed to live infrastructure.

## System Thesis

Unbounded coding agents collapse retrieval, workflow control, tool side effects, and security enforcement into a single probabilistic loop. That shape fails under enterprise audit, separation-of-duties mandates, and incident containment. This reference build enforces a strict separation between **probabilistic generation** (model calls inside role-scoped boundaries) and **deterministic control** (identity, budgets, kill switch, CI scanners, policy gates, and hash-chained audit records).

Agents propose; deterministic gates verify; accountable humans authorize progression at plan, pull request, and release boundaries.

---

## Four-Layer Architecture

```mermaid
flowchart TB
    subgraph L1["1. Context Layer"]
        IDX["AST / Heading / YAML Indexer (SHA-256 cache)"]
        RET["BM25 Retriever (pluggable protocol)"]
        CTX["Role-Scoped Context Service + Citations"]
        IDX --> RET --> CTX
    end

    subgraph L2["2. Orchestration Layer (LangGraph + SQLite Checkpointer)"]
        PL["planner"] --> CP1["HUMAN: approve_plan"]
        CP1 -- "revise (bounded)" --> PL
        CP1 -- "reject" --> HALT1["END (halted)"]
        CP1 -- "approve" --> BR["create_branch"]
        BR --> CD["coder"]
        CD --> TS["tester"]
        TS --> CI["run_ci (deterministic)"]
        CI --> PE["evaluate_policy (deterministic)"]
        PE --> RV["reviewer"]
        RV -- "changes_requested (<= max_iter)" --> CD
        RV --> PR["open_pr"]
        PR --> CP2["HUMAN: approve_pr"]
        CP2 -- "policy failed" --> BLK["END (blocked_by_policy)"]
        CP2 -- "reject" --> HALT2["END (halted)"]
        CP2 -- "approve + pass" --> MG["merge_branch"]
        MG --> RM["release_manager"]
        RM --> CP3["HUMAN: approve_release"]
        CP3 -- "reject" --> HALT3["END (halted)"]
        CP3 -- "approve" --> REL["build_and_release"]
    end

    subgraph L3["3. Execution Layer"]
        GIT["Isolated Git Workspace"]
        WR["Permission-Guarded Writer"]
        SCAN["ruff / pytest+cov / bandit / pip-audit / secret_scanner"]
        PKG["OCI Build or Dry-Run Manifest + SemVer Tag + Notes"]
    end

    subgraph L4["4. Control Layer (Fail-Closed)"]
        ID["Per-Agent Identity & Default-Deny RBAC"]
        BD["Token & USD Cost Budgets"]
        KS["Kill Switch (env + file)"]
        AU["SHA-256 Hash-Chained JSONL Audit Log"]
        PO["Declarative Policy Engine"]
    end

    CTX -. "cited bundles" .-> PL
    CTX -. "cited bundles" .-> CD
    CTX -. "cited bundles" .-> TS
    CTX -. "cited bundles" .-> RV
    CTX -. "cited bundles" .-> RM

    CD --> WR --> GIT
    TS --> WR
    CI --> SCAN
    REL --> PKG

    ID -. "authorize" .-> WR
    ID -. "authorize" .-> GIT
    ID -. "authorize" .-> PKG
    BD -. "cap check" .-> L2
    KS -. "assert active" .-> L2
    KS -. "assert active" .-> L3
    PO -. "gate" .-> PE
    PO -. "gate" .-> MG
    L1 -. "log" .-> AU
    L2 -. "log" .-> AU
    L3 -. "log" .-> AU
```

### Layer Contracts and Blast-Radius Boundaries

1. **Context Layer (`src/factory/context/`)** — Indexes four artifact classes: target source/tests, feature specs, ADRs, and the service catalogue. Retrieval is scoped per role (`release_manager` cannot pull raw source diffs unnecessarily; `coder` cannot query release credentials) and trimmed to an explicit token ceiling. Every retrieved chunk carries a line-bounded `Citation` stored in both the workflow artifact and the audit record. Swapping BM25 for hybrid vector search requires implementing only `ContextRetriever`.
2. **Orchestration Layer (`src/factory/orchestration/`)** — Encapsulates state transitions in a compiled LangGraph `StateGraph` backed by SQLite checkpointing so human approvals survive process boundaries. State contains strictly JSON-serializable artifacts; live handles and credentials remain outside checkpoint state. Every rework loop is explicitly bounded (`max_iterations`) to prevent silent cost amplification.
3. **Execution Layer (`src/factory/execution/`)** — Runs exclusively inside an isolated per-run Git clone (`.factory/runs/<run_id>/repo`) on a feature branch. File mutations pass path normalization, traversal rejection, protected-glob exclusion, role write-glob checks, and file-size caps. Static analysis, coverage comparison, dependency auditing, and secret detection run as deterministic subprocesses/scanners. Release artifacts are immutable tags paired with either a real Docker build or a deterministic SHA-256 build manifest.
4. **Control Layer (`src/factory/control/`)** — Operates fail-closed across all layers:
   - **Identity/RBAC:** Five distinct service accounts (`svc-factory-planner` through `svc-factory-release`). Protected paths (`policies/**`, `.github/**`, `terraform/**`, `.factory/audit/**`, `.env*`) are immutable to every agent role.
   - **Budgets:** Pre-commit accounting enforces both per-role and per-run token and USD ceilings. Breaches raise `BudgetExceededError` immediately and emit a `halt` audit record.
   - **Kill Switch:** Checked at node entry, LLM invocation, file write, Git execution, CI execution, and release execution. Supports environment (`FACTORY_KILL_SWITCH=1`) and persistent file (`.factory/KILL_SWITCH`) engagement.
   - **Tamper-Evident Audit Log:** Append-only JSONL with canonical SHA-256 hash chaining (`prev_hash` -> `entry_hash`). Deletion or in-place mutation invalidates verification via `AuditLogger.verify_chain`.
   - **Policy Engine:** Non-overridable blocking gates (`no_secrets_found`, `no_coverage_drop`, `lint_clean`, `unit_tests_pass`, `sast_no_high_or_critical`, `dependency_vulns_block`, `budget_within_cap`, `permission_violations_zero`, `human_approvals_complete`). Even a human approving the PR checkpoint cannot force a merge while a blocking rule fails.

---

## Architecture Decision Records

| ADR | Decision | Key Trade-off |
|---|---|---|
| [ADR-0001](adrs/0001-four-layer-architecture.md) | Four-layer separation | Higher schema verbosity vs. strict audit and blast-radius boundaries |
| [ADR-0002](adrs/0002-langgraph-orchestration.md) | LangGraph + SQLite over Temporal | Zero external daemon for local evaluation vs. Temporal's multi-day distributed SLA |
| [ADR-0003](adrs/0003-deterministic-control-plane.md) | Deterministic gates + hash-chained audit | Local JSONL needs WORM replication (e.g., S3 Object Lock) for regulatory retention |
| [ADR-0004](adrs/0004-least-privilege-agent-identities.md) | Least-privilege per-agent identities | Separate `coder`/`tester` writes prevent self-grading at the cost of extra handoff |
| [ADR-0005](adrs/0005-mock-and-real-llm-gateway.md) | Dual-mode LLM gateway | Deterministic offline fixtures cannot prove real-model prompt robustness |
| [ADR-0006](adrs/0006-ecs-fargate-target.md) | AWS ECS Fargate over EKS | Lower operational overhead and tighter Checkov baseline vs. Kubernetes ecosystem breadth |

---

## AWS Reference Topology (`terraform/`)

The Terraform stack defines an isolated, egress-constrained single-region environment (validated statically; never applied by this build):

- **Networking:** Dedicated VPC, two private subnets (`map_public_ip_on_launch = false`), locked-down default security group, VPC Flow Logs to encrypted CloudWatch Logs, S3 gateway endpoint, and four interface endpoints (`ecr.api`, `ecr.dkr`, `logs`, `secretsmanager`). Note that outbound calls to external LLM provider APIs in `real` mode require adding a controlled egress proxy, NAT Gateway, or AWS PrivateLink/Bedrock endpoint—intentionally omitted here to avoid accidental public egress.
- **Identity & Encryption:** Rotating customer-managed KMS key encrypting ECR, CloudWatch Logs, VPC Flow Logs, and Secrets Manager. Separate `ecs_execution` (image pull, logs, single-secret read) and `ecs_task` (log stream write only) roles.
- **Compute & Supply Chain:** ECS Cluster with Container Insights enabled, Fargate task running non-root (`1000:1000`), `readonlyRootFilesystem = true`, `capabilities.drop = ["ALL"]`, `enable_execute_command = false`, `assign_public_ip = false`, immutable KMS-encrypted ECR repositories with scan-on-push, and an empty Secrets Manager shell (zero secret material in code or Terraform state).

---

## Risk Register

| Risk | Likelihood | Impact | Mitigation in Build | Residual Action Before Live Use |
|---|---|---|---|---|
| **Prompt injection via repo/spec content** | Medium | High | Default-deny path RBAC, protected globs, no direct shell tool for LLM, deterministic CI/secret/policy gates | Add prompt-injection classifier and isolated ephemeral container sandboxes per run |
| **Hallucinated tests masking broken logic** | Medium | High | Separate `coder` and `tester` identities, coverage floor, mandatory human PR review | Add mutation testing (e.g., `mutmut`) and property-based contract tests |
| **Audit log tampering on local disk** | Low | High | SHA-256 hash chain detects edits/deletions | Ship entries asynchronously to S3 Object Lock (WORM) or immutable SIEM |
| **Runaway retry / token spend** | Medium | Medium | Bounded `max_iterations`, per-role & per-run token/USD hard caps, kill switch | Wire CloudWatch billing alarms and provider-side spend limits |
| **Secret leakage into Git or logs** | Low | Critical | Pre-merge regex + entropy scanner, `.gitignore`, empty Secrets Manager shell, redacted previews | Enable GitHub Push Protection and KMS-encrypted log redaction pipeline |
| **Dependency supply-chain CVE** | Medium | High | `pip-audit` in CI runner and GitHub Actions, immutable ECR tags, scan-on-push | Pin transitive hashes (`pip-compile --generate-hashes`) and generate SBOMs |
| **Offline `pip-audit` false comfort** | Medium | Medium | Explicitly records `skipped_offline` (never `pass`) when network is unavailable | Enforce `--strict` `pip-audit` in networked CI runners |
| **Single-human bottleneck / rubber-stamping** | High | Medium | Structured concise checkpoint payloads with policy status, citations, and diff size | Enforce distinct reviewer vs. release approver roles and branch protection |

---

## Cost Model (Illustrative Estimates)

### 1. Per-Run LLM Spend (Reference Pricing in `policies/budgets.yaml`)

Each successful single-pass run (no rework) consumes roughly **5,070 tokens** in mock telemetry (`3,250` prompt / `1,820` completion across all 5 roles). Real-world runs with full file context typically consume **15k–45k tokens** per feature spec:

| Mode / Model Tier | Est. Tokens / Run | Est. Cost / Run | 500 Runs / Month | Hard Cap (`budgets.yaml`) |
|---|---|---|---|---|
| Local Mock (`mock-factory-v1`) | ~5,070 | `$0.00` actual | `$0.00` | `40,000` tok / `$1.50` |
| Mid-tier (`gpt-4o-mini` class) | ~30,000 | `$0.01–$0.02` | `$5–$10` | `$1.50` / run |
| Frontier (`claude-sonnet-4-5` class) | ~30,000 | `$0.15–$0.35` | `$75–$175` | `$1.50` / run |

With `max_iterations = 2` and a `$1.50` per-run hard cap, worst-case monthly spend for 500 pathological runs is deterministically bounded at `$750` even before provider-side rate caps.

### 2. AWS Infrastructure Baseline (`us-east-1`, On-Demand, Indicative)

| Component | Sizing | Est. Monthly Cost | Notes |
|---|---|---|---|
| ECS Fargate (`0.5 vCPU`, `1 GiB`) | 1 always-on task | ~`$18–$22` | Drops to `< $2` if scheduled as ephemeral RunTask jobs |
| VPC Interface Endpoints (4x, 2 AZs) | `ecr.api`, `ecr.dkr`, `logs`, `secretsmanager` | ~`$58` | Dominant fixed cost; share endpoints across services in a hub VPC |
| KMS Customer-Managed Key | 1 rotating CMK | `$1` + API calls | Minimal |
| Secrets Manager | 1 secret shell | `$0.40` | Plus API call volume |
| ECR (2 repos) | ~2 GB retained images | ~`$0.20` | Untagged lifecycle expires at 14 days |
| CloudWatch Logs + Flow Logs | 365-day retention (~5 GB/mo) | ~`$3–$8` | Tune retention tiering (Standard -> Infrequent Access / S3) |
| **Total baseline** | Always-on reference | **~$80–$90 / mo** | **~$25 / mo** if sharing existing org VPC endpoints & ephemeral tasks |

**Cost Optimization Levers:** Run the factory as event-driven Fargate tasks (triggered by issue/PR webhooks) rather than an idle service; share VPC interface endpoints across platform workloads; tier non-audit logs to lower-cost storage after 30 days; route low-risk tasks (`release_manager` notes, lint fixes) to smaller models while reserving frontier models for `planner` and `reviewer`.
