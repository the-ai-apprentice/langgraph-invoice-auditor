# 🧾 Invoice-to-PO Reconciliation Agent

A hybrid **LangGraph** and **Streamlit** application that automates Accounts Payable (AP) invoice-to-Purchase Order (PO) reconciliation. It combines LLM-powered structured extraction and dispute drafting with deterministic Python auditing and **Human-in-the-Loop (HITL)** escalation.

![App Demo](UI.png)

---

## 📌 Overview

In day-to-day procurement operations, a **Purchasing Officer** must verify incoming vendor invoice emails against approved Purchase Orders before authorizing payment. Manually checking line items, quantities, unit prices, and totals is repetitive and error-prone—yet delegating financial arithmetic to an LLM introduces hallucination risk.

This project solves that problem with a **hybrid agentic workflow**:
- **The LLM handles language:** extracting structured fields from unstructured vendor emails and drafting concise dispute responses.
- **Pure Python handles math and policy:** verifying PO existence, checking internal invoice arithmetic, comparing line items against `po_database.json`, and enforcing escalation thresholds with **zero LLM tokens**.
- **Humans handle high-risk exceptions:** pausing execution via LangGraph's `interrupt()` mechanism whenever a PO is missing or the financial variance exceeds the configured threshold (`$1,000`).

---

## 🏗️ Workflow Architecture

![LangGraph Workflow](final_graph.png)

1. **`extract invoice` (LLM Node):** Uses Pydantic structured outputs (`ExtractedInvoice`, `LineItem`) to parse raw invoice emails without altering or "correcting" vendor-stated numbers.
2. **`audit invoice` (Deterministic Python Node):** Cross-references the extracted invoice against `po_database.json` to check:
   - Whether the referenced PO exists.
   - Whether the vendor's line items sum to their stated grand total.
   - Whether each item, quantity, and unit price matches the approved PO.
   - Whether the total variance exceeds the `$1,000` escalation threshold.
3. **Conditional Routing (`route_after_audit`):**
   - **`auto approve`:** Exact matches are automatically cleared for payment (0 LLM tokens).
   - **`draft dispute`:** Discrepancies within the `$1,000` threshold route to the LLM to draft a polite, itemized dispute email on behalf of the Purchasing Officer.
   - **`human review`:** Missing/unrecognized POs or variances over `$1,000` pause the graph using `interrupt()` and `MemorySaver`, surfacing **Approve Payment** and **Reject Payment** controls in the UI before resuming via `Command(resume=...)`.

---

## ✨ Key Features

- **Structured Extraction:** Enforces strict schema validation with Pydantic (`with_structured_output`).
- **Zero-Hallucination Auditing:** All financial comparisons and variance calculations run in deterministic Python.
- **Human-in-the-Loop (HITL):** Stateful checkpointing with `MemorySaver` allows pausing and resuming high-risk invoices directly from the Streamlit interface.
- **Spatially Optimized UI:** Clean, two-column Streamlit dashboard styled with external CSS (`style.css`), displaying KPI metrics, flagged discrepancies, drafted dispute emails, and collapsible line-item tables.
- **Mock ERP Dataset:** Includes 15 realistic Purchase Orders (`PO-1001` to `PO-1015`) in `po_database.json` for immediate local testing.

---

## 📂 Project Structure

```text
.
├── app.py               # Streamlit UI, session state management, and HITL resume hooks
├── graph.py             # LangGraph StateGraph, Pydantic schemas, nodes, and conditional router
├── po_database.json     # Mock Purchase Order database (PO-1001 through PO-1015)
├── style.css            # Custom external stylesheet for the Streamlit interface
├── requirements.txt     # Pinned Python dependencies
├── final_graph.png      # Exported Mermaid diagram of the compiled LangGraph workflow
└── UI.gif               # Demo recording of the Streamlit application
```

---

## 🚀 Getting Started

### 1. Prerequisites
- Python 3.10+
- A [Groq API Key](https://console.groq.com/)

### 2. Installation
Clone the repository and install the dependencies:

```bash
git clone https://github.com/the-ai-apprentice/langgraph-invoice-auditor.git
cd langgraph-invoice-audit
pip install -r requirements.txt
```

### 3. Environment Configuration
Create a `.env` file in the project root and add your Groq API key:

```env
GROQ_API_KEY=your_groq_api_key_here
```

*(Make sure `.env` is listed in your `.gitignore` before pushing to version control.)*

### 4. Run the Application
```bash
streamlit run app.py
```

---

## 🧪 Testing the 3 Workflow Branches

Paste any raw invoice email into the left panel referencing a PO from `po_database.json`:

| Scenario | Trigger Condition | Graph Path |
| :--- | :--- | :--- |
| **Auto-Approve** | Exact match on PO, quantities, unit prices, and total (e.g., `PO-1002` for `$6,000.00`) | `extract invoice` → `audit invoice` → `auto approve` |
| **Dispute** | Price, quantity, or math mismatch with variance `≤ $1,000` (e.g., `PO-1003` overbilled by `$250`) | `extract invoice` → `audit invoice` → `draft dispute` |
| **HITL Escalation** | Missing/invalid PO or variance `> $1,000` (e.g., `PO-1011` overbilled by `$2,500`) | `extract invoice` → `audit invoice` → `human review` *(pauses for approval/rejection)* |

---

## 🛠️ Tech Stack

- **Orchestration:** LangGraph (`StateGraph`, `MemorySaver`, `interrupt`, `Command`)
- **LLM & Integration:** LangChain + Groq (`openai/gpt-oss-120b`)
- **Validation:** Pydantic v2
- **Frontend:** Streamlit + Custom CSS
