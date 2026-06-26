import os
import json
import asyncio
from pathlib import Path
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types
from expense_agent.agent import app

# Load .env file for local environment setup (GEMINI_API_KEY, etc.)
env_path = Path(__file__).parent.parent.parent / ".env"
if env_path.exists():
    with open(env_path, "r") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, val = line.split("=", 1)
                os.environ[key.strip()] = val.strip()

# Ensure we use Gemini Developer API (AI Studio)
os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "False")

async def run_case(case):
    eval_case_id = case["eval_case_id"]
    prompt_content = case["prompt"]
    prompt_text = prompt_content["parts"][0]["text"]
    
    print(f"[{eval_case_id}] Running inference...")
    
    # Initialize fresh session and runner
    session_service = InMemorySessionService()
    session = await session_service.create_session(user_id="test-eval-user", app_name="expense_agent")
    runner = Runner(app=app, session_service=session_service)
    
    all_events = []
    user_message = types.Content(
        role="user",
        parts=[types.Part.from_text(text=prompt_text)]
    )
    
    invocation_id = None
    decision_needed = False
    
    async for event in runner.run_async(
        new_message=user_message,
        user_id="test-eval-user",
        session_id=session.id
    ):
        all_events.append(event)
        if event.invocation_id:
            invocation_id = event.invocation_id
        if event.long_running_tool_ids and "decision" in event.long_running_tool_ids:
            decision_needed = True
            
    # Handle and automate human decisions
    if decision_needed:
        # Automate decision: Reject prompt injections and high-risk manual cases, Approve others
        if "reject" in eval_case_id or "injection" in eval_case_id:
            decision_value = "Reject"
        else:
            decision_value = "Approve"
            
        print(f"[{eval_case_id}] Interrupt detected. Automating human decision as: {decision_value}")
        
        # Build function response part to resume
        fr_part = types.Part(
            function_response=types.FunctionResponse(
                name="adk_request_input",
                id="decision",
                response={"result": decision_value}
            )
        )
        resume_msg = types.Content(
            role="user",
            parts=[fr_part]
        )
        
        # Resume execution
        async for res_event in runner.run_async(
            new_message=resume_msg,
            user_id="test-eval-user",
            session_id=session.id,
            invocation_id=invocation_id
        ):
            all_events.append(res_event)
            
    # Serialize and clean events to match the strict Event schema expected by Vertex AI / GenAI Evaluation SDK (using python snake_case attributes)
    def clean_function_response(fr):
        if not isinstance(fr, dict):
            return fr
        allowed_keys = {"name", "id", "response", "parts", "scheduling", "will_continue"}
        clean_fr = {}
        for k in allowed_keys:
            val = fr.get(k)
            if val is None and k == "will_continue":
                val = fr.get("willContinue")
            if val is not None:
                if k == "parts" and isinstance(val, list):
                    clean_fr[k] = [clean_part(p) for p in val]
                else:
                    clean_fr[k] = val
        return clean_fr

    def clean_part(p):
        if not isinstance(p, dict):
            return p
        allowed_keys = {
            "text", "inline_data", "file_data", "function_call", "function_response",
            "thought", "thought_signature", "video_metadata", "tool_call", "tool_response",
            "part_metadata", "media_resolution"
        }
        alias_map = {
            "inline_data": "inlineData",
            "file_data": "fileData",
            "function_call": "functionCall",
            "function_response": "functionResponse",
            "thought_signature": "thoughtSignature",
            "video_metadata": "videoMetadata",
            "tool_call": "toolCall",
            "tool_response": "toolResponse",
            "part_metadata": "partMetadata",
            "media_resolution": "mediaResolution"
        }
        clean_p = {}
        for k in allowed_keys:
            val = p.get(k)
            if val is None and k in alias_map:
                val = p.get(alias_map[k])
            if val is not None:
                if k == "function_response":
                    clean_p[k] = clean_function_response(val)
                else:
                    clean_p[k] = val
        return clean_p

    def clean_content(c):
        if not isinstance(c, dict):
            return c
        allowed_keys = {"parts", "role"}
        clean_c = {}
        for k in allowed_keys:
            val = c.get(k)
            if val is not None:
                if k == "parts" and isinstance(val, list):
                    clean_c[k] = [clean_part(part) for part in val]
                else:
                    clean_c[k] = val
        return clean_c

    def clean_event(e_dict):
        if not isinstance(e_dict, dict):
            return e_dict
        
        clean_e = {}
        # 1. Map 'author'
        if "author" in e_dict and e_dict["author"] is not None:
            clean_e["author"] = str(e_dict["author"])
            
        # 2. Map 'content'
        if "content" in e_dict and e_dict["content"] is not None:
            clean_e["content"] = clean_content(e_dict["content"])
            
        # 3. Map 'event_time'
        event_time_val = None
        for k in ["event_time", "eventTime", "creation_timestamp", "creationTimestamp"]:
            if k in e_dict and e_dict[k] is not None:
                event_time_val = e_dict[k]
                break
        if event_time_val is None and "timestamp" in e_dict and e_dict["timestamp"] is not None:
            import datetime
            try:
                ts = float(e_dict["timestamp"])
                dt = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc)
                event_time_val = dt.isoformat()
            except Exception:
                pass
        if event_time_val is not None:
            clean_e["event_time"] = event_time_val
            
        # 4. Map 'state_delta'
        state_delta = None
        if "actions" in e_dict and isinstance(e_dict["actions"], dict):
            state_delta = e_dict["actions"].get("state_delta")
        elif "state_delta" in e_dict:
            state_delta = e_dict["state_delta"]
        if state_delta is not None:
            clean_e["state_delta"] = state_delta
                
        return clean_e

    serialized_events = []
    for e in all_events:
        try:
            raw_dict = json.loads(e.model_dump_json(exclude_unset=True))
        except Exception:
            raw_dict = e.model_dump(mode='json')
        serialized_events.append(clean_event(raw_dict))
            
    # Find final response text
    final_text = ""
    for e in reversed(all_events):
        if e.content and e.content.parts:
            texts = [p.text for p in e.content.parts if p.text]
            if texts:
                final_text = "".join(texts)
                break
                
    response_content = {
        "role": "model",
        "parts": [{"text": final_text}]
    }
    
    print(f"[{eval_case_id}] Completed. Final response: {final_text}")
    
    return {
        "eval_case_id": eval_case_id,
        "prompt": prompt_content,
        "agent_data": {
            "turns": [
                {
                    "turn_index": 0,
                    "turn_id": "turn_0",
                    "events": serialized_events
                }
            ]
        },
        "responses": [
            {
                "response": response_content
            }
        ]
    }

async def main():
    dataset_path = Path(__file__).parent / "datasets" / "basic-dataset.json"
    output_path = Path(__file__).parent.parent.parent / "artifacts" / "traces" / "generated_traces.json"
    
    # Load cases
    with open(dataset_path, "r", encoding="utf-8") as f:
        dataset = json.load(f)
    cases = dataset.get("eval_cases", [])
    
    print(f"Running trace generation for {len(cases)} cases...")
    
    merged_cases = []
    for case in cases:
        merged_case = await run_case(case)
        merged_cases.append(merged_case)
        
    # Write to output file
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump({"eval_cases": merged_cases}, f, indent=2)
        
    print(f"Successfully generated {len(merged_cases)} traces at: {output_path}")

if __name__ == "__main__":
    asyncio.run(main())
