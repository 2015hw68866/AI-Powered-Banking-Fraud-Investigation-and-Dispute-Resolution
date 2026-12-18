"""Streamlit dashboard for the FinTrust Bank AI system.

Educational demo only — all data shown is labeled "Synthetic Training
Data". This UI never makes automatic fraud decisions and never approves
refunds or freezes — a human analyst always reviews investigations.

All sections call the FastAPI backend using the credentials entered in
the sidebar (HTTP Basic auth). Authorization is enforced server-side;
the UI never bypasses access controls and never sends an analyst ID —
the backend takes identity from the authenticated security context.
"""

import os

import httpx
import streamlit as st
from dotenv import load_dotenv

load_dotenv()

DEFAULT_API_BASE_URL = os.getenv("API_BASE_URL", "http://127.0.0.1:8000")
SYNTHETIC_LABEL = "Synthetic Training Data"

# ---------------------------------------------------------------------------
# Synthetic sample data (educational demo only - NOT real banking records)
# ---------------------------------------------------------------------------

SAMPLE_CASES: list[dict[str, str]] = [
    {
        "case_id": "SYNTH-CASE-001",
        "customer_id": "SYNTH-CUST-101",
        "transaction_id": "SYNTH-TXN-9001",
        "status": "Pending Investigation",
        "description": "Duplicate card charge reported by customer (synthetic).",
    },
    {
        "case_id": "SYNTH-CASE-002",
        "customer_id": "SYNTH-CUST-102",
        "transaction_id": "SYNTH-TXN-9002",
        "status": "Pending Investigation",
        "description": "Unrecognized online purchase (synthetic).",
    },
    {
        "case_id": "SYNTH-CASE-003",
        "customer_id": "SYNTH-CUST-103",
        "transaction_id": "SYNTH-TXN-9003",
        "status": "Awaiting Human Review",
        "description": "ATM withdrawal dispute (synthetic).",
    },
    {
        "case_id": "SYNTH-CASE-004",
        "customer_id": "SYNTH-CUST-104",
        "transaction_id": "SYNTH-TXN-9004",
        "status": "Awaiting Human Review",
        "description": "Wire transfer dispute (synthetic).",
    },
    {
        "case_id": "SYNTH-CASE-005",
        "customer_id": "SYNTH-CUST-105",
        "transaction_id": "SYNTH-TXN-9005",
        "status": "Resolved",
        "description": "Merchant refund processed after review (synthetic).",
    },
]


# ---------------------------------------------------------------------------
# API helpers
# ---------------------------------------------------------------------------


def _api_auth() -> tuple[str, str] | None:
    """Return (username, password) entered in the sidebar, if complete."""
    username = st.session_state.get("api_username", "")
    password = st.session_state.get("api_password", "")
    if username and password:
        return (username, password)
    return None


def _api_base_url() -> str:
    """Return the configured FastAPI base URL."""
    return st.session_state.get("api_base_url", DEFAULT_API_BASE_URL).rstrip("/")


def _api_get(path: str, auth: tuple[str, str]) -> httpx.Response | None:
    try:
        return httpx.get(
            f"{_api_base_url()}{path}", auth=auth, timeout=10
        )
    except httpx.HTTPError as exc:
        st.error(f"Could not reach the backend at {_api_base_url()}: {exc}")
        return None


def _api_post(
    path: str, auth: tuple[str, str], payload: dict
) -> httpx.Response | None:
    try:
        return httpx.post(
            f"{_api_base_url()}{path}", json=payload, auth=auth, timeout=30
        )
    except httpx.HTTPError as exc:
        st.error(f"Could not reach the backend at {_api_base_url()}: {exc}")
        return None


def _require_auth() -> tuple[str, str] | None:
    """Return credentials or warn and return None."""
    auth = _api_auth()
    if not auth:
        st.warning("Enter API credentials in the sidebar to continue.")
        return None
    return auth


def _render_api_connection() -> None:
    """Render sidebar fields for backend URL and credentials."""
    with st.sidebar.expander("API connection", expanded=False):
        st.text_input(
            "API base URL",
            value=DEFAULT_API_BASE_URL,
            key="api_base_url",
        )
        st.text_input("Username", key="api_username")
        st.text_input("Password", type="password", key="api_password")
        st.caption(
            "Credentials come from your local .env (FINTRUST_USERS). "
            "They are only sent to the configured backend."
        )


def _handle_api_error(response: httpx.Response) -> None:
    """Display a meaningful message for a non-success API response."""
    if response.status_code == 401:
        st.error("Authentication failed. Check the username/password in the sidebar.")
    elif response.status_code == 403:
        st.error("Access denied. This account may not access that resource.")
    elif response.status_code == 404:
        st.warning("Not found. Check the Case ID.")
    elif response.status_code == 409:
        st.warning(response.json().get("detail", "Conflict — already handled."))
    elif response.status_code == 422:
        st.error("Validation error. Please review the submitted fields.")
        try:
            st.json(response.json())
        except ValueError:
            pass
    else:
        st.error(f"Backend error: HTTP {response.status_code}")


def _synthetic_banner() -> None:
    st.caption(f"**{SYNTHETIC_LABEL}** — educational demo; no real banking data.")


# ---------------------------------------------------------------------------
# 1. Dashboard
# ---------------------------------------------------------------------------


def render_dashboard() -> None:
    """Render the overview dashboard with live case counts."""
    st.header("Dashboard")
    st.write(
        "FinTrust Bank AI assists analysts with fraud investigations and "
        "dispute resolution. AI agents gather and summarize evidence; a "
        "human reviewer always makes the final decision."
    )
    _synthetic_banner()

    live_cases: list[dict] | None = None
    auth = _api_auth()
    if auth:
        resp = _api_get("/cases", auth)
        if resp is not None and resp.status_code == 200:
            live_cases = resp.json()

    if live_cases is not None:
        total = len(live_cases)
        pending = sum(1 for c in live_cases if c["case_status"] == "submitted")
        investigating = sum(
            1 for c in live_cases if c["case_status"] == "investigating"
        )
        review = sum(
            1 for c in live_cases if c["case_status"] == "pending_human_review"
        )
        closed = sum(1 for c in live_cases if c["case_status"] == "closed")
        caption = "Live counts from the FastAPI backend."
    else:
        total = len(SAMPLE_CASES)
        pending = sum(
            1 for c in SAMPLE_CASES if c["status"] == "Pending Investigation"
        )
        investigating = 0
        review = sum(
            1 for c in SAMPLE_CASES if c["status"] == "Awaiting Human Review"
        )
        closed = sum(1 for c in SAMPLE_CASES if c["status"] == "Resolved")
        caption = "Connect the API in the sidebar for live data."

    col1, col2, col3, col4, col5 = st.columns(5)
    col1.metric("Total Cases", total)
    col2.metric("Submitted", pending)
    col3.metric("Investigating", investigating)
    col4.metric("Awaiting Human Review", review)
    col5.metric("Closed", closed)
    st.caption(caption)

    if live_cases is not None:
        st.subheader("Visible cases")
        st.dataframe(
            [
                {
                    "case_id": c["case_id"],
                    "customer_id": c["customer_id"],
                    "allegation": c["allegation_type"],
                    "status": c["case_status"],
                    "amount": c.get("transaction_amount"),
                    "currency": c.get("currency"),
                }
                for c in live_cases
            ],
            use_container_width=True,
        )


# ---------------------------------------------------------------------------
# 2. Submit Complaint
# ---------------------------------------------------------------------------


def render_submit_complaint() -> None:
    """Render the complaint form and POST it to the FastAPI backend."""
    st.header("Submit Complaint")
    _synthetic_banner()

    auth = _api_auth()
    if not auth:
        st.warning("Enter API credentials in the sidebar to submit a complaint.")

    with st.form("complaint_form"):
        customer_id = st.text_input("Customer ID", placeholder="e.g. CUST-1024")
        transaction_id = st.text_input("Transaction ID", placeholder="e.g. TXN-98765")
        description = st.text_area(
            "Complaint description",
            placeholder="Describe the disputed transaction or suspected fraud.",
        )
        col1, col2 = st.columns(2)
        allegation_type = col1.selectbox(
            "Allegation type", ["unauthorized", "duplicate", "suspicious"]
        )
        authentication_status = col2.selectbox(
            "Authentication status", ["unknown", "confirmed", "not_confirmed"]
        )
        amount_col, currency_col, channel_col = st.columns(3)
        transaction_amount = amount_col.number_input(
            "Transaction amount", min_value=0.01, value=100.0, step=50.0
        )
        currency = currency_col.text_input("Currency", value="INR", max_chars=3)
        channel = channel_col.selectbox(
            "Transaction channel", ["online_card", "atm", "pos", "upi", "wire"]
        )
        merchant = st.text_input("Merchant (optional)")
        loc_col1, loc_col2 = st.columns(2)
        customer_location = loc_col1.text_input("Customer location", value="Bengaluru")
        transaction_location = loc_col2.text_input(
            "Transaction location", value="Mumbai"
        )
        device_recognized = st.checkbox("Device recognized by the bank", value=False)
        submitted = st.form_submit_button("Submit")

    if not submitted:
        return
    if not auth:
        st.error("API credentials are required to submit a complaint.")
        return
    if not (customer_id.strip() and transaction_id.strip() and description.strip()):
        st.error("Please fill in Customer ID, Transaction ID, and description.")
        return

    payload = {
        "customer_id": customer_id.strip(),
        "transaction_id": transaction_id.strip(),
        "complaint_text": description.strip(),
        "allegation_type": allegation_type,
        "transaction_amount": transaction_amount,
        "currency": currency.strip().upper(),
        "transaction_channel": channel,
        "merchant": merchant.strip() or None,
        "customer_location": customer_location.strip(),
        "transaction_location": transaction_location.strip(),
        "device_recognized": device_recognized,
        "authentication_status": authentication_status,
    }
    resp = _api_post("/cases", auth, payload)
    if resp is None:
        return

    if resp.status_code == 201:
        case = resp.json()
        st.success(f"Complaint registered. Case ID: {case['case_id']}")
        st.json(case)
    elif resp.status_code == 409:
        st.error(resp.json().get("detail", "Case ID already exists."))
    else:
        _handle_api_error(resp)


# ---------------------------------------------------------------------------
# 3. Case Status
# ---------------------------------------------------------------------------


def _render_investigation_trigger(
    case_id: str, case_status: str, auth: tuple[str, str]
) -> None:
    """Offer to start an investigation run for a submitted case.

    Only shown while no live run exists (`submitted` covers fresh cases
    and cases whose previous run failed — failed runs are re-startable).
    The pipeline always pauses for mandatory analyst review; it never
    decides outcomes, refunds, or freezes.
    """
    if case_status != "submitted":
        return

    st.subheader("Start investigation")
    st.caption(
        "Runs the multi-agent evidence pipeline and pauses for mandatory "
        "analyst review. The runtime never issues a verdict, refund, or freeze."
    )
    runtime = st.radio(
        "Investigation runtime",
        ["langgraph", "google_adk"],
        horizontal=True,
        key=f"runtime_{case_id}",
        help=(
            "langgraph: StateGraph workflow with a checkpointed review gate. "
            "google_adk: sequential agent pipeline with session state."
        ),
    )
    if not st.button("Start Investigation", key=f"investigate_{case_id}"):
        return

    resp = _api_post(
        f"/cases/{case_id}/investigate", auth, {"runtime": runtime}
    )
    if resp is None:
        return
    if resp.status_code == 200:
        body = resp.json()
        st.success(f"Workflow status: {body['workflow_status']}")
        st.json(body)
        if body.get("review_required"):
            st.info(
                "Investigation complete — awaiting analyst review in the "
                "Human Review Queue."
            )
    else:
        _handle_api_error(resp)


def render_case_status() -> None:
    """Look up a case's status via the FastAPI backend."""
    st.header("Case Status")
    _synthetic_banner()

    auth = _require_auth()
    case_id = st.text_input("Search by Case ID", placeholder="e.g. BFS-FRD-1001")
    if not case_id or not auth:
        return

    resp = _api_get(f"/cases/{case_id.strip()}/status", auth)
    if resp is None:
        return

    if resp.status_code == 200:
        body = resp.json()
        st.subheader(f"Investigation status: {body['case_status']}")
        st.json(body)
        _render_investigation_trigger(case_id.strip(), body["case_status"], auth)
    else:
        _handle_api_error(resp)


# ---------------------------------------------------------------------------
# 4. Investigation Reports
# ---------------------------------------------------------------------------


def _render_report(report: dict, status: dict | None = None) -> None:
    """Render a normalized investigation report with clear provenance.

    Sections distinguish verified evidence, customer allegations,
    missing information, and the AI-generated recommendation — there is
    never a fraud verdict to display.
    """
    head_col1, head_col2, head_col3 = st.columns(3)
    head_col1.metric("Runtime", report["runtime"])
    head_col2.metric("Review priority", report["review_priority"])
    head_col3.metric("Recommended route", report["recommended_route"])
    if status:
        st.caption(
            f"Workflow status: {status['workflow_status']} · "
            f"Review required: {status['review_required']}"
        )

    st.subheader("Complaint allegation")
    st.info(
        f"**Allegation (customer claim, unverified):** "
        f"{report['allegation_type']}\n\n{report['complaint_summary']}"
    )

    st.subheader("Verified evidence references")
    if report["evidence_references"]:
        st.write("Evidence IDs collected by the investigation tools:")
        st.code("\n".join(report["evidence_references"]))
    else:
        st.warning("No evidence collected.")

    st.subheader("Observed risk indicators")
    if report["observed_indicators"]:
        for ind in report["observed_indicators"]:
            st.write(f"- `{ind}`")
    else:
        st.write("None observed.")

    if report["contradictions"]:
        st.subheader("Contradictions")
        for c in report["contradictions"]:
            st.warning(c)

    st.subheader("Missing information")
    if report["missing_evidence"]:
        for m in report["missing_evidence"]:
            st.write(f"- `{m}`")
    else:
        st.write("None — all expected evidence was retrieved.")

    st.subheader("Policy citations")
    if report["policy_citations"]:
        for c in report["policy_citations"]:
            with st.expander(
                f"{c['source_reference']} (score {c['retrieval_score']:.3f})"
            ):
                st.write(c["policy_text"])
    else:
        st.write("No policy cited — retrieval abstained.")

    st.subheader("AI-generated recommendation")
    st.success(
        f"Recommended route: **{report['recommended_route']}** "
        f"(priority: {report['review_priority']}). "
        "This is advisory only — an authorized analyst decides the "
        "disposition. No fraud verdict is produced."
    )


def render_investigation_reports() -> None:
    """Inspect the normalized investigation report for a case."""
    st.header("Investigation Reports")
    _synthetic_banner()

    auth = _require_auth()
    case_id = st.text_input("Case ID", placeholder="e.g. BFS-FRD-1001")
    if not case_id or not auth:
        return

    status_resp = _api_get(f"/cases/{case_id.strip()}/investigation", auth)
    if status_resp is None:
        return
    if status_resp.status_code != 200:
        _handle_api_error(status_resp)
        return
    status = status_resp.json()
    st.json(status)

    report_resp = _api_get(
        f"/cases/{case_id.strip()}/investigation/report", auth
    )
    if report_resp is None:
        return
    if report_resp.status_code == 409:
        st.info("No report yet — the investigation may still be running.")
        return
    if report_resp.status_code != 200:
        _handle_api_error(report_resp)
        return
    _render_report(report_resp.json(), status)


# ---------------------------------------------------------------------------
# 5. Human Review Queue
# ---------------------------------------------------------------------------


def _render_review_form(case_id: str, runtime: str, route: str) -> None:
    """Render the analyst decision form for a gated case."""
    st.subheader("Analyst decision")
    st.write(
        f"Case `{case_id}` · runtime `{runtime}` · "
        f"recommended route `{route or 'n/a'}`"
    )
    with st.form(f"review_form_{case_id}"):
        decision = st.radio(
            "Decision",
            ["approve_route", "reject_route"],
            help=(
                "approve_route: accept the recommended route (case closes). "
                "reject_route: send the case back to investigating."
            ),
        )
        rationale = st.text_area(
            "Rationale (required)",
            placeholder="Explain your decision — recorded in the audit trail.",
        )
        submitted = st.form_submit_button("Submit Analyst Decision")

    if not submitted:
        return
    if len(rationale.strip()) < 10:
        st.error("A rationale of at least 10 characters is required.")
        return

    auth = _api_auth()
    if not auth:
        st.error("API credentials are required.")
        return
    resp = _api_post(
        f"/cases/{case_id}/review",
        auth,
        {"decision": decision, "rationale": rationale.strip()},
    )
    if resp is None:
        return
    if resp.status_code == 200:
        body = resp.json()
        st.success(
            f"Decision recorded — workflow status: {body['workflow_status']}"
        )
        st.json(body)
    else:
        _handle_api_error(resp)


def render_review_queue() -> None:
    """Human review queue — analyst/admin only (server-enforced)."""
    st.header("Human Review Queue")
    _synthetic_banner()

    auth = _require_auth()
    if not auth:
        return

    resp = _api_get("/cases/review-queue", auth)
    if resp is None:
        return
    if resp.status_code != 200:
        _handle_api_error(resp)
        return
    items = resp.json()

    # Filters
    fcol1, fcol2, fcol3 = st.columns(3)
    priorities = sorted({i["review_priority"] for i in items if i["review_priority"]})
    runtimes = sorted({i["runtime"] for i in items})
    statuses = sorted({i["case_status"] for i in items})
    f_priority = fcol1.multiselect("Review priority", priorities, default=priorities)
    f_runtime = fcol2.multiselect("Runtime", runtimes, default=runtimes)
    f_status = fcol3.multiselect(
        "Case status", statuses, default=["pending_human_review"]
        if "pending_human_review" in statuses else statuses,
    )

    filtered = [
        i
        for i in items
        if (i["review_priority"] in f_priority or not f_priority)
        and i["runtime"] in f_runtime
        and i["case_status"] in f_status
    ]
    st.subheader(f"Cases awaiting review ({len(filtered)})")
    if not filtered:
        st.info("No cases match the current filters.")
        return
    st.dataframe(filtered, use_container_width=True)

    case_ids = [i["case_id"] for i in filtered]
    selected = st.selectbox("Select a case to review", case_ids)
    if not selected:
        return
    item = next(i for i in filtered if i["case_id"] == selected)

    if item["case_status"] != "pending_human_review":
        st.info("This case is not awaiting review.")
        return

    report_resp = _api_get(f"/cases/{selected}/investigation/report", auth)
    if report_resp is not None and report_resp.status_code == 200:
        with st.expander("Investigation report", expanded=True):
            _render_report(report_resp.json())

    _render_review_form(
        selected, item["runtime"], item["recommended_route"]
    )


# ---------------------------------------------------------------------------
# 6. Audit History
# ---------------------------------------------------------------------------


def render_audit_history() -> None:
    """Render the append-only audit trail for a case (UTC timestamps)."""
    st.header("Audit History")
    _synthetic_banner()

    auth = _require_auth()
    case_id = st.text_input("Case ID", placeholder="e.g. BFS-FRD-1001")
    if not case_id or not auth:
        return

    resp = _api_get(f"/cases/{case_id.strip()}/audit", auth)
    if resp is None:
        return
    if resp.status_code != 200:
        _handle_api_error(resp)
        return

    events = resp.json()
    st.subheader(f"Audit trail ({len(events)} event(s)) — timestamps are UTC")
    st.caption(
        "The audit log is append-only — events cannot be edited or deleted."
    )
    st.dataframe(
        [
            {
                "timestamp (UTC)": e["timestamp"],
                "event_type": e["event_type"],
                "actor": e["actor_id"],
                "description": e["event_description"],
                "event_id": e["event_id"],
            }
            for e in events
        ],
        use_container_width=True,
    )


# ---------------------------------------------------------------------------
# App shell
# ---------------------------------------------------------------------------


def main() -> None:
    """Compose the dashboard layout with sidebar navigation."""
    st.set_page_config(
        page_title="FinTrust Bank - AI Fraud Investigation System",
        layout="wide",
    )
    st.title("FinTrust Bank - AI Fraud Investigation System")
    st.caption(f"{SYNTHETIC_LABEL} — educational demo only")

    page = st.sidebar.radio(
        "Navigation",
        [
            "Dashboard",
            "Submit Complaint",
            "Case Status",
            "Investigation Reports",
            "Human Review Queue",
            "Audit History",
        ],
    )
    st.sidebar.caption("Synthetic data only. No automated fraud decisions.")
    _render_api_connection()

    if page == "Dashboard":
        render_dashboard()
    elif page == "Submit Complaint":
        render_submit_complaint()
    elif page == "Case Status":
        render_case_status()
    elif page == "Investigation Reports":
        render_investigation_reports()
    elif page == "Human Review Queue":
        render_review_queue()
    elif page == "Audit History":
        render_audit_history()


if __name__ == "__main__":
    main()
