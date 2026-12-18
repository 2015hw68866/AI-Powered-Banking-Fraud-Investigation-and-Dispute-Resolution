# Evaluation Readiness Checklist

Requirement-to-evidence mapping for the FinTrust Bank AI case study.
Status reflects implemented code + executed tests; **no final score is
assigned**. Test evidence: `docs/pytest_results.txt` (180 passed).

| Requirement | Implementation | Supporting tests | Status |
| ----------- | -------------- | ---------------- | ------ |
| Business requirements (fraud dispute intake → analyst disposition) | `app/api/cases.py`, `app/api/investigations.py` | `test_end_to_end.py` | Complete |
| Layered architecture | `app/api` → `app/services` → `app/workflows`/`app/agents` → `app/database` | full suite | Complete |
| LangGraph agentic framework | `app/workflows/langgraph_workflow.py` (8 nodes, `SqliteSaver`, `interrupt`) | `test_langgraph_workflow.py` (10) | Complete |
| Google ADK agentic framework | `app/agents/adk_*.py`, `app/workflows/google_adk_workflow.py` (`SequentialAgent`, `DatabaseSessionService`, `Runner`) | `test_google_adk_workflow.py` (18) | Complete |
| ≥3 approved evidence tools | `transaction_service`, `device_service`, `customer_history_service`, `risk_indicator_service` (4, read-only) | `test_transaction_evidence.py`, `test_device_evidence.py`, `test_customer_history.py`, `test_risk_indicators.py` | Complete |
| GenAI complaint analysis | `app/services/complaint_analyzer.py` + `llm_client.py` (`google`\|`mock`) | `test_complaint_analyzer.py` incl. real-LLM integration | Complete |
| Policy RAG with citations | `policy_indexer.py`, `policy_rag.py`, `data/policies/POL-001..005`, ChromaDB index, `policies:{doc}@{ver}#{sec}` citations, abstention threshold | `test_policy_rag.py`, `test_policy_indexer.py` | Complete |
| Mandatory human review | `interrupt()` gate (LangGraph) / pending gate (ADK) + service-layer enforcement in `investigation_service.submit_review` | `test_human_review_gate.py`, `test_governance.py` (10) | Complete |
| Working FastAPI | `app/main.py`, routers, Swagger at `/docs` | `test_health.py` + live verification | Complete |
| Streamlit dashboard | `streamlit_app.py` — Dashboard, Submit Complaint, Case Status, Investigation Reports, Human Review Queue, Audit History | `test_review_dashboard.py` | Complete |
| Security controls | HTTP Basic auth + RBAC (`deps.py`), case-level authz, Pydantic validation, injection guardrails (`guardrails.py`), env-only credentials | `test_security_scenarios.py`, `test_genai_security.py`, `test_cases.py` | Complete |
| Automated tests | 20 test files, 180 tests, isolated DB/index, mocked LLM | `docs/pytest_results.txt` | Complete |
| Framework comparison | `tests/test_framework_parity.py` (16 parity checks incl. error paths) + `docs/framework_comparison.md` | parity suite | Complete |
| Devin engineering evidence | `docs/devin_engineering_report.md` (bug table, per-step outcomes); commits/PRs marked missing (no git repo) | — | Partial* |
| Audit history | `AuditEvent` append-only model, `GET /cases/{id}/audit`, Streamlit Audit History | `test_audit_history.py` | Complete |
| Reference case BFS-FRD-1001 | `app/database/seed.py` (idempotent) | seeded across suite; `docs/traces/` | Complete |
| Sanitized execution traces | `docs/traces/*.json` (6 traces, no secrets) | `scripts/generate_traces.py` | Complete |
| Synthetic-data labeling | "Synthetic Training Data" banners in Streamlit; `SYNTH-` sample fixtures; policy disclaimers | — | Complete |

\* Partial only because the workspace is not a git repository — there
is no commit/PR history to cite. All in-session evidence (bugs, tests,
files) is documented.

## Known non-blocking notes

- `SequentialAgent` emits a deprecation warning in google-adk 2.17.1
  (superseded by `Workflow`, which is a different `BaseNode` API not
  yet usable as agent composition in this version). Still supported;
  36 warnings in the suite are all this single notice.
- `LLM_PROVIDER` in `.env` is `google` for live runs; tests pin `mock`
  via `tests/conftest.py` for determinism.
- `gemini-3.8-flash` is the configured model (`gemini-2.0-flash` was
  retired by Google mid-project).
