"""Deterministic final-document synthesis from approved section snapshots.

No LLM is involved: the final document is the approved markdown bodies in
department order plus the mandatory BRIEFING §5 terms. The module re-validates
the business rules before producing a document so a human approval cannot waive
a company constraint.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from data.pipelines.rfp_intake.departments import (
    DEPARTMENT_IDS,
    department_name,
    department_owner,
)
from data.pipelines.rfp_response.compliance import (
    RULE_SATISFACTION,
    RULE_SUPPORT_SLA,
    evaluate_compliance,
)
from data.pipelines.rfp_response.prompts import (
    MANDATORY_GUARANTEE_CLAUSE,
    MANDATORY_SLA_CLAUSE,
)
from data.pipelines.rfp_approval.arbitration import expected_currency

FINAL_DOCUMENT_SCHEMA = "rfp_final_document.v1"


class FinalDocumentError(ValueError):
    """The approved snapshots cannot produce a BRIEFING-compliant document."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ordered_departments(handoff: dict[str, Any]) -> list[str]:
    active = {
        str(entry.get("department_id") or "").strip().lower()
        for entry in handoff.get("departments") or []
        if isinstance(entry, dict)
    }
    ordered = [department_id for department_id in DEPARTMENT_IDS if department_id in active]
    ordered.extend(sorted(active - set(DEPARTMENT_IDS)))
    return ordered


def _section_compliance(
    section: dict[str, Any], metadata: dict[str, Any]
) -> dict[str, Any]:
    department_id = str(section.get("department_id") or "").strip().lower()
    text = str(section.get("draft_content") or "")
    return evaluate_compliance(
        text,
        department_id=department_id,
        metadata=metadata,
        key_aspects=dict(section.get("key_aspects") or {}),
        open_questions=list(section.get("open_questions") or []),
    )


_SLA_HOURS = re.compile(r"(\d+)\s*[-\s]?\s*(?:hours?|hrs?|h|horas?)\b", re.IGNORECASE)


def _has_conflicting_sla(text: str) -> bool:
    return any(int(match.group(1)) != 24 for match in _SLA_HOURS.finditer(text or ""))


def _ignorable_violations(
    violations: list[dict[str, Any]],
    *,
    department_id: str,
    text: str,
) -> list[dict[str, Any]]:
    """Guarantee and 24h-SLA violations are covered by the final footer.

    Everything else (wrong currency, unrealistic executive-search TTC, invented
    volumes, non-anonymized clients) must block the document. A support section
    that states a *different* response SLA is contradictory, not coverable by
    the footer, so it blocks too.
    """

    allowed_rules = {RULE_SATISFACTION}
    if (
        department_id == "soporte"
        and MANDATORY_SLA_CLAUSE not in text
        and not _has_conflicting_sla(text)
    ):
        allowed_rules.add(RULE_SUPPORT_SLA)
    return [
        violation
        for violation in violations
        if str(violation.get("rule_id") or "") not in allowed_rules
    ]


def _format_approved_at(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    return raw


def build_final_document(
    handoff: dict[str, Any],
    approved_sections: list[dict[str, Any]],
) -> dict[str, Any]:
    """Consolidate approved snapshots into the BRIEFING final document."""

    if not isinstance(handoff, dict):
        raise FinalDocumentError("The response handoff is not an object")
    metadata = dict(handoff.get("metadata") or {})
    client = dict(handoff.get("client") or {})
    active = _ordered_departments(handoff)
    if not active:
        raise FinalDocumentError("The RFP has no active departments")
    if not approved_sections:
        raise FinalDocumentError("No approved sections were supplied")

    by_department: dict[str, dict[str, Any]] = {}
    for section in approved_sections:
        if not isinstance(section, dict):
            raise FinalDocumentError("An approved section is not an object")
        department_id = str(section.get("department_id") or "").strip().lower()
        if department_id not in active:
            raise FinalDocumentError(
                f"Approved section {department_id!r} is not an active department"
            )
        if department_id in by_department:
            raise FinalDocumentError(f"Duplicate approved section: {department_id}")
        status = str(
            section.get("approval_status")
            or section.get("outcome")
            or section.get("review_status")
            or ""
        ).strip().lower()
        if status and status not in {"approved", "passed"}:
            raise FinalDocumentError(
                f"Section {department_id} is not approved (status={status!r})"
            )
        by_department[department_id] = section

    missing = [department_id for department_id in active if department_id not in by_department]
    if missing:
        raise FinalDocumentError(
            "The final document requires every active department to be approved; "
            f"missing: {', '.join(missing)}"
        )

    expected = expected_currency(metadata) or str(client.get("currency") or "") or None
    if expected and expected not in {"EUR", "USD"}:
        expected = None

    sections: list[dict[str, Any]] = []
    bodies: list[str] = []
    for department_id in active:
        section = by_department[department_id]
        text = str(section.get("draft_content") or "").strip()
        if not text:
            raise FinalDocumentError(
                f"The approved {department_id} section has no content"
            )
        compliance = _section_compliance(section, metadata)
        violations = _ignorable_violations(
            list(compliance.get("violations") or []),
            department_id=department_id,
            text=text,
        )
        if violations:
            rules = ", ".join(
                sorted({str(item.get("rule_id") or "?") for item in violations})
            )
            raise FinalDocumentError(
                f"The approved {department_id} section still violates BRIEFING "
                f"rules: {rules}"
            )
        name = str(
            section.get("department_name")
            or department_name(department_id)
            or department_id
        )
        owner = str(
            section.get("owner") or department_owner(department_id) or ""
        )
        approver = str(section.get("approver") or "").strip()
        approved_at = _format_approved_at(section.get("approved_at"))
        sections.append(
            {
                "department_id": department_id,
                "department_name": name,
                "owner": owner,
                "approver": approver,
                "approved_at": approved_at,
                "content_markdown": text,
                "evaluation_summary": {
                    "overall_pass": bool(
                        (section.get("evaluation_result") or {}).get("overall_pass")
                    ),
                    "review_status": str(
                        section.get("review_status")
                        or (section.get("evaluation_result") or {}).get("review_status")
                        or ""
                    ),
                },
            }
        )
        heading = f"## {name}"
        if approver:
            heading += f" — approved by {approver}"
            if approved_at:
                heading += f" on {approved_at}"
        bodies.append(f"{heading}\n\n{text}")

    currency_line = expected or "To be confirmed with Sales"
    title_client = str(client.get("client_name") or metadata.get("client_name") or "").strip()
    title = "Pricing proposal"
    if title_client:
        title += f" — {title_client}"
    header_lines = [
        f"# {title}",
        "",
        f"**RFP:** {handoff.get('rfp_id') or ''}".rstrip(),
        f"**Client headquarters:** {client.get('client_hq') or metadata.get('client_hq') or 'unknown'}",
        f"**Currency:** {currency_line}",
        f"**Generated:** {_utcnow().isoformat()}",
        "",
        "---",
        "",
    ]

    footer_lines = ["", "---", "", "## Standard terms", "", MANDATORY_GUARANTEE_CLAUSE]
    if "soporte" in active:
        text_all = "\n".join(sections_map["content_markdown"] for sections_map in sections)
        if MANDATORY_SLA_CLAUSE not in text_all:
            footer_lines.extend(["", MANDATORY_SLA_CLAUSE])

    content = "\n".join(header_lines) + "\n\n".join(bodies) + "\n".join(footer_lines) + "\n"
    return {
        "schema": FINAL_DOCUMENT_SCHEMA,
        "ticket_id": str(handoff.get("ticket_id") or ""),
        "rfp_id": str(handoff.get("rfp_id") or ""),
        "client_name": title_client,
        "client_hq": str(client.get("client_hq") or metadata.get("client_hq") or ""),
        "currency": expected,
        "sections": sections,
        "content_markdown": content,
        "generated_at": _utcnow().isoformat(),
    }


__all__ = [
    "FINAL_DOCUMENT_SCHEMA",
    "FinalDocumentError",
    "build_final_document",
]
