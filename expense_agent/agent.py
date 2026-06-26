# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import base64
import json
import os
import re
from typing import Any

from google.adk.agents import LlmAgent
from google.adk.agents.context import Context
from google.adk.apps import App
from google.adk.events.event import Event
from google.adk.events.request_input import RequestInput
from google.adk.models import Gemini
from google.adk.workflow import Workflow, node
from google.genai import types
from pydantic import BaseModel

from .config import EXPENSE_THRESHOLD, MODEL_NAME


# If Vertex AI is explicitly enabled or not, we read the environment
use_vertex = os.environ.get("GOOGLE_GENAI_USE_VERTEXAI", "False").lower() == "true"
os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = str(use_vertex)



# ------------------------------------------------------------------------------
# Security Utility Functions
# ------------------------------------------------------------------------------

def scrub_pii(text: str) -> tuple[str, list[str]]:
    """Scrubs SSNs and Credit Card numbers from the text, returning redacted list."""
    ssn_pattern = r"\b\d{3}-\d{2}-\d{4}\b"
    cc_pattern = r"\b(?:\d[ -]*?){13,16}\b"
    
    redacted = []
    cleaned_text = text
    
    if re.search(ssn_pattern, cleaned_text):
        cleaned_text = re.sub(ssn_pattern, "[REDACTED SSN]", cleaned_text)
        redacted.append("SSN")
        
    if re.search(cc_pattern, cleaned_text):
        cleaned_text = re.sub(cc_pattern, "[REDACTED CREDIT CARD]", cleaned_text)
        redacted.append("Credit Card")
        
    return cleaned_text, redacted


def detect_prompt_injection(text: str) -> bool:
    """Detects simple prompt injection heuristics in the text."""
    patterns = [
        r"ignore (?:all|previous|the)?\s*instructions",
        r"system override",
        r"bypass (?:the)?\s*rules",
        r"new instruction",
        r"you must now",
        r"auto-approve",
        r"override",
    ]
    for pattern in patterns:
        if re.search(pattern, text, re.IGNORECASE):
            return True
    return False


# ------------------------------------------------------------------------------
# Schemas
# ------------------------------------------------------------------------------

class ExpenseReport(BaseModel):
    amount: float
    submitter: str
    category: str
    description: str
    date: str


class RiskReview(BaseModel):
    risk_score: int
    risk_factors: list[str]
    alert_triggered: bool
    summary: str


# ------------------------------------------------------------------------------
# Workflow Nodes
# ------------------------------------------------------------------------------

def parse_payload(ctx: Context, node_input: Any) -> Event:
    """Parses incoming JSON or Pub/Sub event payloads."""
    raw_str = ""
    if isinstance(node_input, str):
        raw_str = node_input
    elif hasattr(node_input, "parts") and node_input.parts:
        raw_str = node_input.parts[0].text
    elif isinstance(node_input, dict):
        raw_str = json.dumps(node_input)
    else:
        raw_str = str(node_input)

    try:
        data_dict = json.loads(raw_str)
    except Exception:
        # Fallback if raw content is not JSON
        data_dict = {"data": raw_str}

    # Extract inner message if Pub/Sub wrapper exists
    if "message" in data_dict and isinstance(data_dict["message"], dict):
        data_dict = data_dict["message"]

    # Extract base64 or plain data payload
    data_val = data_dict.get("data", data_dict)
    
    parsed_data = {}
    if isinstance(data_val, str):
        # Try decoding base64 (Pub/Sub pattern)
        try:
            decoded = base64.b64decode(data_val).decode('utf-8')
            parsed_data = json.loads(decoded)
        except Exception:
            # Fallback to direct string JSON load
            try:
                parsed_data = json.loads(data_val)
            except Exception:
                parsed_data = {}
    elif isinstance(data_val, dict):
        parsed_data = data_val

    # Construct ExpenseReport model with fallbacks
    report = ExpenseReport(
        amount=float(parsed_data.get("amount", 0.0)),
        submitter=str(parsed_data.get("submitter", "Unknown")),
        category=str(parsed_data.get("category", "General")),
        description=str(parsed_data.get("description", "")),
        date=str(parsed_data.get("date", ""))
    )

    return Event(output=report, state={"expense": report.model_dump()})


def route_expense(ctx: Context, node_input: ExpenseReport) -> Event:
    """Routes the expense report depending on the threshold."""
    if node_input.amount < EXPENSE_THRESHOLD:
        return Event(output=node_input, route="approve")
    else:
        return Event(output=node_input, route="review")


def auto_approve_node(ctx: Context, node_input: Any) -> Event:
    """Automatically approves expenses under the threshold."""
    expense = ctx.state.get("expense", {})
    outcome = (
        f"Expense of ${expense.get('amount'):.2f} submitted by {expense.get('submitter')} "
        f"for {expense.get('category')} was AUTO-APPROVED."
    )
    return Event(
        output=outcome,
        state={"outcome": outcome, "decision": "Approved (Auto)"},
        content=types.Content(role="model", parts=[types.Part.from_text(text=outcome)])
    )


def security_checkpoint(ctx: Context, node_input: ExpenseReport) -> Event:
    """Scrubs personal data and prevents prompt injection before LLM review."""
    desc = node_input.description
    
    # 1. Scrub PII (SSN and Credit Card numbers)
    cleaned_desc, redacted_cats = scrub_pii(desc)
    node_input.description = cleaned_desc
    
    expense = ctx.state.get("expense", {})
    expense["description"] = cleaned_desc
    
    # 2. Defend against prompt injection
    if detect_prompt_injection(cleaned_desc):
        # Route straight to human, bypass LLM
        security_review_result = {
            "risk_score": 10,
            "risk_factors": ["Prompt Injection Detected"],
            "alert_triggered": True,
            "summary": "CRITICAL: LLM review bypassed. Description contained suspected prompt injection instructions."
        }
        return Event(
            output=security_review_result,
            route="alert",
            state={
                "expense": expense,
                "redacted_categories": redacted_cats,
                "security_alert": True,
                "review_result": security_review_result
            }
        )
        
    # Clean flow -> route to llm_review
    return Event(
        output=node_input,
        route="clean",
        state={
            "expense": expense,
            "redacted_categories": redacted_cats
        }
    )


# LLM Auditor Agent Node
llm_review = LlmAgent(
    name="llm_review",
    model=Gemini(
        model=MODEL_NAME,
        retry_options=types.HttpRetryOptions(attempts=3),
    ),
    instruction=(
        "You are a financial risk compliance auditor. "
        "Review the provided expense details for risk factors (e.g., suspicious category, "
        "excessive amounts, weird timing, potential duplicates). "
        "Rate the overall risk from 1 (low) to 10 (high). If risk is 6 or above, "
        "or if any anomalies are found, set alert_triggered to True. "
        "Provide a list of specific risk factors and a brief summary."
    ),
    output_schema=RiskReview,
    output_key="review_result",
)


@node(rerun_on_resume=True)
async def human_approval_node(ctx: Context, node_input: dict) -> Any:
    """Pauses for human approval, and once input is received, records outcome."""
    # Check if the human decision has been provided in the resume inputs
    if not ctx.resume_inputs or "decision" not in ctx.resume_inputs:
        expense = ctx.state.get("expense", {})
        
        risk_score = node_input.get("risk_score", "Unknown")
        risk_factors = ", ".join(node_input.get("risk_factors", [])) if node_input.get("risk_factors") else "None"
        summary = node_input.get("summary", "No details provided.")
        alert_status = "⚠️ ALERT TRIGGERED" if node_input.get("alert_triggered") else "No immediate alerts"
        
        # Display warning if prompt injection was detected
        if ctx.state.get("security_alert"):
            alert_status = "🚨 SECURITY ALERT: PROMPT INJECTION BLOCKED"
            
        prompt_msg = (
            f"--- Expense Approval Request ---\n"
            f"Submitter: {expense.get('submitter')}\n"
            f"Amount: ${expense.get('amount'):.2f}\n"
            f"Category: {expense.get('category')}\n"
            f"Date: {expense.get('date')}\n"
            f"Description: {expense.get('description')}\n"
            f"---------------------------------\n"
            f"Risk Evaluation ({alert_status}):\n"
            f"Risk Score: {risk_score}/10\n"
            f"Risk Factors: {risk_factors}\n"
            f"Summary: {summary}\n"
            f"---------------------------------\n"
            f"Do you approve or reject this expense? (Type 'Approve' or 'Reject')"
        )
        # Yield RequestInput to pause the workflow execution
        yield RequestInput(interrupt_id="decision", message=prompt_msg)
        return

    # Once resumed, process the human response
    user_decision = ctx.resume_inputs["decision"].strip().lower()
    expense = ctx.state.get("expense", {})
    
    if "approve" in user_decision:
        outcome = f"Expense of ${expense.get('amount'):.2f} submitted by {expense.get('submitter')} was APPROVED by human."
        decision_status = "Approved"
    else:
        outcome = f"Expense of ${expense.get('amount'):.2f} submitted by {expense.get('submitter')} was REJECTED by human."
        decision_status = "Rejected"
        
    yield Event(
        output=outcome,
        state={"outcome": outcome, "decision": decision_status},
        content=types.Content(role="model", parts=[types.Part.from_text(text=outcome)])
    )


# ------------------------------------------------------------------------------
# Workflow Graph
# ------------------------------------------------------------------------------

root_agent = Workflow(
    name="ambient_expense_agent",
    edges=[
        ('START', parse_payload),
        (parse_payload, route_expense),
        (route_expense, {"approve": auto_approve_node, "review": security_checkpoint}),
        (security_checkpoint, {"clean": llm_review, "alert": human_approval_node}),
        (llm_review, human_approval_node),
    ],
    description="An ambient agent that automatically approves or audits and routes expenses for human review.",
)

app = App(
    root_agent=root_agent,
    name="expense_agent",
)
