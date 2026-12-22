import html
from uuid import uuid4
import streamlit as st
from graph import final_graph
from langgraph.types import Command


# --- Page Config ---
st.set_page_config(
    page_title="AP Invoice Reconciliation",
    page_icon="🧾",
    layout="wide",
    initial_sidebar_state="collapsed",
)


# --- Load External CSS ---
with open("style.css") as f:
    st.markdown(f"<style>{f.read()}</style>", unsafe_allow_html=True)


# --- Session State Initialization ---
defaults = {
    "invoice_input": "",
    "thread_id": None,
    "result": None,
    "is_paused": False,
    "interrupt_payload": None,
}
for key, val in defaults.items():
    if key not in st.session_state:
        st.session_state[key] = val

def reset_state() -> None:
    for key, val in defaults.items():
        st.session_state[key] = val

# --- Graph Hooks ---
def run_audit(raw_text: str) -> None:
    """Invoke the LangGraph workflow on a fresh thread_id."""

    thread_id = f"inv - {uuid4().hex[:8]}"
    config = {"configurable" : {"thread_id" : thread_id}}

    result = final_graph.invoke({"raw_invoice" : raw_text}, config = config)
    snapshot = final_graph.get_state(config = config)

    st.session_state.thread_id = thread_id
    st.session_state.result = result

    if snapshot.next:
        st.session_state.is_paused = True
        st.session_state.interrupt_payload = snapshot.tasks[0].interrupts[0].value
    else:
        st.session_state.is_paused = False
        st.session_state.interrupt_payload = None


def resume_hitl(decision: str) -> None:
    config = {"configurable" : {"thread_id" : st.session_state.thread_id}}
    final_state = final_graph.invoke(Command(resume = decision), config = config)

    st.session_state.result = final_state
    st.session_state.is_paused = False
    st.session_state.interrupt_payload = None


# --- Compact Header ---
st.markdown(
    """
    <div class="app-header">
        <div>
            <h1>🧾 Invoice-to-PO Reconciliation Agent</h1>
            <p>Hybrid LangGraph workflow: LLM extraction &amp; dispute drafting + deterministic Python auditing</p>
        </div>
        <span class="header-pill">LangGraph · HITL Enabled</span>
    </div>
    """,
    unsafe_allow_html=True,
)

# --- Main 2-Column Workspace ---
col_in, col_out = st.columns([1.0, 1.35], gap="large")

# ==================== LEFT COLUMN: INPUT ====================
with col_in:
    st.markdown('<div class="panel-label">1. INVOICE EMAIL INPUT</div>', unsafe_allow_html=True)

    raw_invoice = st.text_area(
        label="Paste vendor invoice email",
        label_visibility="collapsed",
        key="invoice_input",
        height=350,
        placeholder="Paste raw vendor invoice email here...",
    )

    b_run, b_clear = st.columns([2.2, 1], gap="small")
    run_clicked = b_run.button(
        "Run Reconciliation",
        type="primary",
        use_container_width=True,
    )
    b_clear.button("Reset", use_container_width=True, on_click=reset_state)

    if run_clicked:
        if not raw_invoice.strip():
            st.warning("Please paste an invoice email first.")
        else:
            with st.spinner("Extracting & auditing against PO database..."):
                run_audit(raw_invoice.strip())
            st.rerun()

# ==================== RIGHT COLUMN: OUTPUT ====================
with col_out:
    st.markdown('<div class="panel-label">2. AUDIT &amp; RECONCILIATION RESULT</div>', unsafe_allow_html=True)

    res = st.session_state.result

    if res is None:
        st.markdown(
            """
            <div class="empty-state">
                <div class="empty-icon">⚡</div>
                <div class="empty-title">Ready to Audit</div>
                <div class="empty-sub">Paste an invoice email on the left and click Run Reconciliation.</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        inv = res.get("extracted_invoice")
        status = res.get("audit_status", "UNKNOWN")
        variance = res.get("total_variance", 0.0)
        discrepancies = res.get("discrepancies", [])
        final_action = res.get("final_action")
        dispute_email = res.get("dispute_email")

        # Badge styling based on audit status / HITL state
        if st.session_state.is_paused:
            badge_cls, badge_text = "badge-escalate", "⏸ ESCALATED · AWAITING MANAGER REVIEW"
        elif status == "APPROVED" or (final_action and "MANUALLY APPROVED" in final_action):
            badge_cls, badge_text = "badge-approved", "✓ APPROVED FOR PAYMENT"
        elif final_action and "REJECTED" in final_action:
            badge_cls, badge_text = "badge-rejected", "✕ PAYMENT REJECTED"
        else:
            badge_cls, badge_text = "badge-dispute", "⚠ DISPUTE DRAFTED"

        # Status Banner + Compact KPI Strip
        po_display = html.escape(inv.po_number) if (inv and inv.po_number) else "None"
        inv_num = html.escape(inv.invoice_number) if inv else "—"
        vendor = html.escape(inv.vendor_name) if inv else "—"
        total_str = f"${inv.stated_total:,.2f}" if inv else "—"
        var_sign = "+" if variance > 0 else ""
        var_cls = "var-bad" if abs(variance) > 0.01 else "var-ok"

        st.markdown(
            f"""
            <div class="status-row">
                <span class="status-badge {badge_cls}">{badge_text}</span>
            </div>
            <div class="kpi-grid">
                <div class="kpi-card">
                    <div class="kpi-label">Vendor</div>
                    <div class="kpi-val">{vendor}</div>
                </div>
                <div class="kpi-card">
                    <div class="kpi-label">Invoice / PO</div>
                    <div class="kpi-val">{inv_num} · {po_display}</div>
                </div>
                <div class="kpi-card">
                    <div class="kpi-label">Billed Total</div>
                    <div class="kpi-val">{total_str}</div>
                </div>
                <div class="kpi-card">
                    <div class="kpi-label">Variance</div>
                    <div class="kpi-val {var_cls}">{var_sign}${variance:,.2f}</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        # Discrepancies Box
        if discrepancies:
            items_html = "".join(f"<li>{html.escape(d)}</li>" for d in discrepancies)
            st.markdown(
                f"""
                <div class="issue-box">
                    <div class="box-title">Discrepancies Flagged (Deterministic Python Check)</div>
                    <ul>{items_html}</ul>
                </div>
                """,
                unsafe_allow_html=True,
            )

        # Final Action Card
        if final_action and not st.session_state.is_paused:
            st.markdown(
                f"""
                <div class="action-card">
                    <div class="box-title">Final ERP Action</div>
                    <div class="action-text">{html.escape(final_action)}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

        # Drafted Dispute Email
        if dispute_email:
            st.markdown(
                f"""
                <div class="email-card">
                    <div class="box-title">Drafted Vendor Dispute Email</div>
                    <pre class="email-body">{html.escape(dispute_email)}</pre>
                </div>
                """,
                unsafe_allow_html=True,
            )

        # Human-in-the-Loop Interrupt Controls
        if st.session_state.is_paused and st.session_state.interrupt_payload:
            payload = st.session_state.interrupt_payload
            st.markdown(
                f"""
                <div class="hitl-card">
                    <div class="box-title">🔐 Human-in-the-Loop Interrupt</div>
                    <p>{html.escape(payload.get("message", "Manager review required."))}</p>
                </div>
                """,
                unsafe_allow_html=True,
            )
            h_approve, h_reject = st.columns(2, gap="small")
            if h_approve.button("Approve Payment", type="primary", use_container_width=True):
                resume_hitl("approve")
                st.rerun()
            if h_reject.button("Reject Payment", use_container_width=True):
                resume_hitl("reject")
                st.rerun()

        # Collapsible Line-Item Table
        if inv and inv.line_items:
            with st.expander(f"Extracted Line Items ({len(inv.line_items)})", expanded=False):
                st.dataframe(
                    [item.model_dump() for item in inv.line_items],
                    use_container_width=True,
                    hide_index=True,
                )