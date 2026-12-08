# AGENTS Operational Contract

This file defines mandatory agent behavior for this monorepo.

## 1) Required memory-bank read order at session start

Before analysis or code changes, every agent must read these files in order:
1. `memory-bank/projectbrief.md`
2. `memory-bank/techContext.md`
3. `memory-bank/progress.md`

If one of these files is missing or stale, the agent must report it before implementing changes.

## 2) Mandatory workflow before each commit

Every commit must follow these explicit ordered steps:
1. Re-read `CONTEXT.md` plus any scoped context file for the area being modified (for example `scripts/context.md` or `uis/**/context.md`).
2. Re-check impacted requirements in the relevant README or milestone checklist for that folder.
3. Run targeted validation for changed scope (lint/build/tests where available) and capture the result.
4. For every functional code change, add or update tests covering the happy case, edge case, and failure case, then run them and capture the result (see `.agents/rules/test-coverage.md`).
5. Update `memory-bank/progress.md` with what changed, what was validated, and remaining risks.
6. Confirm no protected path (section 3) was modified without explicit developer approval.
7. Only then stage and commit.

## 3) Protected paths requiring explicit developer confirmation

Agents must not modify these files/folders without explicit developer confirmation in the current session:
1. `CONTEXT.md`
2. `company-choice.md`
3. `data/raw/**`
4. `infra/**`
5. `internal/**`
6. `mcps/**`
7. Any `.env` file (`**/.env`, `**/.env.*` except `.env.example`)
8. Lockfiles and package manager metadata outside the active task scope

## 4) Scope and context discipline

1. Keep implementation and language aligned with the assigned company context (Nexova in current milestone artifacts).
2. Avoid generic wording in UI and docs when context-specific terminology is required.
3. Prefer minimal, targeted changes over broad refactors.

## 5) Required rule and skill discovery

At session start, agents must also read:
1. `.agents/rules/context-and-change-control.md`
2. `.agents/rules/test-coverage.md`
3. `.agents/skills/nexova-milestone-audit/SKILL.md`

## 6) Required UI skill discovery for `uis/**` work

Before analysis or code changes under `uis/**`, every agent must inspect the
`.agents/skills/` folder and read the `SKILL.md` of each skill relevant to the
task. Skills are mandatory guidance, not optional background reading.

Use this mapping to select them:

| Work under `uis/**` | Required/relevant skill(s) |
|---|---|
| New screens, visual direction, layout, typography, color | `frontend-design` |
| Repeated layouts, shared shells, list/detail patterns, component extraction | `reusable-ui-components` |
| Forms, interactive controls, keyboard/screen-reader behavior, WCAG checks | `accessibility` |
| React/Next.js components, pages, data fetching, bundle or rendering changes | `vercel-react-best-practices` |
| Loading speed, LCP/INP/CLS, layout shifts, performance audits | `core-web-vitals`, `performance` |
| Public pages, metadata, crawlability, indexing, SEO | `seo-audit` |
| Agent/assistant chat surfaces (status, streaming, approvals, composer) | `agent-chat-ui` |
| Milestone/folder readiness audits | `nexova-milestone-audit` |

Rules:
1. Read the selected `SKILL.md` and any references it explicitly requires
   before editing.
2. Apply the skill's acceptance criteria to the change; do not substitute a
   generic template.
3. If no skill applies, state why in the `memory-bank/progress.md` entry.
4. Record which skills were applied in the same `memory-bank/progress.md` entry.
5. Skill guidance never authorizes modifying a protected path from section 3.
