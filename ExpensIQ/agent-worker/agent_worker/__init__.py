"""ExpensIQ agent-worker.

Isolated process that will host the existing ADK expense agent with a durable
PostgreSQL session backend (Tier B). Phase 3 provides configuration and
preflight verification only; agent execution and the AgentClient implementation
arrive in Phase 5.

Why a separate process and package:
  * importing ``expense_agent.agent`` mutates process-wide environment variables
    (it writes ``GOOGLE_GENAI_USE_VERTEXAI``), so it must not happen in the API
    process (docs/INTEGRATION.md §7, risk 1);
  * ADK database dependencies stay out of the API image;
  * the original repository is consumed read-only via ``PYTHONPATH``, never
    installed or modified.
"""

__version__ = "0.1.0"
