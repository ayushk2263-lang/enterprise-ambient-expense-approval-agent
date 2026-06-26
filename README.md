# Enterprise Ambient Expense Approval Agent

> An AI-powered enterprise expense approval system built with **Google ADK 2.3**, **Gemini**, **FastAPI**, and **Ambient Agents**, featuring Human-in-the-Loop approvals, security screening, and event-driven workflows.

---

## Overview

Enterprise Ambient Expense Approval Agent is an event-driven AI workflow that automatically processes employee expense submissions.

The system intelligently decides whether an expense can be auto-approved or requires AI risk analysis and human approval. It also protects against sensitive data leakage and prompt injection attacks before any request reaches the language model.

---

## Features

* Event-driven Ambient Agent using Google ADK
* Graph-based workflow execution
* Automatic approval for low-value expenses
* AI-powered risk assessment using Gemini
* Human-in-the-Loop approval workflow
* Pub/Sub trigger support
* FastAPI backend
* PII Redaction (SSNs & Credit Cards)
* Prompt Injection Detection
* Interactive Manager Approval Dashboard
* Local evaluation with Agents CLI

---

## Workflow

```
Expense Submission
        │
        ▼
 Parse Payload
        │
        ▼
 Route Expense
        │
        ├───────────────┐
        │               │
 Amount < $100      Amount ≥ $100
        │               │
        ▼               ▼
 Auto Approve     Security Checkpoint
                          │
              ┌───────────┴───────────┐
              │                       │
      Prompt Injection?           Clean Request
              │                       │
              ▼                       ▼
     Human Review             Gemini Risk Review
              │                       │
              └───────────┬───────────┘
                          ▼
                Human Approval Dashboard
                          │
                          ▼
                    Final Decision
```

---

## Technology Stack

* Python
* Google ADK 2.3
* Google Gemini API
* FastAPI
* Pub/Sub
* Agents CLI
* Pydantic

---

## Security Features

* Prompt Injection Defense
* PII Redaction
* Human-in-the-Loop Verification
* Secure Workflow Routing

---

## Evaluation

The agent was evaluated locally using Agents CLI with synthetic evaluation datasets covering:

* Auto-approved expenses
* High-value manual approvals
* High-risk manual rejections
* PII redaction
* Prompt injection attacks

---

## Project Structure

```
expense_agent/
tests/
artifacts/
Makefile
pyproject.toml
README.md
Dockerfile
```

---

## Getting Started

### Clone the repository

```bash
git clone <repository-url>
cd ambient-expense-agent
```

### Install dependencies

```bash
uv sync
```

### Configure environment

Create a `.env` file:

```env
GEMINI_API_KEY=YOUR_API_KEY
GOOGLE_GENAI_USE_VERTEXAI=False
EXPENSE_THRESHOLD=100
```

### Run the application

```bash
uv run python -m expense_agent.fast_api_app
```

Open:

```
http://127.0.0.1:8082/
```

---

## Future Improvements

* Cloud Run deployment
* Slack / Email notifications
* Role-based authentication
* Database integration
* Cloud Storage & Eventarc triggers
* Analytics dashboard

---

## License

Apache 2.0
