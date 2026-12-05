"""Test bootstrap for the incident manager module.

Puts the repository root on ``sys.path`` (for ``packages.shared``) and provides
an isolated in-memory SQLite engine with the incidents schema created.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

INCIDENTS_ROOT = Path(__file__).resolve().parent.parent
SERVICES_ROOT = INCIDENTS_ROOT.parent
BACKROOMS_ROOT = SERVICES_ROOT.parent
REPO_ROOT = BACKROOMS_ROOT.parent
for _candidate in (REPO_ROOT, BACKROOMS_ROOT, SERVICES_ROOT):
	if str(_candidate) not in sys.path:
		sys.path.insert(0, str(_candidate))

from services.incidents.storage import ensure_incidents_schema  # noqa: E402


@pytest.fixture()
def incidents_engine():
	engine = create_engine(
		"sqlite://",
		connect_args={"check_same_thread": False},
		poolclass=StaticPool,
	)
	ensure_incidents_schema(engine)
	try:
		yield engine
	finally:
		engine.dispose()
