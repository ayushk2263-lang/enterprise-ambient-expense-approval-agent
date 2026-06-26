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
import os
import json
import logging
from dotenv import load_dotenv

load_dotenv()
import os

print("GEMINI_API_KEY loaded:", bool(os.getenv("GEMINI_API_KEY")))
from fastapi import FastAPI, Request
from starlette.middleware.base import BaseHTTPMiddleware
from google.adk.cli.fast_api import get_fast_api_app
from expense_agent.app_utils.typing import Feedback

# 1. Configure standard Python logging for console logs
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


# 2. Middleware to normalize fully-qualified Pub/Sub subscription names
class NormalizePubSubSubscriptionMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] == "POST" and scope["path"].endswith("/trigger/pubsub"):
            # Read the entire body
            body = b""
            more_body = True
            while more_body:
                message = await receive()
                body += message.get("body", b"")
                more_body = message.get("more_body", False)

            try:
                body_json = json.loads(body)
                if "subscription" in body_json and isinstance(body_json["subscription"], str):
                    full_sub = body_json["subscription"]
                    # Normalize: projects/my-project/subscriptions/my-subscription -> my-subscription
                    short_sub = full_sub.split("/")[-1]
                    body_json["subscription"] = short_sub
                    
                    # Reconstruct body
                    body = json.dumps(body_json).encode("utf-8")
                    logger.info(f"Normalized subscription from '{full_sub}' to '{short_sub}'")
            except Exception as e:
                logger.error(f"Failed to normalize subscription: {e}")

            # Re-create receive function with modified body
            async def new_receive():
                return {"type": "http.request", "body": body, "more_body": False}

            await self.app(scope, new_receive, send)
        else:
            await self.app(scope, receive, send)


# 3. Setup App Paths
AGENT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
session_service_uri = None

# 4. Initialize get_fast_api_app for ambient processing
# web=True (enables chat UI), trigger_sources=["pubsub"] (enables trigger endpoint)
app: FastAPI = get_fast_api_app(
    agents_dir=AGENT_DIR,
    web=True,
    trigger_sources=["pubsub"],
    allow_origins=None,
    session_service_uri=session_service_uri,
    otel_to_cloud=False,  # Telemetry disabled
)
app.title = "ambient-expense-agent"
app.description = "API for interacting with the Ambient Expense Agent"

# Add the subscription normalization middleware to the FastAPI app
app.add_middleware(NormalizePubSubSubscriptionMiddleware)


from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse
from google.genai import types

def get_adk_server(app: FastAPI):
    """Extracts the ADK Server (ApiServer or DevServer) instance from the FastAPI app routes."""
    for route in app.routes:
        if hasattr(route, "endpoint") and route.endpoint:
            endpoint = route.endpoint
            if hasattr(endpoint, "__closure__") and endpoint.__closure__:
                for cell in endpoint.__closure__:
                    contents = cell.cell_contents
                    if hasattr(contents, "session_service") and hasattr(contents, "get_runner_async"):
                        return contents
    return None


@app.post("/feedback")
def collect_feedback(feedback: Feedback) -> dict[str, str]:
    """Collect and log feedback."""
    logger.info(f"Feedback received: {feedback.model_dump()}")
    return {"status": "success"}


@app.get("/", response_class=HTMLResponse)
def get_dashboard() -> HTMLResponse:
    """Serves the Manager Approval Dashboard."""
    template_path = os.path.join(os.path.dirname(__file__), "templates", "dashboard.html")
    with open(template_path, "r", encoding="utf-8") as f:
        html_content = f.read()
    return HTMLResponse(content=html_content)


@app.get("/api/pending")
async def get_pending_requests():
    server = get_adk_server(app)
    if not server:
        raise HTTPException(status_code=500, detail="ADK server not found")
        
    session_service = server.session_service
    resp = await session_service.list_sessions(app_name="expense_agent")
    
    pending_requests = []
    for s in resp.sessions:
        # Load full session with events
        full_session = await session_service.get_session(
            app_name="expense_agent",
            user_id=s.user_id,
            session_id=s.id
        )
        if not full_session:
            continue
            
        # Check if session is pending "decision"
        pending_decision = False
        for e in full_session.events:
            if e.content and e.content.parts:
                for part in e.content.parts:
                    if (
                        part.function_call
                        and part.function_call.name == "adk_request_input"
                        and part.function_call.id == "decision"
                    ):
                        pending_decision = True
                    if part.function_response and part.function_response.id == "decision":
                        pending_decision = False
                        
        if pending_decision:
            expense = full_session.state.get("expense", {})
            review_result = full_session.state.get("review_result", {})
            security_alert = full_session.state.get("security_alert", False)
            
            pending_requests.append({
                "session_id": full_session.id,
                "user_id": full_session.user_id,
                "submitter": expense.get("submitter", "Unknown"),
                "amount": expense.get("amount", 0.0),
                "category": expense.get("category", "General"),
                "date": expense.get("date", ""),
                "description": expense.get("description", ""),
                "risk_score": review_result.get("risk_score", 0),
                "risk_factors": review_result.get("risk_factors", []),
                "summary": review_result.get("summary", ""),
                "security_alert": security_alert
            })
            
    return pending_requests


async def resume_workflow(session_id: str, decision: str):
    server = get_adk_server(app)
    if not server:
        raise HTTPException(status_code=500, detail="ADK server not found")
        
    session_service = server.session_service
    resp = await session_service.list_sessions(app_name="expense_agent")
    user_id = None
    for s in resp.sessions:
        if s.id == session_id:
            user_id = s.user_id
            break
            
    if not user_id:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
        
    full_session = await session_service.get_session(
        app_name="expense_agent",
        user_id=user_id,
        session_id=session_id
    )
    if not full_session:
        raise HTTPException(status_code=404, detail="Session not found")
        
    invocation_id = None
    for event in reversed(full_session.events):
        if event.invocation_id:
            invocation_id = event.invocation_id
            break
            
    if not invocation_id:
        raise HTTPException(status_code=400, detail="No invocation_id found for session")
        
    fr_part = types.Part(
        function_response=types.FunctionResponse(
            name="adk_request_input",
            id="decision",
            response={"result": decision}
        )
    )
    resume_msg = types.Content(
        role="user",
        parts=[fr_part]
    )
    
    runner = await server.get_runner_async("expense_agent")
    async for event in runner.run_async(
        new_message=resume_msg,
        user_id=user_id,
        session_id=session_id,
        invocation_id=invocation_id
    ):
        pass
        
    return {"status": "success", "decision": decision}


@app.post("/api/approve/{session_id}")
async def approve_session(session_id: str):
    return await resume_workflow(session_id, "Approve")


@app.post("/api/reject/{session_id}")
async def reject_session(session_id: str):
    return await resume_workflow(session_id, "Reject")


# Move the dashboard route to the front of the routes list to override the default catch-all route
for _i, _r in enumerate(app.routes):
    if _r.path == "/" and hasattr(_r, "endpoint") and _r.endpoint == get_dashboard:
        app.routes.insert(0, app.routes.pop(_i))
        break




# Main execution serving on port 8080
if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8080))
    uvicorn.run(app, host="0.0.0.0", port=port)
