"""Seed the centralized incident manager from the analyzer CSV export.

Usage (from the repository root):

    python scripts/seed_incidents.py
    python scripts/seed_incidents.py --dry-run
    python scripts/seed_incidents.py path/to/incidents.csv

Every valid row is transformed from the analyzer schema to the manager model
(status/category maps, ``description`` -> ``title``, ``date`` -> ``created_at``)
and inserted with ``origin='customer'`` and ``branch='central'``.

Idempotency: the CSV ``ticket_id`` is kept in the internal
``incident_seed_refs`` table, so running the script twice does not duplicate
records. Invalid or unmappable rows are never inserted and are reported to the
console at the end.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Iterable

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKROOMS_ROOT = REPO_ROOT / "backrooms"
for _candidate in (REPO_ROOT, BACKROOMS_ROOT):
	if str(_candidate) not in sys.path:
		sys.path.insert(0, str(_candidate))

from dotenv import load_dotenv  # noqa: E402
from sqlalchemy.engine import Engine  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from packages.shared.incidents import (  # noqa: E402
	INVALID_LABELS,
	clean,
	load_records,
	transform_csv_record,
	validate_record,
)
from services.incidents.models import Incident, IncidentSeedRef  # noqa: E402
from services.incidents.storage import (  # noqa: E402
	create_incidents_engine,
	ensure_incidents_schema,
)

DEFAULT_CSV = REPO_ROOT / "scripts" / "CSV_analyzer" / "incidents-nexova.csv"


def _invalid_entry(record: dict, reasons: Iterable[str]) -> tuple[str, list[str]]:
	return clean(record.get("ticket_id")) or "<no ticket>", list(reasons)


def seed_incidents(
	engine: Engine | None,
	csv_path: Path = DEFAULT_CSV,
	*,
	dry_run: bool = False,
) -> dict[str, object]:
	"""Transform and insert the CSV rows; safe to run multiple times.

	With ``dry_run=True`` no database connection is used (``engine`` may be
	``None``): the CSV is still validated and transformed so operators can see
	what a real run would insert.
	"""
	records = load_records(Path(csv_path))
	inserted = 0
	skipped = 0
	invalid: list[tuple[str, list[str]]] = []

	if dry_run:
		for record in records:
			errors = validate_record(record)
			if errors:
				invalid.append(_invalid_entry(record, errors))
				continue
			try:
				transform_csv_record(record)
			except ValueError as error:
				invalid.append(_invalid_entry(record, [str(error)]))
				continue
			inserted += 1
		return {
			"total": len(records),
			"inserted": inserted,
			"skipped": skipped,
			"invalid": invalid,
		}

	if engine is None:
		raise RuntimeError("A database engine is required when dry_run is False.")

	with Session(engine) as session:
		for record in records:
			errors = validate_record(record)
			if errors:
				invalid.append(_invalid_entry(record, errors))
				continue

			ticket_id = clean(record.get("ticket_id"))
			try:
				mapped = transform_csv_record(record)
			except ValueError as error:
				invalid.append(_invalid_entry(record, [str(error)]))
				continue

			already_seeded = False
			if ticket_id:
				already_seeded = session.get(IncidentSeedRef, ticket_id) is not None
			else:
				already_seeded = (
					session.exec(
						select(Incident).where(
							Incident.title == mapped["title"],
							Incident.created_at == mapped["created_at"],
						)
					).first()
					is not None
				)
			if already_seeded:
				skipped += 1
				continue

			incident = Incident(**mapped)
			session.add(incident)
			session.flush()
			if ticket_id:
				session.add(
					IncidentSeedRef(ticket_id=ticket_id, incident_id=incident.id)
				)
			inserted += 1

		session.commit()

	return {
		"total": len(records),
		"inserted": inserted,
		"skipped": skipped,
		"invalid": invalid,
	}


def report(result: dict[str, object], *, dry_run: bool = False) -> None:
	prefix = "[dry-run] " if dry_run else ""
	print(
		f"{prefix}CSV rows: {result['total']} | inserted: {result['inserted']} "
		f"| skipped (already seeded): {result['skipped']} "
		f"| invalid: {len(result['invalid'])}"
	)
	for ticket_id, reasons in result["invalid"]:  # type: ignore[index]
		labels = ", ".join(INVALID_LABELS.get(reason, reason) for reason in reasons)
		print(f"  [discarded] {ticket_id}: {labels}")


def main(argv: list[str] | None = None) -> int:
	parser = argparse.ArgumentParser(
		description="Seed Nexova incidents from the analyzer CSV export."
	)
	parser.add_argument(
		"csv",
		nargs="?",
		default=str(DEFAULT_CSV),
		help="Path to incidents-nexova.csv (defaults to the analyzer export).",
	)
	parser.add_argument(
		"--dry-run",
		action="store_true",
		help="Validate and transform the CSV without touching the database.",
	)
	args = parser.parse_args(argv)

	load_dotenv(REPO_ROOT / ".env")

	try:
		if args.dry_run:
			engine = None
		else:
			engine = create_incidents_engine()
			ensure_incidents_schema(engine)

		result = seed_incidents(engine, Path(args.csv), dry_run=args.dry_run)
	except (OSError, ValueError, RuntimeError) as error:
		print(f"Error: {error}", file=sys.stderr)
		return 1

	report(result, dry_run=args.dry_run)
	return 0


if __name__ == "__main__":
	raise SystemExit(main())
