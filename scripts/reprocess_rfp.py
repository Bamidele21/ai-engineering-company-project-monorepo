"""Requeue (or inline-run) RFP intake tickets.

Examples (from the repository root, using the backend environment):

    uv run --project backrooms/services python scripts/reprocess_rfp.py \
        --ticket-id 4f1c2e7a-...

    uv run --project backrooms/services python scripts/reprocess_rfp.py \
        --status failed --older-than 30 --dry-run

    uv run --project backrooms/services python scripts/reprocess_rfp.py \
        --status discarded --ticket-id ... --inline

``--inline`` runs the pipeline synchronously for debugging; the default path
resets the ticket and enqueues the Celery task again.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKROOMS_ROOT = REPO_ROOT / "backrooms"
for candidate in (REPO_ROOT, BACKROOMS_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

try:
    from dotenv import load_dotenv

    load_dotenv(REPO_ROOT / ".env")
except Exception:  # pragma: no cover - dotenv is an installed dependency
    pass

from sqlmodel import Session  # noqa: E402

from services.rfp import service, storage  # noqa: E402
from services.rfp.db import get_engine  # noqa: E402
from services.rfp.status import (  # noqa: E402
    ANALYZING,
    DISCARDED,
    FAILED,
    INTAKE_COMPLETE,
    InvalidStatusTransition,
)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Requeue RFP intake tickets that failed, were discarded, or are stale."
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--ticket-id", help="Reprocess one ticket id.")
    group.add_argument(
        "--status",
        choices=(FAILED, DISCARDED, ANALYZING),
        help="Reprocess every ticket in this status (combine with --older-than).",
    )
    parser.add_argument(
        "--older-than",
        type=int,
        default=None,
        help="Only select tickets whose updated_at is older than this many minutes.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="List the tickets that would be reprocessed without changing anything.",
    )
    parser.add_argument(
        "--inline",
        action="store_true",
        help="Run the pipeline synchronously instead of enqueueing a Celery task.",
    )
    return parser.parse_args(argv)


def _is_older_than(ticket, minutes: int) -> bool:
    updated = ticket.updated_at
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - updated > timedelta(minutes=minutes)


def _select_tickets(session, args: argparse.Namespace):
    if args.ticket_id:
        ticket = storage.get_ticket(session, args.ticket_id)
        return [ticket] if ticket is not None else []
    tickets = storage.list_tickets(session, status=args.status, limit=200)
    if args.older_than is not None:
        tickets = [
            ticket for ticket in tickets if _is_older_than(ticket, args.older_than)
        ]
    return tickets


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    storage.ensure_rfp_schema()

    results: list[dict] = []
    with Session(get_engine()) as session:
        tickets = _select_tickets(session, args)
        if not tickets:
            results.append({"action": "none", "reason": "no matching tickets"})
        for ticket in tickets:
            item = {
                "ticket_id": str(ticket.id),
                "rfp_id": ticket.rfp_id,
                "previous_status": ticket.status,
            }
            if ticket.status == INTAKE_COMPLETE:
                item.update(
                    action="skipped",
                    reason="intake_complete tickets are not reprocessed",
                )
                results.append(item)
                continue
            if args.dry_run:
                item.update(action="would_reprocess")
                results.append(item)
                continue
            try:
                service.prepare_reprocess(session, ticket)
            except InvalidStatusTransition as error:
                item.update(action="skipped", reason=str(error))
                results.append(item)
                continue

            if args.inline:
                from services.rfp.runner import run_intake

                outcome = run_intake(str(ticket.id))
                item.update(action="ran_inline", result=outcome)
            else:
                from services.rfp.dispatch import enqueue_intake

                enqueue_intake(str(ticket.id))
                item.update(action="queued")
            results.append(item)

    print(json.dumps(results, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
