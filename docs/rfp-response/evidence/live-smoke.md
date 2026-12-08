# Live smoke evidence — Part 2 (2026-12-08)

Stack: local Docker Compose (`inventory-api`, `celery-worker`, Redis, Qdrant,
Supabase/PostgreSQL). Three BRIEFING PDFs were uploaded through the authenticated
`POST /rfp/tickets` flow; Part 1 auto-started Part 2 after `intake_complete`.

## Run summary

| PDF | Ticket | Client / HQ | Departments | Final status | Response state |
|---|---|---|---|---|---|
| `nexova-request-1.pdf` | `1cfe243c-ce4f-48bb-86d1-874d199dd013` | Vantex Retail Group / Spain (EUR) | `seleccion`, `capacitacion` | `under_evaluation` | `complete` |
| `nexova-request-2.pdf` | `06369aa3-fff4-432a-a829-b96e6c2da65b` | NubeSoft / Miami (USD) | `soporte` | `under_evaluation` | `complete` |
| `nexova-request-3.pdf` | `f984e857-afa6-4085-b992-80c2e10a8e92` | HireStream ATS vendor pitch | none | `discarded` | `discarded` |

Vantex iterations: `seleccion` 1, `capacitacion` 3 (two feedback retries).
NubeSoft iterations: `soporte` 2.
Vantex and NubeSoft handoffs report `all_sections_passed: true`; the invalid PDF
created no response run.

## Passing section — Vantex `seleccion` (iteration 1, all checks pass)

```text
## Talent Selection - Vantex Retail Group, S.A.

- **Alcance y puestos:** búsqueda ejecutiva para 5 posiciones de mandos medios.
  Retail Operations Manager y Regional Sales Manager figuran como ejemplos, no
  como una lista completa confirmada. El programa trimestral de liderazgo para
  40 participantes corresponde a otra línea de servicio; su precio requiere
  cotización personalizada en EUR, pendiente de confirmación por Sales/Finance.
- **Búsqueda y evaluación:** antes de iniciar, Nexova alineará con Javier Almeida
  los criterios de selección, el calendario y la metodología de búsqueda y
  evaluación. El primer informe de shortlist se espera dentro de las 3 semanas
  posteriores a la firma del contrato.
...
- **Compromisos Nexova:** All Nexova engagements include our standard 90-day
  satisfaction guarantee. ...
```

Evaluation: readability `pass`, relevance `pass` (no missing aspects),
compliance `pass` (no violations), currency EUR, no USD amounts, 90-day
guarantee present, executive-search delivery >= 15 business days.

## Passing section — NubeSoft `soporte` (iteration 2, all checks pass)

```text
## Customer Support - NubeSoft

### Support scope and channels
Nexova proposes outsourced customer support with 24/7 coverage. ...

### Agent headcount and shift coverage
NubeSoft requested about 12 support agents. ...

### The mandatory 24-hour response SLA
We commit to a 24-hour response SLA for every support ticket. ...
```

Evaluation: readability `pass` (English metrics applied), relevance `pass`,
compliance `pass`; commitments report `currency=USD`,
`response_sla_hours=24`, exactly 12 agents, no EUR pricing.

## Failing section — deterministic BRIEFING-anchored fixture

Draft intentionally violating `RPF-BRIEFING.md` §5:

```text
## Talent Selection - Vantex Retail Group
We will fill 5 roles and commit to a 10 business days time-to-close. Our fee is
4,500 USD.
```

`EvaluationResult` (trimmed):

```json
{
  "overall_pass": false,
  "readability": {"pass": false, "score": null, "details": {"message": "Section is 25 words (minimum 80)."}},
  "relevance": {"pass": false, "missing_aspects": ["the consulting hours or search effort"]},
  "compliance": {
    "pass": false,
    "rule_ids": ["satisfaction-guarantee-90d", "currency-by-hq", "exec-search-min-15-business-days", "anonymized-client-references", "volumes-traceable-to-rfp"],
    "violations": [
      {"rule_id": "satisfaction-guarantee-90d", "message": "Add Nexova's standard 90-day satisfaction guarantee explicitly."},
      {"rule_id": "currency-by-hq", "message": "The client's currency is EUR, but the draft mentions USD. Quote only in EUR."},
      {"rule_id": "exec-search-min-15-business-days", "message": "The draft commits to a time-to-close of 10 business days, below the 15-business-day minimum for executive search."}
    ]
  },
  "review_status": "needs_human_review"
}
```

This is covered by
`tests/pipelines/test_rfp_response_compliance.py::test_briefing_anchored_failure_spain_usd_and_ten_business_days`.

## Historical failing run

An earlier Vantex run (`run_id 2a765b60-b03c-44b9-af16-312f858ddfe8`) exercised
the `needs_human_review` handoff with both drafts retained. It exposed two
calibration bugs that were fixed before the final run:

1. English Flesch scores were applied to Spanish sections → readability now uses
   word/sentence proxies for non-English languages.
2. "up to 15 people" (a KB pricing tier) and a price-basis sentence containing
   only a participant count were flagged as volume/currency violations → the
   compliance rules now ignore pricing-tier and volume-only wording.

The final Vantex run above re-ran from `needs_human_review` and completed with
both sections passing.

## Commands used

```bash
# Suites
uv run pytest -q                                              # root: 139 passed
cd backrooms/services && pytest -q                            # backend: 688 passed
npx jest --runInBand                                          # frontend: 176 passed
npx tsc --noEmit -p uis/backoffice/tsconfig.json
cd uis/backoffice && npm run lint && npm run build
docker compose config -q

# Live
curl -X POST http://localhost:8001/rfp/tickets -H "Authorization: Bearer <token>" \
  -F "file=@nexova-request-1.pdf;type=application/pdf"
curl -X POST http://localhost:8001/rfp/tickets/<ticket_id>/response \
  -H "Authorization: Bearer <token>"
```
