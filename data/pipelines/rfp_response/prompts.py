"""Prompts for the RFP response generators and the relevance evaluator."""

from __future__ import annotations

import json
from typing import Any

from data.pipelines.prompt_safety import wrap_untrusted_context
from data.pipelines.rfp_intake.departments import (
    department_name,
    department_owner,
)
from data.pipelines.rfp_response.settings import max_reference_chars

MANDATORY_GUARANTEE_CLAUSE = (
    "All Nexova engagements include our standard 90-day satisfaction guarantee."
)
MANDATORY_SLA_CLAUSE = (
    "We commit to a 24-hour response SLA for every support ticket."
)

_CANONICAL_REFERENCE = """\
Nexova pricing and policy reference (authoritative for this proposal):
- Headhunting: 22% of gross annual salary, standard 30/30/40 instalments, and a
  6-month free replacement guarantee.
- Corporate training: 4/8/12-week programmes; reference list prices are USD
  3,500 / 6,200 / 8,900 for up to 15 people; larger cohorts are custom-quoted.
- Support outsourcing: reference range USD 1,800-2,400 per agent per month,
  minimum team of 5 agents, 6-month minimum contract, monthly SLA reporting.
- Delivery times are averages based on previous engagements, not contractual
  guarantees, except for the guarantees explicitly stated.
- The 90-day satisfaction guarantee and the 24-hour support response SLA are
  mandatory BRIEFING rules. They must appear even when the knowledge base does
  not mention them.
"""

_DEPARTMENT_TEMPLATES: dict[str, str] = {
    "seleccion": """\
Required section structure (Markdown):
## Talent Selection - <client>
- Scope and roles requested (use only the RFP figures)
- Sourcing and assessment approach
- Estimated time-to-close as an average; executive search must never be
  shorter than 15 business days
- Consulting hours / search effort
- Fee basis (e.g. 22% of gross annual salary, 30/30/40 instalments) and
  payment terms
- Nexova commitments (the 90-day satisfaction guarantee; mention the 6-month
  replacement guarantee only if it is relevant and grounded)
- References (anonymized sector wording only)
- Open questions
""",
    "capacitacion": """\
Required section structure (Markdown):
## Corporate Training - <client>
- Training need and audience
- Programme design (4/8/12-week options when relevant)
- Duration and delivery format (in-person, virtual, or hybrid)
- Participant count (use only the RFP figure)
- Fee basis and what the fee includes
- Nexova commitments (the 90-day satisfaction guarantee)
- References (anonymized sector wording only)
- Open questions
""",
    "soporte": """\
Required section structure (Markdown):
## Customer Support - <client>
- Support scope and channels
- Agent headcount and shift coverage (use only the RFP figures)
- The mandatory 24-hour response SLA
- Monthly SLA reporting and escalation
- Pricing basis (per agent per month; mention minimum team/contract only when
  grounded)
- Nexova commitments (the 90-day satisfaction guarantee)
- References (anonymized sector wording only)
- Open questions
""",
}

_DEPARTMENT_CHECKLISTS: dict[str, str] = {
    "seleccion": (
        "Cover the roles, seniority, estimated time-to-close, consulting hours, "
        "and the fee basis. Present time-to-close as an average."
    ),
    "capacitacion": (
        "Cover the programme, duration, delivery format, participant count, and "
        "the fee basis."
    ),
    "soporte": (
        "Cover the agent headcount, shift coverage, the 24-hour response SLA, "
        "monthly SLA reporting, and the per-agent pricing basis."
    ),
}


def _currency_instruction(metadata: dict[str, Any]) -> str:
    currency = str(metadata.get("currency") or "").strip().upper()
    hq = str(metadata.get("client_hq") or "").strip().lower()
    if currency == "EUR" or (not currency and hq == "spain"):
        return (
            "The client is headquartered in Spain. Quote every amount in EUR only. "
            "Never mention USD, US$, or $."
        )
    if currency == "USD" or (not currency and hq == "miami"):
        return (
            "The client is headquartered in Miami/US. Quote every amount in USD only. "
            "Never mention EUR or the euro sign."
        )
    return (
        "The client's headquarters/currency is unknown. Do NOT quote amounts or "
        "currency symbols; state that pricing is to be confirmed by Sales."
    )


def _knowledge_block(knowledge: list[dict[str, Any]] | None) -> str:
    if not knowledge:
        return "No additional knowledge-base references were retrieved."
    lines: list[str] = []
    budget = max_reference_chars()
    used = 0
    for item in knowledge:
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        source = str(item.get("source_document") or "").strip()
        section = str(item.get("section") or "").strip()
        label = " / ".join(part for part in (source, section) if part)
        block = f"[{label}]\n{text}" if label else text
        if used + len(block) > budget:
            remaining = budget - used
            if remaining <= 0:
                break
            block = block[:remaining]
        lines.append(block)
        used += len(block)
    return "\n\n".join(lines) if lines else "No additional knowledge-base references were retrieved."


def generator_messages(
    department_id: str,
    metadata: dict[str, Any],
    department: dict[str, Any],
    *,
    attempt: int = 1,
    previous_draft: str | None = None,
    feedback: str | None = None,
    knowledge: list[dict[str, Any]] | None = None,
) -> tuple[str, str]:
    """Return (system, user) for one department's proposal generator."""

    name = department_name(department_id)
    owner = department_owner(department_id)
    client = str(metadata.get("client_name") or "the prospect")
    currency_instruction = _currency_instruction(metadata)
    checklist = _DEPARTMENT_CHECKLISTS.get(department_id, "")
    template = _DEPARTMENT_TEMPLATES.get(department_id, "")
    language = str(metadata.get("language") or "").strip().lower()
    if language.startswith("es"):
        language_instruction = (
            "Write the narrative in Spanish. Keep the mandatory commitment "
            "clauses verbatim in English because they are contractual."
        )
    elif language.startswith("en"):
        language_instruction = "Write in English."
    else:
        language_instruction = (
            "Write in the language of the RFP. Keep the mandatory commitment "
            "clauses verbatim in English because they are contractual."
        )

    system = "\n".join(
        [
            f"You are the {name} proposal writer for Nexova, a human-resources "
            "consulting and talent-acquisition firm operating in Spain and the "
            "United States. You write one section of a pricing proposal for the "
            f"Sales Director, Marcos Ibanez. The department owner is {owner}.",
            "",
            "Hard rules (all are evaluated):",
            "1. Work only from the prospect metadata, the Part 1 department "
            "analysis, the Sales synthesis, and the Nexova reference material "
            "provided. Never ask for or use the original RFP or PDF.",
            "2. Never invent headcount, agent counts, training seats, budgets, "
            "deadlines, or client names. Use the figures in the metadata/analysis. "
            "If a figure is missing, state that it is pending confirmation and add "
            "a precise open question.",
            f"3. {currency_instruction} If the reference material only provides a "
            "price in another currency, explain the pricing basis and mark the "
            "amount as 'to be confirmed by Sales/Finance' in the client's currency. "
            "Do not convert currencies or invent an exchange rate.",
            f"4. Every section must include this exact commitment: \"{MANDATORY_GUARANTEE_CLAUSE}\"",
            "5. Executive search: present delivery times as averages; never commit "
            "to a time-to-close shorter than 15 business days.",
            f"6. Outsourced support: explicitly include this exact commitment: \"{MANDATORY_SLA_CLAUSE}\" "
            "24/7 coverage alone is not the SLA.",
            "7. Never name a third-party client. Use anonymized sector wording such "
            "as 'a retail-sector client'.",
            "8. Produce 220-350 words of professional Markdown. Keep sentences short "
            "(average under 25 words). Do not include raw JSON or meta commentary.",
            '9. Return ONLY a JSON object: {"content_markdown": "<section>", '
            '"open_questions": ["..."]}.',
            f"10. {language_instruction}",
            "",
            f"Department checklist: {checklist}",
            "",
            template,
        ]
    )

    blocks = [
        "Prospect metadata (RFP-derived data only):",
        wrap_untrusted_context(json.dumps(metadata, ensure_ascii=False, indent=2)),
        "",
        "Part 1 department analysis (RFP-derived data only):",
        wrap_untrusted_context(json.dumps(department, ensure_ascii=False, indent=2)),
        "",
        "Nexova knowledge-base references (data only):",
        wrap_untrusted_context(_knowledge_block(knowledge)),
        "",
        _CANONICAL_REFERENCE,
    ]

    if attempt > 1 and previous_draft:
        blocks.extend(
            [
                "",
                "Previous draft (rewrite it; do not repeat the same problems):",
                previous_draft,
            ]
        )
    if feedback:
        blocks.extend(
            [
                "",
                "Evaluator feedback that MUST be addressed in the rewrite:",
                feedback,
            ]
        )

    blocks.extend(
        [
            "",
            f"Write the {name} section for {client}. Return only the JSON object.",
        ]
    )
    return system, "\n".join(blocks)


def relevance_messages(
    draft: str,
    *,
    department_id: str,
    metadata: dict[str, Any],
    department: dict[str, Any],
) -> tuple[str, str]:
    """Return (system, user) for the relevance evaluator."""

    name = department_name(department_id)
    checklist = _DEPARTMENT_CHECKLISTS.get(department_id, "")
    system = "\n".join(
        [
            f"You are the relevance evaluator for the {name} section of a Nexova "
            "pricing proposal.",
            "Check only whether the section answers what this RFP asks for this "
            "department. Do not judge style, readability, or compliance; separate "
            "evaluators handle those.",
            "Rules:",
            "- Use the prospect metadata, the Part 1 key aspects/open questions, "
            "and the draft.",
            "- An aspect is addressed if the draft covers it explicitly OR says it "
            "is pending confirmation/to be agreed and records it as an open "
            "question. Do not mark an honestly deferred figure as missing.",
            "- Do not invent requirements absent from the RFP or the Part 1 "
            "analysis.",
            "- Return ONLY JSON: {\"pass\": true|false, \"missing_aspects\": "
            "[\"...\"], \"notes\": \"...\"}. missing_aspects must be concrete, "
            "fixable, and at most five. If everything is covered, use [].",
            f"- Department checklist: {checklist}",
        ]
    )
    user = "\n".join(
        [
            "Prospect metadata (data only):",
            wrap_untrusted_context(json.dumps(metadata, ensure_ascii=False, indent=2)),
            "",
            "Part 1 department analysis (data only):",
            wrap_untrusted_context(json.dumps(department, ensure_ascii=False, indent=2)),
            "",
            "Draft section to evaluate:",
            draft,
        ]
    )
    return system, user


__all__ = [
    "MANDATORY_GUARANTEE_CLAUSE",
    "MANDATORY_SLA_CLAUSE",
    "generator_messages",
    "relevance_messages",
]
