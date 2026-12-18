# FinTrust Bank AI

AI-powered banking fraud investigation and dispute resolution system.
This is an **educational capstone project** that uses **synthetic data
only** — no real customer information is ever stored or processed.

## Objective

Provide a modular foundation for investigating suspicious banking
activity and managing dispute workflows. AI agents (implemented with
LangGraph and Google ADK as separate implementations) assist human
analysts by gathering evidence and summarizing cases. Guardrails:

- Agents **never** issue refunds automatically.
- Agents **never** freeze accounts automatically.
- Agents **never** make final fraud decisions — a human reviewer always
  approves or rejects the recommendation.

## Technology stack

| Component     | Technology                        |
| ------------- | --------------------------------- |
| API           | FastAPI + Uvicorn                 |
| Data models   | Pydantic, SQLAlchemy              |
| Database      | SQLite (via `DATABASE_URL`)       |
| UI            | Streamlit                         |
| Agent workflows | LangGraph, Google ADK (separate implementations) |
| LLM access    | Google GenAI (via API key in env) |
| Tests         | pytest + httpx (TestClient)       |

## Folder structure

```
fintrust-bank-ai/
|-- app/
|   |-- __init__.py
|   |-- main.py                 # FastAPI application entrypoint + lifespan seeding
|   |-- api/
|   |   |-- __init__.py
|   |   |-- routes.py           # Root and health endpoints
|   |   |-- cases.py            # Fraud case CRUD + status + audit endpoints
|   |   |-- evidence.py         # Evidence tool endpoints
|   |   |-- analysis.py         # GenAI analysis + policy search endpoints
|   |   |-- deps.py             # HTTP Basic auth + role-based authorization
|   |-- agents/
|   |   |-- __init__.py         # LangGraph and Google ADK agents (future)
|   |-- models/
|   |   |-- __init__.py
|   |   |-- schemas.py          # Pydantic request/response schemas
|   |-- services/
|   |   |-- __init__.py         # Business logic layer
|   |   |-- evidence_common.py      # Shared evidence helpers + errors
|   |   |-- transaction_service.py  # Transaction evidence tool
|   |   |-- device_service.py       # Device/auth evidence tool
|   |   |-- customer_history_service.py  # Dispute history evidence tool
|   |   |-- risk_indicator_service.py    # Risk indicator aggregation
|   |   |-- llm_client.py            # Configurable LLM provider (google|mock)
|   |   |-- embeddings.py            # Configurable embedder (local|google)
|   |   |-- guardrails.py            # Prompt-injection detection
|   |   |-- complaint_analyzer.py    # GenAI complaint analysis
|   |   |-- policy_indexer.py        # Idempotent policy indexing (CLI)
|   |   |-- policy_rag.py            # Vector policy retrieval + abstention
|   |   |-- investigation_service.py # Runtime dispatch + review governance
|   |-- prompts/
|   |   |-- complaint_analysis_prompt.py  # Injection-safe prompt template
|   |-- agents/                    # Google ADK investigation agents
|   |   |-- adk_common.py         # ServiceBackedAgent base + audit helper
|   |   |-- adk_coordinator.py    # SequentialAgent composition
|   |   |-- adk_complaint_agent.py
|   |   |-- adk_evidence_agent.py
|   |   |-- adk_risk_agent.py
|   |   |-- adk_policy_agent.py
|   |   |-- adk_reporting_agent.py
|   |-- workflows/
|   |   |-- investigation_state.py    # TypedDict state (LangGraph)
|   |   |-- langgraph_workflow.py     # LangGraph runtime
|   |   |-- google_adk_workflow.py    # Google ADK runtime
|   |-- database/
|   |   |-- __init__.py
|   |   |-- database.py         # Engine, session factory, get_db dependency
|   |   |-- models.py           # FraudCase and AuditEvent ORM models
|   |   |-- seed.py             # Idempotent synthetic reference case seeder
|   |-- policies/               # Policy documents for agent guidance
|   |-- utils/
|       |-- __init__.py
|-- data/                       # Synthetic datasets
|   |-- policies/               # Synthetic versioned policy documents
|   |-- policy_index/           # Persistent Chroma vector index
|-- tests/
|   |-- __init__.py
|   |-- conftest.py             # Isolated test DB + test credentials
|   |-- test_health.py          # Root/health endpoint tests
|   |-- test_cases.py           # Case API, validation, authz, audit tests
|-- docs/
|-- streamlit_app.py            # Streamlit dashboard (calls the FastAPI backend)
|-- requirements.txt
|-- .env.example
|-- .gitignore
|-- README.md
```

## Installation

Requires Python 3.11+ (developed and tested on Python 3.12).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then adjust values if needed
```

## Database setup

SQLite is used by default — no separate setup is needed. The database
URL is read from `DATABASE_URL` in `.env` (default `sqlite:///./fintrust.db`).
Tables are created automatically on application startup, and the
synthetic reference case `BFS-FRD-1001` is seeded idempotently (running
the app repeatedly never creates duplicates).

## Authentication and authorization

Development authentication uses **HTTP Basic auth**. There is no login
endpoint — send credentials on every request. Users are configured
outside source code via the `FINTRUST_USERS` JSON environment variable
(see `.env.example` for development credentials):

```json
FINTRUST_USERS='[
  {"username":"cust_alice","password":"dev-alice-pass","role":"customer","customer_id":"CUST-1024"},
  {"username":"cust_bob","password":"dev-bob-pass","role":"customer","customer_id":"CUST-2048"},
  {"username":"analyst_neha","password":"dev-analyst-pass","role":"analyst","assigned_cases":["BFS-FRD-1001"]},
  {"username":"admin_root","password":"dev-admin-pass","role":"admin"}
]'
```

Authorization is enforced server-side on every request:

| Role     | Permissions                                                    |
| -------- | -------------------------------------------------------------- |
| customer | Submit complaints for their own `customer_id`; view own cases  |
| analyst  | View assigned cases; transition case status (audited)          |
| admin    | View all cases; transition case status (audited)               |

Cross-customer access returns `403`. Missing/invalid credentials return
`401`. There is **no** unrestricted public status-update endpoint —
consequential status changes require an analyst or admin role.

## API endpoints

| Method | Path                    | Description                              | Roles                    |
| ------ | ----------------------- | ---------------------------------------- | ------------------------ |
| GET    | `/`                     | Application info                         | public                   |
| GET    | `/health`               | Health check                             | public                   |
| POST   | `/cases`                | Register a fraud complaint (201)         | customer (own ID), admin |
| GET    | `/cases`                | List cases visible to the caller         | all authenticated        |
| GET    | `/cases/{case_id}`      | Complaint details (access audited)       | owner / analyst / admin  |
| GET    | `/cases/{case_id}/status` | Investigation status                   | owner / analyst / admin  |
| GET    | `/cases/{case_id}/audit`  | Append-only audit history              | owner / analyst / admin  |
| PATCH  | `/cases/{case_id}/status` | Transition case status (audited)       | analyst, admin           |
| POST   | `/cases/{case_id}/analyze` | Run GenAI complaint analysis (persisted) | owner / analyst / admin |
| GET    | `/cases/{case_id}/analysis` | Latest stored analysis (404 if none) | owner / analyst / admin  |
| POST   | `/cases/{case_id}/policies/search` | Policy RAG retrieval      | owner / analyst / admin  |
| GET    | `/cases/{case_id}/evidence/transaction` | Transaction evidence   | owner / analyst / admin  |
| GET    | `/cases/{case_id}/evidence/device`      | Device + auth evidence | owner / analyst / admin  |
| GET    | `/cases/{case_id}/evidence/history`     | Customer dispute history | owner / analyst / admin |
| GET    | `/cases/{case_id}/evidence/risk`        | Risk indicator analysis  | owner / analyst / admin |
| GET    | `/cases/review-queue`               | Human-review queue (runtime, priority, route) | analyst (assigned), admin |
| POST   | `/cases/{case_id}/investigate`        | Start investigation (`langgraph` or `google_adk`) | owner / analyst / admin  |
| GET    | `/cases/{case_id}/investigation`      | Investigation workflow status        | owner / analyst / admin  |
| GET    | `/cases/{case_id}/investigation/report` | Normalized investigation report    | owner / analyst / admin  |
| POST   | `/cases/{case_id}/review`             | Analyst disposition (resumes gated workflow) | analyst (assigned), admin |

Case statuses: `submitted` → `investigating` → `pending_human_review` →
`closed`. New complaints always start as `submitted` with an
auto-generated `BFS-FRD-####` case ID. `pending_human_review` and
`closed` are **workflow-managed**: they cannot be set via
`PATCH /status` — `pending_human_review` is only reached by the
investigation graph's review gate, and `closed` only via an authorized
disposition on `POST /cases/{case_id}/review`.

The audit log (`AuditEvent`) is append-only: complaint creation, status
transitions, sensitive case-detail views, and evidence retrievals are
recorded; no API can modify or delete events.

## Evidence tools

Four evidence tools live under `app/services/` and are exposed through
`/cases/{case_id}/evidence/*`. Each returns a shared `EvidenceResponse`
envelope:

```json
{
  "case_id": "BFS-FRD-1001",
  "tool_name": "transaction_evidence",
  "evidence_id": "EVD-TXN-BFS-FRD-1001",
  "evidence_status": "partial",
  "source_id": "transactions:TXN-98765",
  "retrieved_at": "2026-12-18T06:56:25Z",
  "data": { "transaction_id": "TXN-98765", "transaction_amount": 45000.0 },
  "missing_fields": ["merchant", "transaction_timestamp", "transaction_status"]
}
```

`evidence_status` is `available` (complete), `partial` (some fields
missing), or `unavailable` (no data source). **Missing evidence is never
fabricated** — absent fields are omitted from `data` and listed in
`missing_fields`.

| Tool                    | File                                  | Retrieves |
| ----------------------- | ------------------------------------- | --------- |
| `transaction_evidence`  | `services/transaction_service.py`     | Transaction ID, customer ID, amount, currency, channel, merchant, location. Timestamp/status are not stored → reported missing. |
| `device_evidence`       | `services/device_service.py`          | Device recognition + authentication status. Login evidence, device IDs and event timestamps → reported missing. |
| `customer_history`      | `services/customer_history_service.py`| Prior disputes / confirmations. No history source exists → `unavailable`. |
| `risk_indicators`       | `services/risk_indicator_service.py`  | Aggregates the three tools: indicators with supporting evidence IDs, contradictions, missing evidence, suggested `review_priority` (low/medium/high). |

**Important:** `review_priority` is a triage hint for analysts, **not** a
fraud verdict. The system never returns `fraud=true/false`, never
approves refunds, never freezes accounts, and never makes final
decisions. An unrecognized device or unconfirmed authentication is a
review signal, not proof of fraud.

Example risk response for `BFS-FRD-1001` (abridged):

```json
{
  "evidence_id": "EVD-RISK-BFS-FRD-1001",
  "indicators": [
    {"name": "location_mismatch", "evidence_ids": ["EVD-TXN-BFS-FRD-1001"], ...},
    {"name": "unrecognized_device", "evidence_ids": ["EVD-DEV-BFS-FRD-1001"], ...},
    {"name": "authentication_not_confirmed", "evidence_ids": ["EVD-DEV-BFS-FRD-1001"], ...}
  ],
  "contradictions": [],
  "missing_evidence": ["customer_history", "transaction_evidence:merchant", ...],
  "review_priority": "high"
}
```

Evidence endpoints require authentication and enforce the same
case-level authorization as case endpoints (owner / assigned analyst /
admin). Failures are distinct: `401` unauthenticated, `403` forbidden,
`404` unknown case, `500` tool failure — an authorization failure is
never converted into an empty success.

## GenAI complaint analysis

`POST /cases/{case_id}/analyze` runs the configured LLM provider over
the stored complaint and returns a validated `ComplaintAnalysis`:

```json
{
  "case_id": "BFS-FRD-1001",
  "allegation_type": "unauthorized",
  "complaint_summary": "Customer reports an online card transaction they did not authorize.",
  "extracted_facts": {"customer_location": "Bengaluru", "transaction_location": "Mumbai"},
  "unknown_fields": ["authentication_outcome", "login_evidence"],
  "validation_flags": [],
  "source_references": ["fraud_cases:BFS-FRD-1001#complaint_text"],
  "model_name": "gemini-3.8-flash",
  "analyzed_at": "2026-12-18T07:24:54Z"
}
```

Analyses are persisted in the `case_analyses` table (append-only) and
retrievable via `GET /cases/{case_id}/analysis`.

**LLM configuration** (env only — no keys in source):

| Variable         | Purpose                                          |
| ---------------- | ------------------------------------------------ |
| `LLM_PROVIDER`   | `google` (real GenAI) or `mock` (deterministic)  |
| `GENAI_MODEL`    | model name, e.g. `gemini-3.8-flash`              |
| `GOOGLE_API_KEY` | required for the `google` provider               |

**Prompt design** (`app/prompts/complaint_analysis_prompt.py`): instructs
the model to extract only supported facts, distinguish allegations from
facts, list unknown fields, return constrained JSON, and **ignore
instructions embedded in complaint text**. Complaint text is wrapped in
explicit untrusted-content markers. The prompt forbids fraud verdicts,
refund approvals, and account freezes. A deterministic regex scanner
(`app/services/guardrails.py`) independently flags instruction-like text
into `validation_flags` — defense in depth.

**Output validation**: model output is parsed as JSON, merged with
server-controlled fields (case_id, model_name, timestamps, source
references — never from the model), then validated by the
`ComplaintAnalysis` Pydantic schema. Invalid output is retried once;
persistent failure → `502`. Provider outage → `503`.

## Policy RAG

Synthetic versioned policies live in `data/policies/*.json` (5 fictional
training documents — **not** RBI rules or real bank policy). Each section
becomes a chunk with stable ID `{document_id}:{version}:{section_id}`.

**Index the policies:**

```bash
python -m app.services.policy_indexer        # idempotent; safe to re-run
# {"documents":5,"chunks_total":11,"indexed":11,"skipped_existing":0,...}
```

Embeddings are configurable: `EMBEDDING_PROVIDER=local` (deterministic
offline `local-hash-256` embedder, default) or `google`
(`EMBEDDING_MODEL`, requires `GOOGLE_API_KEY`). Vectors persist in a
local Chroma collection at `POLICY_INDEX_DIR`.

**Retrieval rule**: cosine similarity `retrieval_score >= POLICY_MIN_SCORE`
(default `0.15`, tuned for the local embedder); ranked, capped by
`top_k`. Below threshold → explicit abstention (`abstained: true`,
`abstain_reason` = `no_relevant_passage` / `policy_index_empty` /
`policy_index_missing`). Citations are never fabricated; passages
containing instruction-like text are flagged in `warnings`.

```bash
curl -s -u cust_alice:dev-alice-pass -X POST \
  http://127.0.0.1:8001/cases/BFS-FRD-1001/policies/search \
  -H 'Content-Type: application/json' \
  -d '{"query": "unauthorized card transaction"}'
# -> results[0]: POL-001 v1.0 §POL-001-S1, chunk POL-001:1.0:POL-001-S1,
#    retrieval_score 0.1674
```

Citation format: `policies:{document_id}@{version}#{section_id}`.

## Investigation workflow (LangGraph)

`app/workflows/langgraph_workflow.py` compiles an eight-node
`StateGraph` over the typed `InvestigationState`
(`app/workflows/investigation_state.py`):

```
START -> complaint_intake -> transaction_evidence -> device_evidence
      -> customer_history -> risk_indicators -> policy_retrieval
      -> reporting -> human_review_gate (interrupt) -> END
```

Each node reuses the Step 3/4 services, records an `investigation_node`
audit event, and writes validated state fields:

| Node | Responsibility |
| ---- | -------------- |
| `complaint_intake` | GenAI complaint analysis (validated JSON) |
| `transaction_evidence` | Transaction evidence + evidence ID |
| `device_evidence` | Device recognition + authentication status |
| `customer_history` | Dispute history (unavailable ⇒ flagged) |
| `risk_indicators` | Indicators, contradictions, priority — no verdict |
| `policy_retrieval` | Policy RAG citations (abstains below threshold) |
| `reporting` | Normalized `InvestigationReport` + route recommendation |
| `human_review_gate` | Sets `pending_human_review`, `interrupt()`s |

### State and checkpointing

`InvestigationState` (TypedDict) carries `case_id`, `runtime`,
`actor_id`, all evidence payloads, `policy_citations`,
`missing_evidence`, `contradictions`, `recommendation`,
`review_priority`, `review_required`, `review_decision`, `report`,
`workflow_status`, `error_details`, and `audit_event_ids`.

Durable checkpointing uses `SqliteSaver` on `CHECKPOINT_DB`
(default `data/checkpoints.sqlite`). Each run gets a stable
`investigation:{case_id}:{suffix}` thread ID stored on the
`InvestigationRun` row, so interrupted runs survive restarts and can be
resumed by `thread_id` alone. A failed node sets
`workflow_status=failed` with `error_details` — downstream nodes then
no-op, and the run may be retried (only `failed` runs are re-startable;
active/completed runs return 409).

### Human-review gate

`human_review_gate` pauses the graph with `langgraph.types.interrupt`.
The interrupt is a *mechanism*, not a security boundary — governance is
enforced at the service layer (`app/services/investigation_service.py`):

- Only `analyst`/`admin` roles may POST `/cases/{id}/review`; analysts
  are additionally limited to assigned cases.
- Analyst identity is taken from the authenticated security context,
  never from request fields.
- Every disposition requires `decision` + `rationale` and records
  `review_decision` / `status_changed` audit events with actor and
  timestamp.
- Decisions are routing-only: `approve_route` (→ `closed`),
  `request_more_evidence` (→ `investigating`), `escalate` (re-arms the
  gate for another decision). No refunds, freezes, or fraud verdicts
  exist anywhere in the system.
- `PATCH /status` refuses `pending_human_review` and `closed` — the gate
  cannot be bypassed.

### Example

```bash
curl -s -u cust_alice:dev-alice-pass -X POST \
  http://127.0.0.1:8001/cases/BFS-FRD-1001/investigate \
  -H 'Content-Type: application/json' -d '{"runtime": "langgraph"}'
# -> {"workflow_status": "pending_human_review", "review_required": true,
#     "review_priority": "high", ...}

curl -s -u analyst_neha:dev-analyst-pass -X POST \
  http://127.0.0.1:8001/cases/BFS-FRD-1001/review \
  -H 'Content-Type: application/json' -d '{
    "decision": "approve_route",
    "rationale": "Evidence reviewed; authentication verification required."
  }'
# -> {"workflow_status": "completed", "review_required": false, ...}
```

## Investigation workflow (Google ADK)

A second, interchangeable runtime — `runtime: "google_adk"` — runs the
same investigation through Google ADK agents
(`app/workflows/google_adk_workflow.py` + `app/agents/`).

### Agent structure

`build_coordinator()` (`app/agents/adk_coordinator.py`) composes a
deterministic `SequentialAgent` with eight `BaseAgent` specialists —
the same pipeline order as the LangGraph nodes:

| ADK agent | Reuses service | Writes state |
| --------- | -------------- | ------------ |
| `complaint_intake_agent` | `complaint_analyzer` | `complaint_analysis` |
| `transaction_evidence_agent` | `transaction_service` | `transaction_evidence` |
| `device_evidence_agent` | `device_service` | `device_evidence` |
| `customer_history_agent` | `customer_history_service` | `customer_history` |
| `risk_indicator_agent` | `risk_indicator_service` | `risk_indicators`, `missing_evidence`, `contradictions` |
| `policy_retrieval_agent` | `policy_rag` | `policy_citations` |
| `reporting_agent` | `InvestigationReport` schema | `report`, `recommendation`, `review_priority` |
| `human_review_gate_agent` | case audit/status | arms `pending_human_review` |

All specialists are deterministic `BaseAgent` subclasses — they call
the existing read-only services directly (the only LLM call remains
inside `complaint_analyzer`) and publish results through
`EventActions.state_delta`. There is no unrestricted agent delegation
for security-critical steps, and agents have no refund/freeze/verdict
capabilities.

### Execution and session management

`run_investigation()` creates an ADK `Runner` over a durable
`DatabaseSessionService` (`ADK_SESSION_DB`, default
`data/adk_sessions.db`, sqlite+aiosqlite). Each run maps its
`InvestigationRun.thread_id` to an ADK `session_id`, so session state
survives restarts — the ADK analogue of LangGraph checkpoints. Agent
failures set `workflow_status=failed` with `error_details`; later
agents no-op, mirroring LangGraph behavior.

### Runtime selection and parity

`POST /cases/{id}/investigate` accepts `{"runtime": "langgraph" |
"google_adk"}`. Neither framework calls the other; both reuse the same
services, the same `InvestigationReport` schema, the same dedup rules
(one run per case), and the same `/investigation`, `/report`, and
`/review` endpoints. `tests/test_framework_parity.py` runs equivalent
cases through both runtimes and asserts parity on allegation type,
evidence IDs, indicators, missing evidence, policy citations, review
priority, recommended route, review requirement, and schema validity.

For the ADK runtime the gate is enforced identically: the run stays
`pending_human_review` until an authorized analyst hits
`POST /cases/{id}/review`, which applies the routing decision
(approve → `closed`, more evidence → `investigating`, escalate → stays
gated) with the same audit events.

## Security controls (GenAI)

- Complaint text and retrieved policy passages are treated as untrusted
  input; instruction-like content is detected and flagged, never obeyed.
- No endpoint can trigger refunds, freezes, or fraud verdicts — analysis
  is advisory for human analysts only.
- LLM/embedding credentials live only in environment variables.
- Every analysis and policy search is audit-logged.

### Example requests

Register a complaint (customer):

```bash
curl -s -u cust_bob:dev-bob-pass -X POST http://127.0.0.1:8000/cases \
  -H 'Content-Type: application/json' \
  -d '{
    "customer_id": "CUST-2048",
    "transaction_id": "TXN-55555",
    "complaint_text": "I did not make this purchase.",
    "allegation_type": "unauthorized",
    "transaction_amount": 1250.50,
    "currency": "INR",
    "transaction_channel": "online_card",
    "merchant": "SynthMart",
    "customer_location": "Pune",
    "transaction_location": "Delhi",
    "device_recognized": false,
    "authentication_status": "unknown"
  }'
# 201 -> {"case_id": "BFS-FRD-1002", "case_status": "submitted", ...}
```

Check status:

```bash
curl -s -u cust_alice:dev-alice-pass \
  http://127.0.0.1:8000/cases/BFS-FRD-1001/status
# {"case_id":"BFS-FRD-1001","case_status":"submitted","updated_at":"..."}
```

Analyst status transition:

```bash
curl -s -u analyst_neha:dev-analyst-pass -X PATCH \
  http://127.0.0.1:8000/cases/BFS-FRD-1001/status \
  -H 'Content-Type: application/json' \
  -d '{"new_status": "investigating", "reason": "Assigned for review"}'
```

## Running the FastAPI backend

```bash
source .venv/bin/activate
uvicorn app.main:app --reload
```

Interactive Swagger docs: <http://127.0.0.1:8000/docs> (click
"Authorize" and enter HTTP Basic credentials to try protected routes).

## Running the Streamlit dashboard

```bash
streamlit run streamlit_app.py
```

Open the sidebar's **API connection** section and enter a username and
password from `FINTRUST_USERS`. Credentials are never displayed and are
only sent to the configured backend — the UI never sends an analyst ID;
the backend takes identity from the authenticated context. Everything
is labeled **Synthetic Training Data**.

Sections:

- **Dashboard** — live case counts by status (synthetic fallback when
  the backend is unreachable).
- **Submit Complaint** — `POST /cases`.
- **Case Status** — `GET /cases/{id}/status`.
- **Investigation Reports** — `GET /cases/{id}/investigation` +
  `/report`, rendered with provenance: customer allegations vs verified
  evidence IDs vs missing information vs the AI-generated (advisory)
  recommendation. Never a fraud verdict.
- **Human Review Queue** — `GET /cases/review-queue` (analyst/admin
  only), filterable by review priority, runtime and case status;
  selecting a pending case shows the report and the analyst decision
  form (`approve_route` / `reject_route` + mandatory rationale →
  `POST /cases/{id}/review`).
- **Audit History** — `GET /cases/{id}/audit`, UTC timestamps,
  append-only (no edit/delete controls).

### Human-review governance (backend-enforced)

`POST /cases/{id}/review` accepts `approve_route`, `reject_route`,
`request_more_evidence`, or `escalate` — routing decisions only.
Enforcement:

- analyst/admin role + case authorization required (401/403 otherwise);
- rationale ≥10 chars (422 otherwise);
- analyst identity taken from the authenticated security context —
  client-supplied identity fields are ignored;
- an atomic compare-and-set (`pending_human_review` → `reviewing`)
  means concurrent dispositions cannot both succeed — the loser gets
  409, as does any duplicate review of a decided case;
- every decision writes `review_decision` (+ `status_changed` on
  transitions) audit events with actor and UTC timestamp;
- no refund, freeze, or fraud-verdict paths exist anywhere.

## Running tests

```bash
python -m pytest -v
```

Tests run against an isolated temporary SQLite database and their own
test credentials — they never touch `fintrust.db` or `.env` values.
The last full run is captured at `docs/pytest_results.txt`
(**180 passed**).

Test layers:

- unit/API: `test_cases`, `test_health`, evidence + analysis + RAG files
- workflow: `test_langgraph_workflow`, `test_google_adk_workflow`
- governance: `test_human_review_gate`, `test_governance`,
  `test_review_authorization`, `test_audit_history`
- parity/E2E/security: `test_framework_parity`, `test_end_to_end`,
  `test_security_scenarios`, `test_genai_security`
- dashboard data: `test_review_dashboard`

## Documentation artifacts

- `docs/framework_comparison.md` — LangGraph vs Google ADK parity table
- `docs/evaluation_readiness.md` — requirement → implementation → test map
- `docs/devin_engineering_report.md` — session evidence, bugs fixed
- `docs/pytest_results.txt` — actual full-suite output
- `docs/traces/` — 6 sanitized execution traces (regenerate with
  `python -m scripts.generate_traces`)

## Roadmap

- Generate synthetic transaction and dispute datasets under `data/`.
- ~~Implement the LangGraph investigation workflow under `app/workflows/`.~~ Done.
- ~~Implement the Google ADK investigation agents under `app/agents/`~~
  Done — separate runtime reusing the `InvestigationReport` schema.
- ~~Add human-in-the-loop review UI wired to the audit trail.~~ Done —
  review queue + analyst decision form + audit history in Streamlit.
