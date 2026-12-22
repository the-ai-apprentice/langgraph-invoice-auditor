import json
from pathlib import Path
from dotenv import load_dotenv
from langgraph.types import interrupt
from pydantic import BaseModel, Field
from typing import List, Optional, TypedDict
from langchain.chat_models import init_chat_model
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph.state import StateGraph, START, END
from langchain_core.messages import SystemMessage, HumanMessage

# --- Configuration & data loading ---
load_dotenv()

base_dir = Path(__file__).parent
with open(base_dir/"po_database.json", "r", encoding = "utf-8") as f:
    po_database = json.load(f)

escalation_threshold = 1000     # Escalate to human if variance exceeds $1,000

llm = init_chat_model(
    model = "openai/gpt-oss-120b",
    model_provider = "groq",
    temperature = 0
)


# --- Schemas and Graph State ---
class LineItem(BaseModel):
    item_name : str = Field(description="Name or description of the product/service")
    quantity : int = Field(description="Number of units billed")
    unit_price : float = Field(description="Price per single unit")
    line_total : float = Field(description="Total billed for this line item")

class ExtractedInvoice(BaseModel):
    invoice_number : str = Field(description="Unique invoice ID")
    po_number : Optional[str] = Field(default=None, description="Referenced Purchase Order number, if present")
    vendor_name : str = Field(description="Name of the vendor")
    line_items : List[LineItem] = Field(description="List of all billed items")
    stated_total : float = Field(description="Grand total stated on the invoice")

class InvoiceState(TypedDict):
    raw_invoice : str
    extracted_invoice : Optional[ExtractedInvoice]
    audit_status : Optional[str]                    # "APPROVED", "DISPUTE" or "ESCALATE"
    discrepancies : List[str]                       # Human-readable list of every error found
    total_variance : float                          # Invoice total minus PO approved total
    final_action : Optional[str]                    # Final outcome logged to ERP
    dispute_email : Optional[str]                   # Drafted email if disputed


# --- Node definitions ---
structured_llm = llm.with_structured_output(ExtractedInvoice)

extraction_prompt = """
        Extract invoice details strictly from the provided text. 
        Do not recalculate or fix math errors—extract the exact numbers stated by the vendor.
        If a PO number is missing, return null.
"""

def extract_invoice_node(state : InvoiceState) -> dict:
    result = structured_llm.invoke([
        SystemMessage(content = extraction_prompt),
        HumanMessage(content = state["raw_invoice"])
    ])
    return {"extracted_invoice" : result}

def audit_node(state : InvoiceState) -> dict:
    inv = state["extracted_invoice"]
    discrepancies = []

    # 1. Check if PO exists
    if not inv.po_number or inv.po_number not in po_database:
        return {
            "audit_status" : "ESCALATE",
            "discrepancies" : [f"Missing or unrecognized PO number: {inv.po_number}"],
            "total_variance" : inv.stated_total
        }
        
    po = po_database[inv.po_number]

    # 2. Check vendor's own internal math
    calculated_total = sum(item.quantity * item.unit_price for item in inv.line_items)
    if abs(calculated_total - inv.stated_total) > 0.01:
        discrepancies.append(f"Vendor math error: line items sum to ${calculated_total:.2f}, but stated total is ${inv.stated_total:.2f}.")

    # 3. Compare each billed line item against the PO
    po_items = po["items"]

    for item in inv.line_items:
        # Checking for case-sensitive
        matched_key = next(
            (k for k in po_items if k.lower() in item.item_name.lower() or item.item_name.lower() in k.lower()),
            None
        )

        if not matched_key:
            discrepancies.append(f"Unapproved item billed: '{item.item_name}' (${item.line_total:.2f}).")
            continue

        po_item = po_items[matched_key]
        if item.quantity != po_item["quantity"]:
            discrepancies.append(f"Quantity mismatch for '{matched_key}': billed {item.quantity}, PO approved {po_item['quantity']}.")

        if abs(item.unit_price - po_item["unit_price"]) > 0.01:
            discrepancies.append(f"Unit price mismatch for '{matched_key}': billed ${item.unit_price:.2f}, PO approved ${po_item['unit_price']:.2f}.")

    # 4. Calculate variance and assign routing status
    variance = round((inv.stated_total - po["approved_total"]), 2)
    if not discrepancies and abs(variance) <= 0.01:
        status = "APPROVED"
    elif abs(variance) > escalation_threshold:
        status = "ESCALATE"
    else:
        status = "DISPUTE"

    return {
        "audit_status" : status,
        "discrepancies" : discrepancies,
        "total_variance" : variance
    }

def auto_approve_node(state : InvoiceState) -> dict:
    inv = state["extracted_invoice"]
    return {
        "final_action" : f"AUTO-APPROVED: Scheduled ${inv.stated_total:.2f} payment to {inv.vendor_name} (Ref: {inv.po_number})."
    }

def draft_dispute_node(state: InvoiceState) -> dict:
    inv = state["extracted_invoice"]
    issues_text = "\n".join(f"- {d}" for d in state["discrepancies"])

    email_prompt = f"""You are a Purchasing Officer.
        Draft a concise, polite Accounts Payable dispute email to {inv.vendor_name} regarding Invoice {inv.invoice_number} (PO: {inv.po_number}).

        Discrepancies found:
        {issues_text}

        Total variance: ${state['total_variance']:.2f}

        Instructions:
        - Include a clear subject line referencing the invoice and PO number.
        - Request a corrected invoice before payment can be released.
        - Sign off as "Purchasing Officer"
        - Keep the email body under 120 words.
        - Output only the email (no introductory text)."""

    response = llm.invoke([HumanMessage(content=email_prompt)])

    return {
        "dispute_email": response.content,
        "final_action": f"DISPUTED: Drafted vendor dispute email for {inv.invoice_number}."
    }

def human_review_node(state : InvoiceState) -> dict:
    inv = state["extracted_invoice"]

    # Pause execution and surface context to the human reviewer
    decision = interrupt({
        "message" : "High-risk invoice requires manager approval.",
        "invoice_number" : inv.invoice_number,
        "vendor" : inv.vendor_name,
        "stated_total" : inv.stated_total,
        "discrepancies" : state["discrepancies"],
        "options" : ["approve", "reject"]
    })

    if str(decision).strip().lower() == "approve":
        return {
            "final_action" : f"MANUALLY APPROVED by manager: ${inv.stated_total:.2f} to {inv.vendor_name}."
        }
    else:
        return {
            "final_action" : f"REJECTED by manager: Payment blocked for {inv.invoice_number}."
        }


# --- Conditional router & Graph compilation ---
def route_after_audit(state : InvoiceState) -> dict:
    status = state["audit_status"]

    if status == "APPROVED":
        return "auto_approve"
    elif status == "DISPUTE":
        return "draft_dispute"
    return "human_review"

builder = StateGraph(InvoiceState)

builder.add_node("extract invoice", extract_invoice_node)
builder.add_node("audit invoice", audit_node)
builder.add_node("auto approve", auto_approve_node)
builder.add_node("draft dispute", draft_dispute_node)
builder.add_node("human review", human_review_node)

builder.add_edge(START, "extract invoice")
builder.add_edge("extract invoice", "audit invoice")
builder.add_conditional_edges("audit invoice", route_after_audit, {
    "auto_approve" : "auto approve",
    "draft_dispute" : "draft dispute",
    "human_review" : "human review"
})
builder.add_edge("auto approve", END)
builder.add_edge("draft dispute", END)
builder.add_edge("human review", END)

final_graph = builder.compile(checkpointer = MemorySaver())