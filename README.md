# AI Boardroom — Your Personal Board of Directors

A multi-agent system that simulates a full startup advisory board — Investor,
CTO, Marketing Chief, Ops Director, Risk Officer, Competitive Analyst, and a
Devil's Advocate — reviewing your idea independently, debating it, and handing
down a final, honest verdict with a scorecard and action plan.

## Problem

Most people with a startup idea have no access to investors, experienced
founders, CTOs, or strategists to pressure-test it before they spend months
building the wrong thing. Professional advice is expensive and gated. A single
chatbot gives one flattened opinion; it doesn't argue with itself, and it
doesn't surface the disagreement that real boardrooms produce — which is
usually where the useful insight is.

## Solution

AI Boardroom runs **seven independent agents**, each with a distinct persona,
lens, and incentive, against the same startup brief — then makes them argue
with each other, then synthesizes a final decision. The debate isn't
decorative: forcing agents to explicitly respond to each other's weakest
points surfaces blind spots a single pass wouldn't catch (e.g., the Investor
loves the market size, the Devil's Advocate points out three existing
products that already do this).

## Architecture

```
                     ┌─────────────────────────────┐
   User brief  ───▶  │   BoardPipeline (Sequential) │
                     └───────────────┬─────────────┘
                                     │
                 ┌───────────────────┼───────────────────┐
                 ▼                                        
   ┌─────────────────────────────────────────────────┐    
   │   InitialAssessmentPanel (ParallelAgent)         │    
   │   7 LlmAgents run concurrently:                  │    
   │   Investor* ─ CTO ─ Marketing ─ Ops ─ Risk ─      │    
   │   Competitor* ─ Devil's Advocate                  │    
   │   (* = calls tools on the MCP server below)       │    
   └───────────────────────┬───────────────────────────┘    
                            ▼                                
                  ┌───────────────────┐                      
                  │   debate_agent     │  reads all 7 outputs 
                  │  (LlmAgent)        │  from session state   
                  └─────────┬─────────┘                      
                            ▼                                
                  ┌───────────────────┐                      
                  │ chairperson_agent  │  final verdict,       
                  │  (LlmAgent)        │  scorecard, plan      
                  └───────────────────┘                      

   ┌──────────────────────────────┐        MCP protocol
   │  MCP Market Intel Server      │◀──────────────────────┐
   │  (mcp_server/server.py)       │                        │
   │  tools: competitor_lookup,    │────────────────────────┘
   │         estimate_market_size  │   (Investor + Competitor agents)
   └──────────────────────────────┘
```

**Why this maps to the course's key concepts:**

| Concept | Where | How |
|---|---|---|
| Multi-agent system (ADK) | `agent/board_agents.py` | 7 `LlmAgent` personas inside a `ParallelAgent`, feeding a debate `LlmAgent`, feeding a chairperson `LlmAgent`, composed into one `SequentialAgent` pipeline. State flows between stages via `output_key` and `{placeholder}` instruction templating. |
| MCP Server | `mcp_server/server.py` | A standalone FastMCP server exposing `competitor_lookup` and `estimate_market_size` as real MCP tools over Streamable HTTP, consumed by the Investor and Competitor agents via `MCPToolset`. Runs as an independent, separately-deployable process. |
| Security features | `api/main.py` | Env-var-only secrets, Pydantic input validation with hard length caps, in-memory rate limiting, restrictive CORS, and user data kept out of agent instruction strings (only in session state) to dampen prompt injection. |
| Deployability | `Dockerfile` + this README | Containerized FastAPI service, deployable to Cloud Run; MCP server deploys the same way as a second service. |
| Antigravity | *(shown in demo video)* | This project was built using Google Antigravity's agent-first IDE workflow — see the video for the build walkthrough. |

## Project structure

```
ai-boardroom-adk/
├── agent/board_agents.py    # ADK multi-agent pipeline definition
├── mcp_server/server.py     # Custom MCP server (competitor + market-size tools)
├── api/main.py              # FastAPI service wrapping the ADK Runner
├── frontend/index.html      # Demo UI (talks to the API only, no AI calls in-browser)
├── Dockerfile               # Container build for the API service
├── requirements.txt
└── .env.example             # Copy to .env and fill in your own key — never commit .env
```

## Setup (local)

```bash
git clone <your-repo-url>
cd ai-boardroom-adk
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# edit .env and set GOOGLE_API_KEY (https://aistudio.google.com/app/apikey)

# Terminal 1 — start the MCP market intelligence server
python mcp_server/server.py

# Terminal 2 — start the API (loads .env, runs the ADK pipeline)
uvicorn api.main:app --reload --port 8000

# Terminal 3 — serve the frontend
cd frontend && python -m http.server 5500
# open http://localhost:5500 in a browser
```

You can also inspect/test the agent pipeline directly with ADK's own dev UI:

```bash
adk web agent/
```

## Deployment (Cloud Run)

```bash
# 1. Deploy the MCP server as its own service
gcloud run deploy ai-boardroom-mcp \
  --source mcp_server/ \
  --region us-central1 \
  --no-allow-unauthenticated

# 2. Deploy the API, pointing it at the MCP server's URL
gcloud run deploy ai-boardroom-api \
  --source . \
  --region us-central1 \
  --set-env-vars MCP_SERVER_URL=<mcp-service-url>/mcp \
  --set-secrets GOOGLE_API_KEY=boardroom-google-key:latest \
  --allow-unauthenticated
```

Store `GOOGLE_API_KEY` in Secret Manager (`boardroom-google-key`) rather than
as a plain env var in production — the `--set-secrets` flag above pulls it in
at runtime without it ever appearing in your deploy command history or logs.

## Security notes

- **No API keys in code.** Every credential is read from the environment
  (`.env` locally, Secret Manager in production) and is never logged,
  returned in a response, or written to session state.
- **Input validation.** `BoardBrief` (Pydantic) enforces hard length caps on
  every field, preventing oversized payloads from inflating token cost.
- **Rate limiting.** A simple sliding-window limiter in `api/main.py` caps
  requests per client IP — swap for Redis-backed limiting behind a load
  balancer in a real multi-instance deployment.
- **Prompt-injection dampening.** User-supplied text only ever enters the
  pipeline as `session.state["startup_brief"]` — a data value substituted
  into a fixed, developer-authored instruction template — never concatenated
  directly into an agent's system instruction.
- **MCP server has no external network calls or secrets**, so it's safe to
  run in an untrusted or sandboxed context.

## What we'd build next

- Give the Devil's Advocate agent its own MCP tool for pulling recent startup
  failure post-mortems to argue from real cases instead of heuristics
- Let the user reply mid-debate and have the board react
- Persist sessions so a founder can return to a past board review and track
  how their idea evolved
