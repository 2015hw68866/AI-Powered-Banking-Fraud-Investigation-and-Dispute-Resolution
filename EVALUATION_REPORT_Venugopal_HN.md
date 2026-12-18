#### GEN-AI Case Study – Executive Summary Report

The submission is a complete, working implementation of the FinTrust Bank
fraud-investigation case study. Both required agentic runtimes —
LangGraph (8-node `StateGraph` with `SqliteSaver` checkpoints and a
checkpointed `interrupt()` human-review gate) and Google ADK
(`SequentialAgent` coordinator with eight deterministic `BaseAgent`
specialists and a `DatabaseSessionService`-backed application-level
gate) — execute end-to-end against the same synthetic fixtures behind a
single FastAPI interface (`POST /cases/{id}/investigate`,
`runtime: "langgraph" | "google_adk"`) and emit the identical
`InvestigationReport` schema.

The mandatory human decision gate is enforced at the service layer with
an atomic compare-and-set claim (`pending_human_review → reviewing`),
role-based authorization, and mandatory analyst rationale; `PATCH`
cannot set `closed` or `pending_human_review` (403). No code path
performs refunds, account freezes, or final fraud verdicts — every
occurrence of those terms in the codebase is a negative guardrail. Four
read-only evidence tools (transaction, device, customer history, risk
indicators) exceed the three-tool minimum; policy RAG returns
document/version/section/chunk citations and explicitly abstains when
the index is unavailable. Automated tests: **180 passed** (re-executed
during this evaluation, matching `docs/pytest_results.txt`).

#### Details of Submission

- Participant: Venugopal HN
- Case Study: AI-Powered Banking Fraud Investigation and Dispute Resolution
- Date: 2026-12-18
- Overall Score: 96 (out of 100)
- Grade: Excellent
- Status: Pass

#### Evaluation Summary Table

| Submission Complete (Yes/No) | Business Understanding | Architecture Quality | Agent Design Quality | Workflow & Orchestration | GenAI & Policy RAG | Explainability, Audit & Human Governance | API, Security & Testing | Devin Workflow | Implementation Readiness | Score (out of 100) | Key Remarks |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Yes | 10/10 | 14/15 | 14/15 | 15/15 | 10/10 | 15/15 | 10/10 | 3/5 | 5/5 | **96** | Both runtimes verified end-to-end on the same synthetic fixtures (`test_end_to_end.py` parametrized over both runtimes; `test_framework_parity.py` — 16 checks incl. error-path parity; `docs/framework_comparison.md`). Human gate non-bypassable: `PATCH /cases/{id}/status` rejects `closed`/`pending_human_review` (`cases.py:227-234`); review CAS claim prevents concurrent dispositions (409); customers 403 on `/review` and `/review-queue`. Deductions: Architecture — SQLite-backed checkpoint/session/audit stores are single-writer, dev-grade (a lock-contention defect was found and fixed, Devin report bug #6); Agent Design — specialists are deliberately deterministic service-backed `BaseAgent`s (correct security posture) so per-agent autonomy is concentrated in the GenAI intake stage; Devin Workflow — `docs/devin_engineering_report.md` documents task assignments, an 8-bug fix table, and per-step test counts, but commits/PRs/review approvals are absent (workspace is not under version control) and are explicitly marked missing rather than fabricated. No critical-failure condition applies. |

#### Final Recommendations for Participant

- Strengths to Highlight
  - True dual-runtime parity: both frameworks share one service layer, one
    report schema, and one governance path; parity is proven by tests, not
    asserted (16 parity checks including outage and invalid-LLM paths).
  - Enforced human governance: service-layer CAS claim, analyst identity
    taken from the auth context (impostor fields ignored), mandatory
    ≥10-char rationale, `escalate` re-arms the gate, append-only
    `AuditEvent` trail with UTC timestamps and event IDs.
  - Safe failure semantics: evidence outages and invalid model output fail
    the run cleanly; missing policy produces explicit abstention; missing
    evidence is listed, never invented; `unknown` authentication is never
    treated as confirmed.
  - Security depth: HTTP Basic + RBAC, case-level scoping (analysts see
    only assigned cases), prompt-injection guardrails, and cross-customer
    denial verified on eight routes; no secrets or real customer data in
    the repository.
  - Honest evidence hygiene: 6 sanitized execution traces, real captured
    pytest output (180 passed), and a readiness checklist that marks the
    one missing artifact instead of overstating it.

- Areas for Improvement
  - Put the workspace under version control so Devin-engineered changes
    have commit/PR/review evidence; this is the only material gap in the
    engineering-workflow dimension.
  - Move checkpoint/session/audit persistence off single-writer SQLite
    (e.g., PostgreSQL) for multi-reviewer concurrency beyond a demo.
  - Deepen per-agent autonomy where safe (e.g., evidence-agent tool
    selection) while keeping the deterministic posture for
    security-critical steps.
  - Optional hardening: `POKE`-style timeouts on the review claim, rate
    limiting on `/investigate`, and MCP/FastMCP adapters if tool
    interoperability is in scope.

- Learning Outcomes Demonstrated
  - Designing dual agentic runtimes (LangGraph state/checkpoints/interrupt
    vs ADK coordinator + session state) behind one interchangeable
    interface without cross-framework calls.
  - Human-governed agentic systems: advisory-only AI output, technically
    enforced review gates, concurrency-safe disposition, and full
    auditability.
  - RAG engineering: embedding-backed retrieval with versioned
    doc/section/chunk citations and principled abstention.
  - Secure API design: RBAC, case-level authorization, input validation,
    prompt-injection resistance, and secret hygiene.
  - Test-driven delivery: 180 tests across unit, workflow, governance,
    security-scenario, parity, and E2E layers, plus reproducible
    execution traces and honest engineering reporting.

- Final Verdict on Solution Quality
  - Enterprise-grade capstone implementation: complete, verified, and
    secure-by-design. All critical-failure checks pass — both frameworks
    implemented, the human gate is technically enforced and
    non-bypassable, four functioning approved evidence tools exist, and
    no automatic financial action or verdict exists anywhere in the code
    path. The only substantive deduction is missing version-control
    evidence for the Devin workflow, which is itself disclosed honestly
    rather than fabricated. **96/100 — Excellent, Pass.**
