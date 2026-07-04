"""
AI Boardroom — Multi-Agent Definition (Google ADK)
=====================================================
Pipeline shape:

    BoardPipeline (SequentialAgent)
      ├── InitialAssessmentPanel (ParallelAgent)      <- 7 personas run concurrently
      │     ├── investor_agent      (uses MCP tool: estimate_market_size)
      │     ├── cto_agent
      │     ├── marketing_agent
      │     ├── operations_agent
      │     ├── risk_agent
      │     ├── competitor_agent    (uses MCP tool: competitor_lookup)
      │     └── devil_agent
      ├── debate_agent                                 <- reads all 7 outputs from session state
      └── chairperson_agent                             <- reads everything, produces final verdict

Each LlmAgent writes its output to session state via `output_key`. Downstream
agents reference earlier outputs directly in their instruction strings using
`{output_key}` placeholders — ADK resolves these from session state at
runtime, which is how state flows through the SequentialAgent without any
manual plumbing.
"""

import os
from google.adk.agents import LlmAgent, ParallelAgent, SequentialAgent
from google.adk.tools.mcp_tool.mcp_toolset import MCPToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StreamableHTTPConnectionParams

MODEL = os.getenv("BOARDROOM_MODEL", "gemini-2.5-flash")
MCP_SERVER_URL = os.getenv("MCP_SERVER_URL", "http://localhost:8080/mcp")

# Single shared connection to our custom MCP server (mcp_server/server.py).
# Individual agents below attach this toolset only where it's relevant to
# their persona — the Investor and Competitor agents, specifically.
market_intel_tools = MCPToolset(
    connection_params=StreamableHTTPConnectionParams(url=MCP_SERVER_URL)
)

JSON_ONLY = (
    "Respond ONLY with valid JSON matching the schema given. No markdown "
    "fences, no preamble, no extra commentary outside the JSON object."
)


def _persona_agent(name, display_name, focus, output_key, tools=None):
    instruction = f"""You are {display_name}, a sharp, experienced member of a startup
advisory board. Your lens is: {focus}. You have reviewed hundreds of pitches
and are not easily impressed. Be specific and realistic — reference concrete
details from the brief below, not generic advice.

Startup brief:
{{startup_brief}}

{JSON_ONLY}
Schema:
{{{{"verdict": "one punchy sentence, max 15 words", "reasoning": "2-3 sentences of specific analysis", "score": <integer 1-10>}}}}
"""
    return LlmAgent(
        name=name,
        model=MODEL,
        instruction=instruction,
        tools=tools or [],
        output_key=output_key,
    )


investor_agent = _persona_agent(
    "investor_agent", "The Investor",
    "market size, revenue model, unit economics, and whether this is fundable",
    "investor_output",
    tools=[market_intel_tools],
)

cto_agent = _persona_agent(
    "cto_agent", "The CTO",
    "technical feasibility, build complexity, stack risk, and time-to-MVP",
    "cto_output",
)

marketing_agent = _persona_agent(
    "marketing_agent", "The Marketing Chief",
    "customer acquisition strategy, positioning, and organic growth potential",
    "marketing_output",
)

operations_agent = _persona_agent(
    "operations_agent", "The Ops Director",
    "scalability, operational logistics, and whether the team can execute this",
    "operations_output",
)

risk_agent = _persona_agent(
    "risk_agent", "The Risk Officer",
    "legal, financial, and failure-mode risks that could kill this",
    "risk_output",
)

competitor_agent = _persona_agent(
    "competitor_agent", "The Competitive Analyst",
    "existing alternatives, substitutes, and what real differentiation looks like",
    "competitor_output",
    tools=[market_intel_tools],
)

devil_agent = _persona_agent(
    "devil_agent", "The Devil's Advocate",
    "ruthlessly challenging the entire premise of the idea, assuming it will fail",
    "devil_output",
)

# --- Phase 1: run all 7 personas concurrently -------------------------------
initial_assessment_panel = ParallelAgent(
    name="InitialAssessmentPanel",
    sub_agents=[
        investor_agent, cto_agent, marketing_agent,
        operations_agent, risk_agent, competitor_agent, devil_agent,
    ],
)

# --- Phase 2: debate ---------------------------------------------------------
debate_agent = LlmAgent(
    name="debate_agent",
    model=MODEL,
    instruction=f"""You are simulating a live debate among the 7 board members
who have just given independent assessments below. Generate a realistic
back-and-forth of 8-10 short turns where they directly challenge each other's
weakest points, especially where scores diverge. The Devil's Advocate should
push back hard on the optimists. Let at least one agent soften their position
by the end.

Investor: {{investor_output}}
CTO: {{cto_output}}
Marketing Chief: {{marketing_output}}
Ops Director: {{operations_output}}
Risk Officer: {{risk_output}}
Competitive Analyst: {{competitor_output}}
Devil's Advocate: {{devil_output}}

Startup brief:
{{startup_brief}}

{JSON_ONLY}
Schema:
{{{{"turns": [{{{{"agent": "exact persona name e.g. The Investor", "message": "1-2 sentences"}}}}]}}}}
""",
    output_key="debate_output",
)

# --- Phase 3: chairperson synthesis -----------------------------------------
chairperson_agent = LlmAgent(
    name="chairperson_agent",
    model=MODEL,
    instruction=f"""You are the Chairperson of this startup advisory board,
synthesizing the independent assessments and the debate into one final,
honest decision. Do not hedge. Do not be generically encouraging.

Individual assessments:
Investor: {{investor_output}}
CTO: {{cto_output}}
Marketing Chief: {{marketing_output}}
Ops Director: {{operations_output}}
Risk Officer: {{risk_output}}
Competitive Analyst: {{competitor_output}}
Devil's Advocate: {{devil_output}}

Debate transcript:
{{debate_output}}

Startup brief:
{{startup_brief}}

{JSON_ONLY}
Schema:
{{{{
 "recommendation": "GO" | "PIVOT" | "NO-GO",
 "recommendation_reason": "2-3 sentences",
 "market_analysis": "3-4 sentences",
 "scorecard": {{{{"market_potential": 1, "technical_feasibility": 1, "execution_readiness": 1, "competitive_moat": 1, "timing": 1}}}},
 "strengths": ["..."],
 "weaknesses": ["..."],
 "risks": ["..."],
 "opportunities": ["..."],
 "action_plan": ["step 1", "step 2", "step 3", "step 4"]
}}}}
""",
    output_key="verdict_output",
)

# --- Full pipeline ------------------------------------------------------------
board_pipeline = SequentialAgent(
    name="BoardPipeline",
    sub_agents=[initial_assessment_panel, debate_agent, chairperson_agent],
)

# This is the entry point ADK's CLI/web tooling looks for (`adk web`, `adk run`).
root_agent = board_pipeline
