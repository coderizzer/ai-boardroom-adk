# AI Boardroom API — deployable container for Cloud Run or any container host.
# Note: this Dockerfile builds ONLY the FastAPI + ADK agent service.
# The MCP server (mcp_server/server.py) is built and deployed the same way,
# as a second, independent service — see README.md "Deployment" section.

FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY agent/ ./agent/
COPY api/ ./api/

# Cloud Run injects $PORT; default to 8000 for local docker run
ENV PORT=8000
EXPOSE 8000

# Never bake secrets into the image — GOOGLE_API_KEY etc. are injected at
# runtime via `--set-env-vars` / `--set-secrets` on Cloud Run, or via `-e` on
# docker run. See README.md.
CMD ["sh", "-c", "uvicorn api.main:app --host 0.0.0.0 --port ${PORT}"]
