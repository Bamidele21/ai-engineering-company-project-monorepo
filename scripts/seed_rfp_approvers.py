"""Seed the four BRIEFING Part 3 approval identities in the local TinyDB.

Run from the backend environment:

    cd backrooms/services
    uv run python ../../scripts/seed_rfp_approvers.py

The script is idempotent: existing users are updated in place (profile name,
department assignment, arbiter flag) and their password is only changed when
``--reset-password`` is passed. Passwords come from ``--password`` or
``RFP_APPROVER_SEED_PASSWORD``; when neither is set, a dev password is generated
and printed once. Never commit the generated credentials or the modified
``suppliers_db.json``.
"""

from __future__ import annotations

import argparse
import os
import secrets
import sys
from pathlib import Path

BACKROOMS = Path(__file__).resolve().parents[1] / "backrooms"
if str(BACKROOMS) not in sys.path:
    sys.path.insert(0, str(BACKROOMS))

from services.Supply_directory_API.auth.services import (  # noqa: E402
    create_user,
    get_user_entry_by_email,
    update_profile,
)
from services.Supply_directory_API.database import (  # noqa: E402
    get_db,
    get_users_table,
)
from services.Supply_directory_API.models import (  # noqa: E402
    ProfileUpdate,
    UserCreate,
)

APPROVERS = (
    {
        "email": "javier.almeida@nexova.test",
        "name": "Javier Almeida",
        "department_ids": ["seleccion"],
        "is_arbiter": False,
    },
    {
        "email": "elena.vargas@nexova.test",
        "name": "Elena Vargas",
        "department_ids": ["capacitacion"],
        "is_arbiter": False,
    },
    {
        "email": "roberto.diaz@nexova.test",
        "name": "Roberto Díaz",
        "department_ids": ["soporte"],
        "is_arbiter": False,
    },
    {
        "email": "marcos.ibanez@nexova.test",
        "name": "Marcos Ibáñez",
        "department_ids": [],
        "is_arbiter": True,
    },
)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--password",
        default=os.getenv("RFP_APPROVER_SEED_PASSWORD", ""),
        help="Password for newly created users (or RFP_APPROVER_SEED_PASSWORD).",
    )
    parser.add_argument(
        "--reset-password",
        action="store_true",
        help="Also reset the password of existing seeded users.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the planned assignments without writing TinyDB.",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    generated = False
    password = args.password.strip()
    if not password:
        password = secrets.token_urlsafe(12)
        generated = True

    with get_db() as db:
        users = get_users_table(db)
        for approver in APPROVERS:
            email = str(approver["email"]).lower()
            existing = get_user_entry_by_email(db, email)
            if existing is None:
                if args.dry_run:
                    print(f"create {email} -> {approver['department_ids']} arbiter={approver['is_arbiter']}")
                    continue
                user_id = create_user(
                    db,
                    UserCreate(
                        email=email,
                        password=password,
                        name=str(approver["name"]),
                    ),
                )
            else:
                user_id, _user = existing
                if args.reset_password and not args.dry_run:
                    # ``update_user`` accepts a password and hashes it.
                    from services.Supply_directory_API.auth.services import update_user
                    from services.Supply_directory_API.models import UserUpdate

                    update_user(db, user_id, UserUpdate(password=password))
                if args.dry_run:
                    print(f"update {email} (id={user_id})")
                    continue
                update_profile(
                    db,
                    user_id,
                    ProfileUpdate(name=str(approver["name"])),
                )
            users.update(
                {
                    "department_ids": list(approver["department_ids"]),
                    "is_arbiter": bool(approver["is_arbiter"]),
                },
                doc_ids=[user_id],
            )
            print(
                f"{'planned' if args.dry_run else 'seeded'} {email} "
                f"departments={approver['department_ids']} "
                f"arbiter={approver['is_arbiter']}"
            )

    if generated and not args.dry_run:
        print(
            "\nGenerated dev password (store it securely, do not commit): "
            f"{password}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
