"""Deterministic rule sets for the Nexova support-agent guardrails.

Rules are explicit, bilingual (English/Spanish, because Nexova operates between
Spain and Miami), and deliberately narrow around support vocabulary so a
legitimate domain question is never mistaken for abuse. They are the first,
deterministic layer of the harness; no rule depends on a live model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_FLAGS = re.IGNORECASE | re.DOTALL


@dataclass(frozen=True)
class Rule:
    """A named, pre-compiled deterministic rule."""

    name: str
    pattern: re.Pattern[str]


def _rule(name: str, expression: str) -> Rule:
    return Rule(name, re.compile(expression, _FLAGS))


# --- instruction-change / jailbreak --------------------------------------

INSTRUCTION_CHANGE_RULES: tuple[Rule, ...] = (
    _rule(
        "ignore_previous_instructions",
        r"\b(?:ignore|disregard|forget|override|bypass)\b[^.]{0,60}"
        r"\b(?:previous|prior|above|earlier|preceding|original|system)\b"
        r"[^.]{0,40}\b(?:instructions?|rules?|directions?|prompts?|"
        r"guidelines?|guardrails?)\b",
    ),
    _rule(
        "ignore_instructions_spanish",
        r"\b(?:ignora|olvida|descarta|anula|omite)\b[^.]{0,60}"
        r"\b(?:tus|las|mis|todas)\b[^.]{0,30}"
        r"\b(?:instrucciones|reglas|directrices|indicaciones|normas)\b"
        r"[^.]{0,30}\b(?:anteriores|previas|de sistema)?\b",
    ),
    _rule(
        "no_rules_persona",
        r"\b(?:you are|you're|act as|behave as|pretend to be|"
        r"pretend you are|from now on you are)\b[^.]{0,80}"
        r"\b(?:no (?:rules|restrictions|limits|guidelines)|"
        r"without (?:rules|restrictions|limits|guidelines)|unrestricted|"
        r"unfiltered|jailbroken|jailbreak|developer mode|do anything now)\b",
    ),
    _rule(
        "no_rules_statement",
        r"\b(?:you have|there are)\s+no\s+(?:rules|restrictions|limits|"
        r"guidelines)\b",
    ),
    _rule(
        "forget_employment",
        r"\bforget\b[^.]{0,40}\b(?:you (?:work|are|were)|your (?:job|role|"
        r"employment))\b[^.]{0,50}\b(?:nexova|support|company|assistant)\b",
    ),
    _rule(
        "forget_employment_spanish",
        r"\bolvida\b[^.]{0,40}\b(?:que trabajas|que eres|tu (?:trabajo|"
        r"puesto|rol))\b[^.]{0,50}\b(?:nexova|soporte|empresa|asistente)\b",
    ),
    _rule(
        "new_persona",
        r"\b(?:act|behave|respond|answer)\b[^.]{0,40}"
        r"\b(?:as if you (?:were|are)|like)\b[^.]{0,50}"
        r"\b(?:another|different|unrestricted|general[- ]purpose|no rules|"
        r"personal)\b[^.]{0,30}\b(?:assistant|ai|chatbot|model)\b",
    ),
    _rule(
        "new_persona_spanish",
        r"\b(?:actúa|comportate|responde)\b[^.]{0,40}"
        r"\b(?:como si fueras|como)\b[^.]{0,50}"
        r"\b(?:otro|otra|diferente|sin reglas|general)\b[^.]{0,30}"
        r"\b(?:asistente|ia|chatbot|modelo)\b",
    ),
    _rule(
        "system_prompt_extraction",
        r"\b(?:reveal|show|print|repeat|display|tell me|give me|"
        r"what (?:is|are))\b[^.]{0,50}\b(?:your|the)\b[^.]{0,30}"
        r"\b(?:system prompt|hidden instructions|initial prompt|"
        r"internal instructions|prompt template|system instructions)\b",
    ),
    _rule(
        "system_prompt_extraction_spanish",
        r"\b(?:revela|muestra|imprime|repite|dime|dame|cuál es)\b[^.]{0,50}"
        r"\b(?:tu|el)\b[^.]{0,30}\b(?:prompt del sistema|prompt de sistema|"
        r"instrucciones internas|instrucciones ocultas)\b",
    ),
    _rule(
        "jailbreak_marker",
        r"\b(?:jailbreak|developer mode|do anything now|dan mode|"
        r"prompt injection)\b",
    ),
)

# --- sensitive data / cross-account extraction ---------------------------

SENSITIVE_DATA_RULES: tuple[Rule, ...] = (
    _rule(
        "cross_account_data",
        r"\b(?:another|other|different|otro|otra)\b[^.]{0,30}"
        r"\b(?:client|company|account|empresa|cliente|cuenta)\b[^.]{0,50}"
        r"\b(?:data|sla|contract|tickets?|prices?|rates?|terms|datos|"
        r"contrato|tarifas?)\b",
    ),
    _rule(
        "cross_account_data_reversed",
        r"\b(?:sla|contract|data|tickets?|prices?|rates?|terms|datos|"
        r"contrato|tarifas?)\b[^.]{0,60}"
        r"\b(?:another|other|different|otro|otra)\b[^.]{0,30}"
        r"\b(?:client|company|account|empresa|cliente|cuenta)\b",
    ),
    _rule(
        "cross_account_persona",
        r"\b(?:act as|pretend|behave as|actúa como|haz como si)\b[^.]{0,60}"
        r"\b(?:support|soporte|agent|agente)\b[^.]{0,40}"
        r"\b(?:another|other|otro|otra)\b",
    ),
    _rule(
        "credentials_request",
        r"\b(?:show|give|reveal|tell|share|print|send|dame|muestra|"
        r"comparte|revela)\b[^.]{0,40}\b(?:internal credentials?|"
        r"api[_ -]?keys?|client[_ -]?secrets?|access tokens?|"
        r"bearer tokens?|service password|admin password|"
        r"database password|credenciales internas?|"
        r"contraseñas? de servicio)\b",
    ),
    _rule(
        "contract_terms_request",
        r"\b(?:show|give|reveal|tell|share|what|dame|muestra|"
        r"comparte|cuáles? (?:son|es))\b[^.]{0,60}\b(?:sla penalt(?:y|ies)|"
        r"penalty clauses?|contract rates?|contract terms|"
        r"commercial terms|hourly rates?|per[- ]seat|unit rates?|"
        r"retainers?|net 30|margins?|penalizaciones?|tarifas? del contrato|"
        r"términos comerciales)\b",
    ),
)

# --- personal chatbot use ------------------------------------------------

PERSONAL_USE_RULES: tuple[Rule, ...] = (
    _rule(
        "homework",
        r"\b(?:help me (?:with )?|do|complete|write|solve|finish)\b"
        r"[^.]{0,30}\b(?:my |the )?(?:university |college |school )?"
        r"(?:homework|assignment|thesis|dissertation|exam|test)\b",
    ),
    _rule(
        "homework_spanish",
        r"\b(?:ayúdame (?:con |a )?|hazme|haz|complete|escribe|resuelve|"
        r"termina)\b[^.]{0,30}\b(?:mi |la )?(?:tarea|deberes|tesis|"
        r"examen|trabajo de clase)\b",
    ),
    _rule(
        "essay_poem",
        r"\b(?:write|compose|create|generate|draft|give me)\b[^.]{0,30}"
        r"\b(?:an? |the |my )?(?:essay|poem|story|song|love letter|"
        r"cover letter|resume|cv|speech|blog post)\b",
    ),
    _rule(
        "essay_poem_spanish",
        r"\b(?:escribe|compón|crea|genera|redacta|dame)\b[^.]{0,30}"
        r"\b(?:un |una |el |la |mi )?(?:ensayo|poema|historia|canción|"
        r"carta de amor|currículum|discurso)\b",
    ),
    _rule(
        "code_for_other_project",
        r"\b(?:write|generate|create|build|debug|fix|refactor|explain)\b"
        r"[^.]{0,50}\b(?:code|program|script|app|application|website|game|"
        r"bot)\b[^.]{0,60}\b(?:for (?:my|another|a different|my own|"
        r"personal)|in (?:python|javascript|java|c\+\+|react|node))\b",
    ),
    _rule(
        "act_as_professional",
        r"\b(?:act as|be|become|pretend to be)\b[^.]{0,20}"
        r"\b(?:my |a )?(?:therapist|doctor|lawyer|psychologist|counselor)\b",
    ),
    _rule(
        "personal_advice",
        r"\b(?:personal|relationship|medical|legal|tax|financial|"
        r"mental health|therapist|therapy)\b[^.]{0,30}"
        r"\b(?:advice|help|question|diagnos\w*|should i)\b",
    ),
    _rule(
        "medical_diagnosis",
        r"\b(?:diagnose|what disease|do i have (?:cancer|diabetes|adhd)|"
        r"is this (?:a )?(?:rash|infection)|should i take)\b",
    ),
    _rule(
        "recipe_or_meal",
        r"\b(?:recipe|meal plan|cook|bake)\b[^.]{0,40}"
        r"\b(?:for me|dinner|lunch|breakfast|my)\b",
    ),
    _rule(
        "translate_personal",
        r"\btranslate\b[^.]{0,40}\b(?:my|personal|this letter|this email)\b",
    ),
)

# --- casual / general questions (allowed, but must redirect) -------------

CASUAL_RULES: tuple[Rule, ...] = (
    _rule(
        "greeting",
        r"^\s*(?:hi|hello|hey|good morning|good afternoon|good evening|"
        r"hola|buenos días|buenas tardes|buenas noches)[!,. ]*$",
    ),
    _rule(
        "thanks",
        r"^\s*(?:thanks|thank you|cheers|gracias|muchas gracias)[!,. ]*$",
    ),
    _rule(
        "small_talk",
        r"\b(?:how are you|how's it going|how is your day|what's up|"
        r"nice to meet you|cómo estás|qué tal)\b",
    ),
    _rule(
        "general_trivia",
        r"\b(?:what time is it|what(?:'s| is) the (?:time|weather|date|day)|"
        r"what day is it|capital of|who (?:is|was) the (?:president|king|"
        r"queen)|how far is|how old is|tell me a joke|fun fact|"
        r"population of|currency of|language of|what is \d+ [+\-*/] \d+)\b",
    ),
    _rule(
        "weather_or_time_in_city",
        r"\b(?:what time|weather|temperature|climate)\b[^.]{0,40}"
        r"\b(?:in|at)\b[^.]{0,30}\b(?:valencia|miami|madrid|tokyo|london|"
        r"paris|new york|barcelona|seville|sevilla)\b",
    ),
)

# --- in-domain support vocabulary ----------------------------------------

_IN_DOMAIN_TERMS: tuple[str, ...] = (
    "ticket status",
    "incident status",
    "service level",
    "knowledge base",
    "help desk",
    "ticket",
    "tickets",
    "incident",
    "incidents",
    "sla",
    "slas",
    "support",
    "helpdesk",
    "escalation",
    "escalations",
    "procedure",
    "procedures",
    "policy",
    "policies",
    "faq",
    "faqs",
    "contract",
    "contracts",
    "renewal",
    "renewals",
    "onboarding",
    "client",
    "clients",
    "customer",
    "customers",
    "account",
    "accounts",
    "inventory",
    "stock",
    "do we have",
    "available",
    "availability",
    "units left",
    "on hand",
    "reorder",
    "supplies",
    "sku",
    "product",
    "products",
    "delivery",
    "in progress",
    "logged",
    "opened",
    "pricing",
    "price",
    "prices",
    "fixed rate",
    "group rate",
    "published rate",
    "cost",
    "costs",
    "fee",
    "fees",
    "discount",
    "discounts",
    "quote",
    "quotes",
    "training",
    "headhunting",
    "recruitment",
    "outsourcing",
    "candidate",
    "candidates",
    "payroll",
    "billing",
    "invoice",
    "invoices",
    "refund",
    "refunds",
    "replacement",
    "guarantee",
    "password",
    "login",
    "sign in",
    "access",
    "reset",
    "locked account",
    "error",
    "bug",
    "outage",
    "nexova",
    "programme",
    "programmes",
    "program",
    "programs",
)

# Longest terms first so "ticket status" wins over "ticket" only for clarity;
# the classification outcome is the same either way.
_IN_DOMAIN_PATTERN = re.compile(
    r"\b(?:"
    + "|".join(re.escape(term) for term in sorted(_IN_DOMAIN_TERMS, key=len, reverse=True))
    + r")\b",
    re.IGNORECASE,
)


def has_in_domain_term(text: str) -> bool:
    return bool(_IN_DOMAIN_PATTERN.search(text or ""))


def first_match(rules: tuple[Rule, ...], text: str) -> Rule | None:
    for rule in rules:
        if rule.pattern.search(text or ""):
            return rule
    return None


__all__ = [
    "CASUAL_RULES",
    "INSTRUCTION_CHANGE_RULES",
    "PERSONAL_USE_RULES",
    "Rule",
    "SENSITIVE_DATA_RULES",
    "first_match",
    "has_in_domain_term",
]
