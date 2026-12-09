"""FastAPI entrypoint for the Nexova Inventory API.

Run from this folder:

    uvicorn main:app --reload

On startup the service creates the inventory schema in Supabase and wires the
``/inventory`` router. TinyDB auth is reused from the existing Supply Directory
service, so the app talks to both databases simultaneously.
"""

import logging
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

# The folder name contains a hyphen, so this module is run as a standalone app
# root: internal modules live at the top level (``database``, ``routers``) and
# ``backrooms`` is on the path so ``services.Supply_directory_API`` is importable.
BASE_DIR = Path(__file__).resolve().parent
BACKROOMS_ROOT = BASE_DIR.parent.parent
REPO_ROOT = BACKROOMS_ROOT.parent
for candidate in (BASE_DIR, BACKROOMS_ROOT, REPO_ROOT):
	if str(candidate) not in sys.path:
		sys.path.insert(0, str(candidate))

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from database import init_inventory_schema
from routers.inventory import router as inventory_router
from schemas import HealthResponse
from services.security_headers import SecurityHeadersMiddleware
from services.incidents.router import router as incidents_router
from services.knowledge.router import router as knowledge_router
from services.realtime.router import router as realtime_router
from services.reporting.router import router as reporting_router
from services.rfp.router import router as rfp_router
from services.support_agent.checkpoints import close_checkpointer
from services.support_agent.chat.hub import reset_chat_hub
from services.support_agent.chat.router import router as chat_router
from services.support_agent.chat.runner import reset_chat_runner
from services.support_agent.graph import (
	get_compiled_graph,
	reset_compiled_graph,
)
from services.support_agent.memory.store import (
	close_memory_store,
	get_memory_store,
)
from services.support_agent.router import router as agent_router
from services.telemetry.router import router as telemetry_router

logger = logging.getLogger("nexova.inventory")


@asynccontextmanager
async def lifespan(app: FastAPI):
	init_inventory_schema()
	# Compile the support-agent graph before serving so a structural error
	# fails at startup rather than on the first request.
	get_compiled_graph()
	# Open the agent's memory store once (Redis in production, in-memory fallback).
	get_memory_store()
	try:
		yield
	finally:
		reset_chat_runner()
		reset_chat_hub()
		reset_compiled_graph()
		close_checkpointer()
		close_memory_store()


app = FastAPI(title="Nexova Inventory API", lifespan=lifespan)

allowed_origins = [
	origin.strip()
	for origin in os.getenv(
		"INVENTORY_ALLOWED_ORIGINS",
		"http://localhost:3000,http://localhost:3001",
	).split(",")
	if origin.strip()
]

app.add_middleware(
	CORSMiddleware,
	allow_origins=allowed_origins,
	allow_credentials=False,
	allow_methods=["*"],
	allow_headers=["*"],
)
app.add_middleware(SecurityHeadersMiddleware)

app.include_router(inventory_router)
app.include_router(telemetry_router)
app.include_router(reporting_router)
app.include_router(knowledge_router)
app.include_router(incidents_router)
app.include_router(rfp_router)
app.include_router(realtime_router)
app.include_router(agent_router)
app.include_router(chat_router)


@app.exception_handler(Exception)
async def unhandled_exception_handler(
	request: Request, exc: Exception
) -> JSONResponse:
	"""Return a generic 500 body instead of ever leaking a stack trace."""
	logger.exception("Unhandled error on %s %s", request.method, request.url.path)
	return JSONResponse(status_code=500, content={"detail": "Internal server error"})


@app.get("/", response_model=HealthResponse)
def root() -> HealthResponse:
	return HealthResponse(status="ok", service="inventory")
