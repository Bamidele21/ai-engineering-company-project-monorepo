"""Schema bootstrap and engine helpers for the incident manager."""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from .models import Incident, IncidentSeedRef

MIGRATION_PATH = (
	Path(__file__).resolve().parent / "migrations" / "001_incidents.sql"
)


def ensure_incidents_schema(engine: Engine) -> None:
	"""Create the incidents tables; safe to call on every startup."""
	if engine.dialect.name == "postgresql":
		sql = MIGRATION_PATH.read_text(encoding="utf-8")
		with engine.begin() as connection:
			connection.exec_driver_sql(sql)
		return

	Incident.__table__.create(bind=engine, checkfirst=True)
	IncidentSeedRef.__table__.create(bind=engine, checkfirst=True)


def create_incidents_engine(database_url: str | None = None) -> Engine:
	"""Build a standalone engine (used by the seed script).

	Mirrors ``Inventory-API/database.py``: ``DATABASE_URL`` is required and a
	bare ``postgresql://`` URL is pinned to psycopg2 because the project ships
	``psycopg2-binary``.
	"""
	url = database_url or os.getenv("DATABASE_URL")
	if not url:
		raise RuntimeError(
			"DATABASE_URL must be configured to seed or query incidents."
		)
	if url.startswith("postgresql://"):
		url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
	elif url.startswith("postgres://"):
		url = url.replace("postgres://", "postgresql+psycopg2://", 1)
	return create_engine(url, pool_pre_ping=True)


__all__ = [
	"MIGRATION_PATH",
	"create_incidents_engine",
	"ensure_incidents_schema",
]
