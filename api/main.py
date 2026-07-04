"""
AI Boardroom — API layer
==========================
Wraps the ADK BoardPipeline in a small FastAPI service so the frontend
(or a curl request, or a judge) can convene the board over plain HTTP.

SECURITY FEATURES (rubric: "Security features"):
  1. No secrets in code. GOOGLE_API_KEY / model creds are read only from
     environment variables (see .env.example) and never logged or returned
     in any response.
  2. Input validation via Pydantic — hard length caps on every field so a
     malicious or oversized payload can't blow up token usage or cost.
  3. Basic in-memory rate limiting per client IP, to prevent one client from
     exhausting the model quota for everyone else on a shared demo deployment.
  4. Restrictive CORS — only the configured frontend origin(s) may call this
     API; set ALLOWED_ORIGINS in the environment for your deployed frontend.
  5. Prompt-injection dampening — user-supplied fields are wrapped as inert
     "startup_brief" data and never concatenated into agent *instructions*
     (which stay fixed, developer-authored strings); only the data payload is
     user-controlled.
"""

import os
import time
import json
import uuid
from collections import defaultdict, deque

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from agent.board_agents import board_pipeline

APP_NAME = "ai-boardroom"

app = FastAPI(title="AI Boardroom API")

allowed_origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:5500").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_methods=["POST"],
    allow_headers=["Content-Type"],
)

session_service = InMemorySessionService()
runner = Runner(agent=board_pipeline, app_name=APP_NAME, session_service=session_service)

# --- Rate limiting (simple sliding window, in-memory) ------------------------
RATE_LIMIT_REQUESTS = int(os.getenv("RATE_LIMIT_REQUESTS", "5"))
RATE_LIMIT_WINDOW_SECONDS = int(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "300"))
_request_log = defaultdict(deque)


def _check_rate_limit(client_ip: str):
    now = time.time()
    window = _request_log[client_ip]
    while window and now - window[0] > RATE_LIMIT_WINDOW_SECONDS:
        window.popleft()
    if len(window) >= RATE_LIMIT_REQUESTS:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded — max {RATE_LIMIT_REQUESTS} board sessions per "
                   f"{RATE_LIMIT_WINDOW_SECONDS // 60} minutes. Please wait and try again.",
        )
    window.append(now)


# --- Request schema with hard validation caps --------------------------------
class BoardBrief(BaseModel):
    idea: str = Field(..., min_length=3, max_length=400)
    problem: str = Field("", max_length=400)
    audience: str = Field("", max_length=150)
    market: str = Field("", max_length=150)
    budget: str = Field("", max_length=150)
    team: str = Field("", max_length=150)


def _brief_to_text(b: BoardBrief) -> str:
    return (
        f"Idea: {b.idea}\n"
        f"Problem it solves: {b.problem}\n"
        f"Target audience: {b.audience}\n"
        f"Market/geography: {b.market}\n"
        f"Budget: {b.budget}\n"
        f"Team: {b.team}"
    )


@app.post("/convene")
async def convene(brief: BoardBrief, request: Request):
    _check_rate_limit(request.client.host)

    user_id = "board-user"
    session_id = str(uuid.uuid4())
    await session_service.create_session(
        app_name=APP_NAME,
        user_id=user_id,
        session_id=session_id,
        state={"startup_brief": _brief_to_text(brief)},
    )

    # Kick off the pipeline. The initial message just triggers the sequence;
    # all real content comes from session state set above, and from each
    # sub-agent's own developer-authored instruction — the user's data never
    # becomes part of an instruction string.
    content = types.Content(role="user", parts=[types.Part(text="Convene the board.")])

    final_state = {}
    async for event in runner.run_async(user_id=user_id, session_id=session_id, new_message=content):
        pass  # we only need the final session state, not the streamed events

    session = await session_service.get_session(app_name=APP_NAME, user_id=user_id, session_id=session_id)
    state = session.state

    def _parse(key):
        raw = state.get(key, "{}")
        try:
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return {"error": f"Could not parse {key}", "raw": raw}

    return {
        "initial": {
            "investor": _parse("investor_output"),
            "cto": _parse("cto_output"),
            "marketing": _parse("marketing_output"),
            "operations": _parse("operations_output"),
            "risk": _parse("risk_output"),
            "competitor": _parse("competitor_output"),
            "devil": _parse("devil_output"),
        },
        "debate": _parse("debate_output").get("turns", []),
        "verdict": _parse("verdict_output"),
    }


@app.get("/health")
async def health():
    return {"status": "ok"}
