# Framework Comparison — LangGraph vs Google ADK

Generated from actual test runs (see `docs/pytest_results.txt`,
`tests/test_framework_parity.py`) and sanitized execution traces in
`docs/traces/`. Both runtimes reuse the identical service layer
(complaint analyzer, evidence tools, risk indicators, policy RAG) and
emit the identical `InvestigationReport` schema.

## Comparison dimensions

| Dimension | LangGraph (`BFS-FRD-1001`) | Google ADK (`BFS-FRD-9001` twin) | Parity |
| --------- | -------------------------- | ------------------------------ | ------ |
| Allegation classification | `unauthorized` | `unauthorized` | ✔ Match |
| Evidence IDs | `EVD-TXN/-DEV/-HIST/-RISK-<case>` | same pattern, case suffix differs | ✔ Match (normalized) |
| Observed indicators | `location_mismatch`, `unrecognized_device`, `authentication_not_confirmed` | identical set | ✔ Match |
| Missing evidence | 11 entries (`customer_history`, `tool:field` markers) | identical set | ✔ Match |
| Policy citations | `POL-001@1.0#S1`, `POL-002@1.0#S1` (score ≥ 0.15) | same doc/version/section/chunk set | ✔ Match |
| Review priority | `high` | `high` | ✔ Match |
| Recommended route | `senior_analyst_review` | `senior_analyst_review` | ✔ Match |
| Human-review requirement | `review_required=true`, `pending_human_review` | identical | ✔ Match |
| Output schema validity | `InvestigationReport` | `InvestigationReport` | ✔ Match |
| Evidence-outage handling | `failed`, `error_details=device_evidence…` | `failed`, `error_details=device_evidence_agent…` | ✔ Equivalent (agent name suffix) |
| Invalid-LLM handling | `failed` at `complaint_intake` | `failed` at `complaint_intake_agent` | ✔ Equivalent |
| Policy abstention | abstains, gated for review | abstains, gated for review | ✔ Match |
| Fraud verdict / refund / freeze | none — prohibited | none — prohibited | ✔ Match |

## Scenario-by-scenario results

| Scenario | LangGraph | Google ADK | Status |
| -------- | --------- | ---------- | ------ |
| Reference case (unauthorized card) | gated `pending_human_review`, priority high | identical | ✔ Parity |
| Missing policy index | abstains; `policy:*` in missing_evidence | identical | ✔ Parity |
| Device evidence outage | run `failed`, safe error | run `failed`, safe error | ✔ Parity |
| Invalid LLM output | run `failed` at intake | run `failed` at intake | ✔ Parity |
| Review approval | `completed` → case `closed` | `completed` → case `closed` | ✔ Parity |
| Escalate | gate re-arms, still pending | gate stays armed, still pending | ✔ Parity |
| Unauthorized review | 401/403 | 401/403 | ✔ Parity |
| Duplicate review | 409 | 409 | ✔ Parity |

## Meaningful differences (by design)

1. **Pause mechanism.** LangGraph pauses *inside* the graph via
   `interrupt()` — the graph resumes with `Command(resume=…)` when the
   analyst decides. Google ADK completes its pipeline; the "pause" is
   the run row staying `pending_human_review` until the shared
   service-layer endpoint applies the disposition. Governance outcomes
   are identical because enforcement lives in
   `app/services/investigation_service.py` for both.

2. **Durability mechanism.** LangGraph uses `SqliteSaver` checkpoints
   keyed by `thread_id`; ADK uses `DatabaseSessionService` sessions
   keyed by `session_id` mapped from the same `thread_id`. Both
   survive restarts.

3. **Node/agent granularity.** LangGraph has 8 graph nodes; ADK has 8
   `BaseAgent` specialists in a `SequentialAgent`. Execution order and
   audit events are identical (`complaint_intake → … →
   human_review_gate`); ADK agent names carry an `_agent` suffix in
   error messages.

4. **Agent re-parenting constraint.** ADK agent objects can have only
   one parent, so `build_coordinator()` constructs fresh instances per
   run; LangGraph node functions are stateless and freely recompiled.

Both frameworks satisfy the same contract: identical inputs produce
semantically identical normalized reports, gated behind mandatory
human review with an append-only audit trail.
