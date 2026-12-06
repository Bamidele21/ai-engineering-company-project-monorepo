# Nexova company-tools MCP server image.
# Build context: the repository root (Compose uses `context: .`).
FROM python:3.13-slim

# Install uv (used to install the locked dependency set).
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app/mcps/nexova-tools-mcp

# Project + lock first, then source. `packages/` is copied so later-stage tools
# can reuse ``packages.shared.incidents`` domain rules without duplication.
COPY mcps/nexova-tools-mcp ./
COPY packages /app/packages

RUN uv sync --frozen --no-dev

ENV PATH="/app/mcps/nexova-tools-mcp/.venv/bin:$PATH" \
    PYTHONPATH="/app/mcps/nexova-tools-mcp/src:/app" \
    MCP_HOST="0.0.0.0" \
    MCP_PORT="8100"

EXPOSE 8100

CMD ["python", "-m", "nexova_mcp"]
