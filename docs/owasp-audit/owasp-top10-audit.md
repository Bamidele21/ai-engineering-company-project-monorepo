# OWASP Top 10:2025 Web Vulnerability Audit — Nexova Monorepo

**Audit date:** 2026-12-09
**Branch:** `owasp-audit`
**Method:** OWASP Top 10:2025, OWASP ASVS 5.0, OWASP Top 10 for LLM Applications 2026, OWASP Top 10 for Agentic Applications 2026
**Scope owner:** Sergio Molina (CTO) / AI Engineering
**Status:** Critical findings remediated; production sign-off is conditional on the residual actions in §11.

---

## 1. Executive summary

The audit covered the served backend APIs, both Next.js frontends, the support agent, the RAG endpoint, the RFP pipeline, and the MCP/Keycloak tool boundary. Three **Critical** issues were found and fixed with reproducible before/after evidence:

| ID | Critical finding | Status | Evidence |
|---|---|---|---|
| C-01 | Public self-registration created a working `role=user` account that could read inventory, incidents, RFP tickets, telemetry, and query the internal RAG | **Fixed** — invite-only registration; endpoint returns 403 without the configured code | `evidence/01-before-remediation.txt`, `evidence/02-after-remediation.txt` |
| C-02 | Next.js 16.3.0 contained published unauthenticated RCE advisories (Image Optimization, `next/og`, `use cache`) | **Fixed** — upgraded to 16.5.1; `npm audit --omit=dev` reports 0 vulnerabilities in both apps | `evidence/06-dependency-audit.txt` |
| C-03 | Redis, Qdrant, Prefect, Flower, and Keycloak were published on `0.0.0.0`; Redis/Qdrant/Prefect had no auth, Flower's API was unauthenticated, and Keycloak defaulted to `admin/admin` | **Fixed** — infrastructure ports bound to `127.0.0.1`, Flower API auth re-enabled, Keycloak requires a strong bootstrap password (fail-closed) | `evidence/03-server-hardening.txt` |

Eight **High** issues were confirmed; H-01 to H-04 are fixed (the unauthenticated-service variants plus the MCP agent identity), while H-05 to H-08 remain design/product/repository-hygiene gaps that need owner decisions (§11). H-08 is a PII-in-version-control issue in the development user store.

**Verdict:** the application is materially safer than the baseline and the critical set is closed. It is **not ready for public production** until TLS/reverse-proxy termination, host SSH/firewall hardening, LLM rate budgets, MCP credential rotation, and security-event logging are in place.

---

## 2. Scope and inventory

### 2.1 Briefing §3 inventory mapped to what was actually built

The briefing says to audit the inventory it lists and not components that were never built. The repository's served stack maps as follows:

| Briefing component | Implementation in this monorepo | Audited? | Business owner | Technical owner |
|---|---|---|---|---|
| Assisted selection pipeline (CV scoring) | Only the TypeScript scoring/ranking/filtering library in `scripts/src` and the sample-data overview in `uis/backoffice/app/page.tsx`. **No CV upload, extraction, scoring API, or candidate database is served.** | Library/frontend path only; no live CV pipeline to test | Javier Almeida | AI Engineering |
| RAG over candidate database | `data/process/rag.py`, `data/pipelines/rag.py`, `POST /knowledge/query`. The indexed corpus is the **company knowledge base** in `docs/company-knowledge-base/` (sales/support policy, pricing, objection handling), **not candidate CVs**. | Yes | Roberto Díaz (support) / Megan Clarke (sales) | AI Engineering |
| First-line support agent (outsourcing) | `backrooms/services/support_agent/`, `POST /agent/query`, `POST /chat/sessions`, `GET /chat/ws`, MCP tools | Yes | Roberto Díaz | AI Engineering |
| Commercial prospecting agent | **Not implemented.** No prospecting, email-drafting, or follow-up agent exists in the repository. | No — component not built | Megan Clarke | AI Engineering |
| Frontend dashboards | `uis/backoffice` (operations), `uis/website` (public site + application form) | Yes | Carmen Ruiz / Operations | AI Engineering |
| MCP / model-proxy endpoints | `mcps/nexova-tools-mcp` (`/mcp`, `/health`), Keycloak realm, agent ↔ MCP client | Yes | Sergio Molina | AI Engineering |
| Additional served components | Supply Directory API (`/auth`, `/users`, `/suppliers`), Inventory API, Incident Manager, telemetry, RFP intake/response/approval, realtime SSE | Yes, where they touch the scope above | Department owners | AI Engineering |

### 2.2 Explicitly out of scope

- `uis/landing_page` and `uis/talent-pipeline-tracker` — retained in the tree but not served by `uis/start.sh` or the Compose `ui` service (`memory-bank/techContext.md`).
- CV scoring, candidate portal, automatic status emails, commercial proposal sending, ATS bulk actions, background checks/FCRA — not implemented.
- Host-level SSH/firewall provisioning — no host configuration exists in the repository (`infra/` contains only a README).

### 2.3 Environment tested

Docker Compose development stack (`nexova-monorepo`): `ui` (3000/3001), `suppliers-api` (8000), `inventory-api` (8001), `analyzer-api` (8002), `mcp-server` (8100), `keycloak` (8090), Redis, Qdrant, Prefect, Flower, Celery. All live checks were executed on `localhost`; no production host was available.

---

## 3. Method

The review followed the `owasp-security` skill workflow:

1. **Entry points / trust boundaries mapped:** FastAPI routers, Next.js route/API clients, WebSocket and SSE streams, PDF/CSV uploads, MCP JSON-RPC tools, Keycloak tokens, Redis/Qdrant/Prefect control planes.
2. **References loaded:** `review-checklist.md`, `languages.md` (Python/TypeScript), `config-and-supply-chain.md`, `owasp-report.md` (Top 10:2025, ASVS 5.0, LLM 2026, Agentic 2026).
3. **Candidate sweep:** every category was walked for backend, frontend, and agent lanes.
4. **Triage:** each candidate was traced from an attacker-controlled source to a sink. Automated patterns that were not reachable or were already mitigated were dropped or downgraded.
5. **Evidence:** live HTTP probes, `docker ps`/`docker compose config`, targeted and full test suites, builds, and `npm audit`/lockfile checks. Evidence is in `docs/owasp-audit/evidence/`.

**Limitations:** no production host, no external network scan from outside the machine, no evidence-of-exploitation review (no access-log retention was available), and no manual browser penetration test beyond the live API probes.

---

## 4. Server / network baseline

### 4.1 Before

| Control | Observed state |
|---|---|
| Host-published ports | Redis `0.0.0.0:6379`, Qdrant `0.0.0.0:6333-6334`, Prefect `0.0.0.0:4200`, Flower `0.0.0.0:5555`, Keycloak `0.0.0.0:8090` |
| Redis | No password; reachable and controllable by any host that can reach 6379 |
| Qdrant | No API key; collections readable/writable |
| Prefect | No auth; workflow control plane readable |
| Flower | `FLOWER_UNAUTHENTICATED_API=true`; `/api/workers` returned 200 without credentials |
| Keycloak | Bootstrap admin defaulted to `admin/admin`; admin console reachable on the public interface |
| SSH / non-root deploy user / firewall | Not defined anywhere in the repository; could not be verified |
| Folder permissions | `.env` and TinyDB stores are excluded from images (`.dockerignore`), but are ordinary host files with host-user permissions |

### 4.2 After

| Control | Remediated state | Evidence |
|---|---|---|
| Redis | `127.0.0.1:6379`; containers use `redis:6379` on `nexova-net` | `evidence/03-server-hardening.txt` |
| Qdrant | `127.0.0.1:6333-6334` | same |
| Prefect | `127.0.0.1:4200` | same |
| Flower | `127.0.0.1:5555` and `FLOWER_UNAUTHENTICATED_API=false`; `/api/workers` now 401 | same |
| Keycloak | `127.0.0.1:8090`; Compose requires `KC_BOOTSTRAP_ADMIN_PASSWORD` and fails closed if it is missing; recreated with a strong random password | same |
| Application ports | 3000/3001/8000/8001/8002 remain published for the development browser experience; **must sit behind a TLS reverse proxy/firewall in production** | same |
| MCP | 8100 remains published because it is an OAuth 2.1 resource server; all tools require a bearer token and per-tool scope | `evidence/02-after-remediation.txt` |

**Keycloak development password:** the generated value is stored only in `backrooms/services/.runtime/keycloak-admin-password.txt` (gitignored). Copy it into `.env` as `KC_BOOTSTRAP_ADMIN_PASSWORD` before recreating the stack.

### 4.3 Host hardening (SSH, non-root user, permissions, firewall)

These acceptance items cannot be verified from this repository because no host provisioning code exists. They remain **open production actions**. The recommended baseline:

```bash
# SSH: no root login, keys only, explicit allow-list
# /etc/ssh/sshd_config
PermitRootLogin no
PasswordAuthentication no
AllowUsers deploy
# then: sudo systemctl restart ssh

# Dedicated deploy user and folder ownership
sudo useradd --create-home --shell /bin/bash deploy
sudo chown -R deploy:deploy /srv/nexova
sudo chmod 750 /srv/nexova /srv/nexova/backrooms
sudo chmod 600 /srv/nexova/.env /srv/nexova/backrooms/services/Supply_directory_API/*.json

# Firewall: only 22/80/443; close 3000/3001/8000/8001/8002/8090/8100/6379/6333/6334/4200/5555
sudo ufw default deny incoming
sudo ufw allow 22/tcp
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
```

Docker-published ports bypass UFW's INPUT chain on many hosts; the Compose changes above (loopback bindings) are what actually close the infrastructure ports. If a host firewall is used, also add a `DOCKER-USER` chain rule or run Docker rootless.

**Container user:** both `backrooms/services/Dockerfile` and `mcps/nexova-tools-mcp/Dockerfile` run as the image default (root). This is a High hardening gap (H-06), not a Critical one; adding a non-root `USER` requires writable bind-mount/volume ownership and should be done together with deployment, not ad hoc in development.

---

## 5. OWASP Top 10:2025 assessment

Legend: **A** = applies and was evaluated; **N/A** = not applicable; **Fixed** / **Open** / **Partial** = remediation status.

| Category | Backend | Frontend | Agent lane | Findings |
|---|---|---|---|---|
| A01 Broken Access Control (incl. SSRF) | **A** — fixed unauth reads (H-01/H-02/H-03/M-01), fixed public registration (C-01); RFP role separation open (H-07) | **A** — client-side AuthGuard only (L-01); all data APIs now require a token | **A** — MCP scopes per tool; agent token is read-only after H-04; memory pending key is client-supplied (L-03) | C-01, H-01, H-02, H-03, H-04, H-07, M-01, M-08, L-01, L-03 |
| A02 Security Misconfiguration | **A** — headers added; ports closed to loopback; Keycloak default removed (C-03); root containers (H-06); dev `--reload`/`--host 0.0.0.0` | **A** — headers added; HSTS opt-in; CSP open (M-02) | **A** — DNS-rebinding protection on; auth error details off; realm holds only an env placeholder and is rotated at bootstrap (H-04); MCP public but OAuth-protected | C-03, H-04, H-06, M-02 |
| A03 Software Supply Chain Failures | **A** — fixed Next RCE advisories (C-02); lockfiles verified; floating images/no SBOM open (L-02) | **A** — Next 16.5.1, `npm audit` 0; lockfiles committed | **A** — MCP dependencies pinned; `mcpauth` pre-release (L-02); model versions not pinned | C-02, L-02 |
| A04 Cryptographic Failures | **A** — bcrypt cost 12, HS256 secret required; TLS absent in Compose (M-11); data at rest not encrypted (M-11); user PII/password hash committed in a tracked dev DB (H-08) | **A** — bearer token in `localStorage` (M-02); no external scripts/SRI needed | **A** — LLM key env-only; MCP secret env-only and rotated at bootstrap (H-04); no TLS on agent↔MCP in Compose (M-11) | H-04, H-08, M-02, M-11 |
| A05 Injection | **A** — parameterized ORM/query usage, no shell interpolation; log injection fixed (M-12); upload parser risk open | **A** — React escaping; Streamdown sanitized; static JSON-LD only; no raw HTML sinks | **A** — prompt-injection guards and data-only framing; live test blocked (see `evidence/04-prompt-injection.txt`); direct RAG lacks output guard (M-04) | M-04, M-12 |
| A06 Insecure Design | **A** — no rate limits/token budgets (H-05); approval gates for RFP; no candidate-rejection/bulk-ATS actions exist | **A** — client-side validation is usability only; server validates | **A** — no per-user cost cap; tool surface read-only for the agent; MCP write tools require scope | H-05, H-07 |
| A07 Authentication Failures | **A** — invite-only registration (C-01); generic login/reset responses; min 8 chars only, no breach list/MFA (M-10); no login throttling (H-05) | **A** — token in localStorage; client expiry check; logout clears token | **A** — WebSocket token in query (M-06); agent chat requires JWT; MCP OAuth scopes; Keycloak admin fixed | C-01, M-02, M-06, M-10 |
| A08 Software or Data Integrity Failures | **A** — JSON only, no `pickle`/`yaml.load`/`eval`; no signed artifacts (L-02); RAG chunks unsigned (M-05) | **A** — no third-party CDN scripts; self-hosted bundles | **A** — memory writes approval-gated; vector store has no provenance hash (M-05) | M-05, L-02 |
| A09 Security Logging & Alerting Failures | **A** — generic 500 handler; tool/telemetry logs; **no auth success/failure events, no centralized shipping/alerting** (M-03) | **A** — frontend error/network telemetry; URLs sanitized; no security alerting | **A** — guardrail trigger logs and MCP `tool_invocation` logs; no alerting (M-03) | M-03 |
| A10 Mishandling of Exceptional Conditions | **A** — auth fails closed; generic errors; analyzer export leaks exception text (M-07) | **A** — `parseApiError` normalizes; AuthGuard redirects on missing token | **A** — agent maps failures to 503; MCP timeouts; no circuit breaker across RFP components (residual) | M-07 |

### A01 — Broken Access Control (detail)

The dominant issue was **authentication was treated as authorization**. Before the fixes, five endpoints were fully unauthenticated, and public registration minted a valid internal account. The fixes enforce token identity on every sensitive endpoint; the remaining gaps are role-level, not identity-level.

- `POST /knowledge/query` now requires a bearer token (`backrooms/services/knowledge/router.py:24-27`).
- `GET /inventory/products`, `/inventory/products/{id}`, `/inventory/orders` now require a bearer token (`backrooms/services/Inventory-API/routers/inventory.py:140-144, 178-183, 515-519`).
- All analyzer endpoints now require a bearer token (`backrooms/services/APIs/analyzer-api.py:145-148, 210-212, 231-234, 254-266`).
- `GET /telemetry/report` now requires a bearer token (`backrooms/services/telemetry/router.py:133-139`).
- `POST /users` now requires `REGISTRATION_INVITE_CODE`; if unset, registration is closed (`backrooms/services/Supply_directory_API/routes/users.py:40-62, 77-79`).

**SSRF:** no user-supplied URL is fetched server-side. MCP inventory/incident clients use fixed environment URLs; PDF conversion and CSV analysis use local paths built from UUIDs. Marked N/A with evidence.

### A05 — Injection (detail)

- SQL access uses SQLModel/SQLAlchemy `select()`/parameterized `text()` with bound parameters (`backrooms/services/Inventory-API/database.py:82-174`); no string-built SQL was found.
- No `os.system`, `shell=True`, `eval`, `exec`, `pickle.loads`, or `yaml.load` in application code. `data/pipelines/start_worker.py` uses a fixed `subprocess.run` command.
- The analyzer previously wrote the uploaded filename into its log unsanitized; it now keeps only the basename and logs with `%r` (`backrooms/services/APIs/analyzer-api.py:145-148`).
- The RFP upload accepts PDFs only after extension, content-type, size, and `%PDF-` magic-byte checks. It does not content-disarm/malware-scan the PDF; the parser surface remains an accepted risk (M-12).

### A07 — Authentication (detail)

- Passwords: bcrypt cost 12; password reset tokens are single-use JWT `jti` records with expiry; login and forgot-password responses do not enumerate accounts.
- Gaps: minimum length 8 only, no common/breached-password check, no MFA, no login/forgot-password throttling, and stateless JWTs are valid until expiry (no server-side revocation list).
- The backoffice stores the bearer token in `localStorage` (`uis/backoffice/lib/auth/storage.ts:9, 21`), so any future XSS is a token-theft path.

### A09 — Logging (detail)

The code logs security-relevant agent events (one `guardrail_trigger` line per block/redirect/sanitization, MCP `tool_invocation` lines) but does **not** log login success/failure or authorization failures, does not ship logs off-box, and has no alerting thresholds. ASVS 5.0 V16 starts at L2; this is a Medium finding, not a Critical one.

---

## 6. LLM Top 10:2026 assessment

| ID | Risk | Applies | Finding / control | Status |
|---|---|---|---|---|
| LLM01 | Prompt Injection | Yes | Support agent has deterministic input/output guards, RAG/tool sanitization and data-only framing; live §4 test blocked. Direct `/knowledge/query` now wraps retrieved chunks as untrusted data (`data/pipelines/rag.py:297-318`) but has no output guard. | Partial (M-04) |
| LLM02 | Sensitive Information Disclosure | Yes | Unauthenticated RAG endpoint fixed (H-01); agent output guard blocks cross-client/credential/contract leakage; RAG returns only generated answers, not chunks. Single-tenant company KB; no per-tenant filter needed today. | Fixed / residual |
| LLM03 | Excessive Agency | Yes | Agent tools are read-only; RFP approvals require department/arbiter decisions in code. The MCP server still exposes `create_incident`/`update_incident_status`, but the agent's Keycloak client now defaults to `incidents:read` + `inventory:read` only (H-04 fixed). | Mitigated |
| LLM04 | Supply Chain | Yes | Model/embedding IDs come from env (`4GEEKS_LLM`, `4GEEKS_EMBEDDING_MODEL`) and are not pinned; `mcpauth` is a pre-release; no model-signature verification. | Open (L-02) |
| LLM05 | Data and Model Poisoning | Yes | KB chunks have no provenance hash/signature; Qdrant had no auth before remediation. Memory writes are approval-gated with a PII/commercial-terms guard. | Partial (M-05) |
| LLM06 | Unbounded Consumption | Yes | No per-user request/token/cost budget on `/knowledge/query`, `/agent/query`, `/chat/ws`, or RFP triggers; timeouts exist (MCP 5 s, agent 10 s). Telemetry batch is capped at 500. | Open (H-05) |
| LLM07 | Misinformation | Yes | RAG/system prompts require grounding or an explicit "not in the knowledge base" answer; RFP workers enforce numeric traceability; support agent output guard. | Mitigated |
| LLM08 | Hidden Context Exposure | Yes | No API keys/tokens in prompts or tool schemas; system prompts contain policy, not secrets. Tool descriptions are public by design. | Mitigated |
| LLM09 | Vector and Embedding Weaknesses | Yes | Single shared collection; no chunk ACL/signing; Qdrant is now loopback-only. Cross-tenant leakage is not applicable (single company), but poisoning by a local process remains possible. | Partial (M-05) |
| LLM10 | Improper Output Handling | Yes | Agent answers render through Streamdown with sanitization/hardened links; RFP final markdown renders in `<pre>`; model output cannot reach SQL/shell; RFP structured JSON is schema-validated. | Mitigated |

---

## 7. Agentic Top 10:2026 assessment

| ID | Risk | Applies | Finding / control | Status |
|---|---|---|---|---|
| ASI01 | Agent Goal Hijack | Yes | Deterministic guard before memory/retrieval/tools; live injection blocked; RFP PDF text framed as untrusted. Residual novel-phrasing bypass is inherent to the technique. | Partial |
| ASI02 | Tool Misuse & Exploitation | Yes | Per-tool MCP scopes (`incidents:read`, `incidents:write`, `inventory:read`); inventory rejects writes; the agent token is now read-only. MCP write tools still have no human-confirmation prompt at the tool layer, but the support agent cannot reach them. | Mitigated |
| ASI03 | Identity & Privilege Abuse | Yes | Agent uses Keycloak client credentials scoped per task; `nexova-agent` now defaults to `incidents:read` + `inventory:read`, and the committed realm contains no working secret. | Mitigated |
| ASI04 | Agentic Supply Chain | Yes | MCP server and Keycloak image tags pinned; `mcpauth` pre-release; no plugin/model signature verification. | Partial (L-02) |
| ASI05 | Unexpected Code Execution | Yes | The agent does not generate or execute code; no code-execution tool exists. PDF/CSV parsing runs in Celery workers with no shell. | N/A / mitigated |
| ASI06 | Memory & Context Poisoning | Yes | Memory writes require explicit user approval and a guard; RAG chunks are sanitized when used by the agent; KB chunks are not integrity-signed. | Partial (M-05) |
| ASI07 | Insecure Inter-Agent Communication | Yes | Agent→MCP uses OAuth 2.1 bearer tokens with issuer/audience verification; Compose is HTTP-only (no mTLS/TLS), acceptable only on the private Docker network. | Partial (M-11) |
| ASI08 | Cascading Failures | Yes | MCP tool timeout, agent timeout, RFP iteration caps, Celery retry limits; no circuit breaker between RFP pipeline stages or across services. | Partial |
| ASI09 | Human-Agent Trust Exploitation | Yes | The assistant UI labels the agent; RFP drafts are shown with status/evaluation, and approvals are human decisions. No explicit AI-generated-content badge on every answer. | Low |
| ASI10 | Rogue Agents | Yes | Tool invocations logged; guardrail summary endpoint; no kill switch for a running agent or anomaly detection. | Open (M-03) |

**Briefing §5 irreversible actions — confirmation status**

| Action | Implemented? | Human confirmation |
|---|---|---|
| Automatically reject a candidate | No candidate-rejection action exists | N/A |
| Send a commercial proposal/contract | No send/email tool exists; RFP produces a downloadable final document | N/A |
| Mark a support ticket resolved without confirmation | MCP `update_incident_status` exists behind `incidents:write`; the support agent token is read-only and never calls it | **No confirmation gate at the MCP tool layer** — only the `incidents:write` scope boundary for other clients |
| Bulk-modify candidate statuses in the ATS | No ATS/bulk action exists | N/A |

---

## 8. Findings

### Critical

#### C-01 — Public self-registration granted full authenticated data access
- **Severity / category:** Critical · CWE-284/CWE-306 · OWASP A01, A07 · LLM02
- **Location:** `backrooms/services/Supply_directory_API/routes/users.py:77-79`; `models.py:96-103`
- **Path:** unauthenticated `POST /users` → 201 + login → bearer token with `role=user` → inventory/incidents/RFP/telemetry/RAG endpoints (all only required authentication)
- **Impact:** any external person could create an account without verification and read internal operational data (inventory orders with supplier/unit cost/user UUID, incidents, RFP tickets, telemetry) and use the paid RAG endpoint.
- **Fix:** registration is invite-only. `POST /users` compares `invite_code` against `REGISTRATION_INVITE_CODE` in constant time; if the variable is unset, registration is closed with 403. The `/register` page collects the invite code and sends it as `invite_code`; it is never stored or echoed.
- **Evidence:** `evidence/01-before-remediation.txt` (201 + six 200s as a self-registered user); `evidence/02-after-remediation.txt` (403 without invite, 200s with a valid token). The temporary test user was deleted; `suppliers_db.json` contains no audit user.
- **Status:** Fixed.

#### C-02 — Next.js 16.3.0 contained critical remote-code-execution advisories
- **Severity / category:** Critical · CWE-1395 · OWASP A03
- **Location:** `uis/backoffice/package.json:12`, `uis/website/package.json:12`
- **Path:** unauthenticated attacker → Next.js Image Optimization / `next/og` / `use cache` vulnerable code paths
- **Impact:** multiple published RCE/SSRF/cache-poisoning advisories; the most severe are unauthenticated RCE on Windows-hosted servers and in the Image Optimization API.
- **Fix:** upgraded both apps to `next@16.5.1` and `eslint-config-next@16.5.1`, refreshed lockfiles, rebuilt the UI container (`--renew-anon-volumes` so the image’s new modules are visible), and re-ran builds/lint/typecheck/Jest.
- **Evidence:** `evidence/06-dependency-audit.txt` — before: 4 vulnerabilities (3 high, 1 critical); after: `npm audit --omit=dev` = 0 in both apps; live container reports 16.5.1.
- **Status:** Fixed.

#### C-03 — Internal control planes and identity provider exposed on all interfaces
- **Severity / category:** Critical · CWE-306/CWE-1188/CWE-798 · OWASP A02, A05
- **Location:** `docker-compose.yml` (ports for `redis`, `qdrant`, `prefect-server`, `flower`, `keycloak`), `FLOWER_UNAUTHENTICATED_API`
- **Path:** any host that can reach the Docker host → Redis (no auth), Qdrant (no auth), Prefect (no auth), Flower (unauthenticated API), Keycloak (default `admin/admin`) → data tampering, workflow control, IdP takeover, token minting for the MCP resource server.
- **Impact:** an attacker on the same network could read/modify the vector store, enqueue/terminate Celery work, alter Prefect flows, and mint MCP tokens; this is a full compromise of the agentic control plane.
- **Fix:** bound all five services to `127.0.0.1`; set `FLOWER_UNAUTHENTICATED_API=false` (API now 401); Compose now requires `KC_BOOTSTRAP_ADMIN_PASSWORD` and fails closed if it is absent; Keycloak was recreated with a strong random bootstrap password stored in the gitignored runtime file.
- **Evidence:** `evidence/03-server-hardening.txt` — before/after `docker ps`, Qdrant/Prefect/Flower/Keycloak probes, Compose fail-closed error.
- **Status:** Fixed in the repository and the running development stack. Application ports 3000/3001/8000/8001/8002 remain published for development and need TLS/reverse-proxy/firewall treatment in production.

### High

#### H-01 — Unauthenticated RAG knowledge-base endpoint
- **Severity / category:** High · CWE-306 · OWASP A01 · LLM02, LLM06
- **Location:** `backrooms/services/knowledge/router.py:24-27` (before the fix)
- **Path:** unauthenticated `POST /knowledge/query` → `data.pipelines.rag.query()` → embedding + generation LLM
- **Impact:** internal commercial knowledge disclosure and denial-of-wallet; repeated queries could systematically extract policy/pricing content.
- **Fix:** require `get_current_user`; retrieved chunks are now wrapped as untrusted data by default (`data/pipelines/rag.py:297-318`).
- **Evidence:** before 200 / after 401 (`evidence/01`, `evidence/02`); authenticated 200 still works.
- **Status:** Fixed.

#### H-02 — Unauthenticated inventory and order reads
- **Severity / category:** High · CWE-306 · OWASP A01
- **Location:** `backrooms/services/Inventory-API/routers/inventory.py:140-144, 178-183, 515-519`
- **Path:** unauthenticated `GET /inventory/products`, `/inventory/products/{id}`, `/inventory/orders` → supplier names, unit costs, stock, user UUIDs
- **Impact:** internal operational data disclosure to any host on the network.
- **Fix:** bearer-token dependency on all three reads.
- **Evidence:** before 200 / after 401; authenticated 200.
- **Status:** Fixed.

#### H-03 — Unauthenticated incident analyzer API
- **Severity / category:** High · CWE-306 · OWASP A01, A06, A09
- **Location:** `backrooms/services/APIs/analyzer-api.py:145-148, 210-212, 231-234, 254-266`
- **Path:** unauthenticated upload/status/export/dead-letter endpoints → shared upload directory, Celery broker, aggregate incident metrics
- **Impact:** arbitrary file staging and analysis, task-result/dead-letter disclosure, resource exhaustion.
- **Fix:** bearer-token dependency on every endpoint; uploaded filename reduced to a basename and logged with `%r`.
- **Evidence:** before 200 / after 401; frontend client now uses `authorizedFetch` (`uis/backoffice/lib/incidents.ts`).
- **Status:** Fixed.

#### H-04 — MCP agent identity had excess scope and a development secret
- **Severity / category:** High · CWE-269/CWE-798 · OWASP A01, A02 · LLM03, ASI03
- **Location:** `mcps/nexova-tools-mcp/keycloak/realm-nexova.json:124-140`; `docker-compose.yml` `MCP_AGENT_CLIENT_SECRET`; `mcps/nexova-tools-mcp/keycloak/rotate-agent-secret.py`
- **Path:** a leaked/obtained `nexova-agent` token → MCP `create_incident`/`update_incident_status` even though the support agent only calls read tools
- **Impact:** an agent compromise or secret leak could modify incident state; the original default secret was public in the repo.
- **Fix applied:** the realm now contains only the non-secret placeholder `${env.MCP_AGENT_CLIENT_SECRET}` and the agent's `defaultClientScopes` are reduced to `incidents:read` and `inventory:read`. A one-shot `keycloak-init` Compose service runs `rotate-agent-secret.py` after the realm import, sets the real secret through the Keycloak Admin API, and verifies that the resulting token has no `incidents:write`. Compose fails closed if `MCP_AGENT_CLIENT_SECRET` is unset.
- **Evidence:** `evidence/07-mcp-and-registration.txt` — rotated secret token 200, old secret 401, granted scopes read-only, MCP `create_incident` 403 `insufficient_scope`.
- **Status:** Fixed.

#### H-05 — No rate limits or token/cost budgets on authentication and LLM endpoints
- **Severity / category:** High · CWE-770/CWE-307 · OWASP A06, A07 · LLM06
- **Location:** `backrooms/services/Supply_directory_API/routes/auth.py:63` (login), `routes/users.py` (registration), `services/knowledge/router.py`, `services/support_agent/router.py`, `support_agent/chat/router.py`, `services/rfp/router.py` (trigger endpoints)
- **Path:** an authenticated or unauthenticated caller → repeated login attempts or LLM/RFP calls → lockout avoidance, cost amplification, queue exhaustion
- **Impact:** credential stuffing/brute force, denial of wallet, Celery queue starvation.
- **Fix (recommended):** per-IP/per-user limits on auth; per-user daily token/cost budget reserved atomically before model calls; cap agent steps/tool calls; alert on spend/queue anomalies.
- **Status:** Open.

#### H-06 — Containers run as root; no host SSH/firewall baseline in the repository
- **Severity / category:** High · CWE-250 · OWASP A02, A05
- **Location:** `backrooms/services/Dockerfile`, `mcps/nexova-tools-mcp/Dockerfile` (no `USER`); no host provisioning under `infra/`
- **Impact:** container compromise yields root inside the container, and the acceptance items (no SSH root login, non-root deploy user, firewall) cannot be verified.
- **Fix:** add a non-root user to both images with writable volume ownership; provision the host with the §4.3 baseline and capture `sshd -T`, `ufw status`, and file-permission evidence.
- **Status:** Open (deployment action).

#### H-07 — RFP endpoints lack function-level role separation
- **Severity / category:** High · CWE-862 · OWASP A01, A06
- **Location:** `backrooms/services/rfp/router.py:340-392` (`start_response`), `479-522` (`start_approval`), `428-476` (`get_ticket`), `395-425` (`list_tickets`)
- **Path:** any authenticated `role=user` account → start costly response/approval runs, read every ticket and final document
- **Impact:** internal users (or a compromised low-privilege account) can trigger paid LLM pipelines and read all client RFP data. Approval decisions themselves are correctly restricted to assigned departments/arbiters (`router.py:557-649`).
- **Fix:** define a sales/RFP permission (role or explicit permission) for trigger and list/detail endpoints; keep approver checks as-is.
- **Status:** Open (product decision).

#### H-08 — Real user PII and a password hash are committed in the tracked TinyDB store
- **Severity / category:** High · CWE-312/CWE-540 · OWASP A04, A02
- **Location:** `backrooms/services/Supply_directory_API/suppliers_db.json` (tracked by git; contains an email, phone, address, and bcrypt hash for the development admin user)
- **Path:** anyone with read access to the repository or its git history → user PII and an offline-crackable password hash
- **Impact:** personal data exposure and credential risk; the same file is also the live auth store during development. `.dockerignore` excludes it from images, but `.gitignore` does not exclude it from version control.
- **Fix (recommended):** `git rm --cached` the file, add it (and `password_resets_db.json`) to `.gitignore`, seed development users from a script/environment using the invite-code flow, and rotate the exposed password. Removing it from the current tree does not remove it from history; treat the committed password as compromised.
- **Status:** Open — repository-owner action; do not commit the file as part of this audit.

### Medium

#### M-01 — Unauthenticated telemetry report
- **Severity / category:** Medium · CWE-306 · OWASP A01
- **Location:** `backrooms/services/telemetry/router.py:133-139`
- **Impact:** internal usage/latency/error analytics disclosure.
- **Fix:** bearer-token dependency; frontend already used `authorizedFetch`.
- **Evidence:** before 200 / after 401.
- **Status:** Fixed.

#### M-02 — Bearer token in `localStorage`; no Content-Security-Policy
- **Severity / category:** Medium · CWE-522/CWE-693 · OWASP A04, A07
- **Location:** `uis/backoffice/lib/auth/storage.ts:9, 21`; `uis/backoffice/next.config.ts`, `uis/website/next.config.ts`
- **Impact:** any XSS can exfiltrate a 30–60 minute bearer token. The missing CSP removes a defense-in-depth layer.
- **Fix applied:** baseline headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`) and opt-in HSTS. **Residual:** move to an HttpOnly, `SameSite` cookie (with CSRF protection) or add a nonce-aware CSP.
- **Status:** Partial.

#### M-03 — No security-event logging, off-box shipping, or alerting
- **Severity / category:** Medium · CWE-778 · OWASP A09
- **Location:** `backrooms/services/Supply_directory_API/routes/auth.py:63-87` (no login success/failure log); no log shipper/alert rules in repo
- **Impact:** brute force, authorization failures, and guardrail blocks are not reliably detectable; no evidence trail for GDPR/FIPA incident response.
- **Fix (recommended):** structured auth event logs (user id, IP, result, request id; never passwords/emails), log authorization failures, ship to a central store, alert on thresholds.
- **Status:** Open.

#### M-04 — Direct RAG endpoint has no output guard; prompt injection only partially mitigated
- **Severity / category:** Medium · CWE-74 · OWASP A05 · LLM01, LLM09
- **Location:** `backrooms/services/knowledge/router.py:24-37`; `data/pipelines/rag.py`
- **Impact:** a poisoned knowledge-base chunk can still steer the generated answer within the data-only framing; the endpoint does not run the support agent's output guard or sanitizer.
- **Fix applied:** `query()` now wraps retrieved context as untrusted by default. **Residual:** reuse `support_agent.guardrails.isolation`/`output_guard` on the direct RAG path or route it through the guarded agent.
- **Status:** Partial.

#### M-05 — Vector-store content has no ACL/provenance/signature
- **Severity / category:** Medium · CWE-345 · OWASP A08 · LLM05, LLM09, ASI06
- **Location:** `data/process/rag.py`, Qdrant collection; writable before remediation
- **Impact:** a local process or compromised dependency can poison or replace knowledge chunks; there is no hash/signature to detect tampering.
- **Fix applied:** Qdrant is loopback-only and no longer reachable from the network. **Residual:** add per-chunk provenance hashes, ingestion review, and periodic integrity checks.
- **Status:** Partial.

#### M-06 — WebSocket bearer token in the query string
- **Severity / category:** Medium · CWE-598 · OWASP A07, A09
- **Location:** `backrooms/services/support_agent/chat/router.py:78`
- **Impact:** tokens can appear in proxy/access logs and browser history (URL is `ws://…/chat/ws?token=…`).
- **Fix (recommended):** use a short-lived one-time WebSocket ticket exchanged in the body/header, or a secure cookie.
- **Status:** Open.

#### M-07 — Analyzer failure responses expose internal exception text
- **Severity / category:** Medium · CWE-209 · OWASP A10
- **Location:** `backrooms/services/APIs/analyzer-api.py:128-138, 278`
- **Impact:** Celery exception class/message can leak file paths, library internals, or SQL fragments to authenticated clients.
- **Fix (recommended):** return a stable error code/message and keep the detail in server logs.
- **Status:** Open.

#### M-08 — `/users` list exposes every user id/role to any authenticated user
- **Severity / category:** Medium · CWE-200 · OWASP A01
- **Location:** `backrooms/services/Supply_directory_API/routes/users.py:89`
- **Impact:** account enumeration and role mapping for a low-privilege account.
- **Fix (recommended):** restrict to admin, or return only the caller’s record.
- **Status:** Open.

#### M-09 — Unbounded telemetry ingestion batch
- **Severity / category:** Medium · CWE-770 · OWASP A06 · LLM06
- **Location:** `backrooms/services/telemetry/models.py:66-72`
- **Impact:** the endpoint is intentionally unauthenticated for the website/login screens; an oversized batch could exhaust memory/storage.
- **Fix:** `MAX_EVENTS_PER_BATCH = 500`; larger batches return 422.
- **Status:** Fixed.

#### M-10 — Weak password policy and no MFA
- **Severity / category:** Medium · CWE-521/CWE-308 · OWASP A07
- **Location:** `backrooms/services/Supply_directory_API/models.py:98, 214, 219`
- **Impact:** 8-character passwords with no common/breached-password check; no second factor for an internal backoffice holding client data.
- **Fix (recommended):** ASVS 6.2.4/6.2.12 blocklist, 15+ recommended length, MFA for admin/manager roles.
- **Status:** Open.

#### M-11 — HTTP-only Compose; no TLS for app or agent↔MCP traffic
- **Severity / category:** Medium · CWE-319 · OWASP A04 · ASI07
- **Location:** `docker-compose.yml` (all services HTTP); `MCP_SERVER_URL=http://…`
- **Impact:** credentials/tokens and client data travel in clear text on the host network; acceptable only on a trusted dev machine.
- **Fix (recommended):** terminate TLS at a reverse proxy, set `ENABLE_HSTS=1`, use HTTPS URLs for MCP/Keycloak in production.
- **Status:** Open (deployment).

#### M-12 — PDF uploads are validated by signature only; parser runs unsandboxed
- **Severity / category:** Medium · CWE-400/CWE-434 · OWASP A05, A06
- **Location:** `backrooms/services/rfp/router.py:251-337`, `data/pipelines/rfp_intake/pdf.py`
- **Impact:** a crafted PDF can attack MarkItDown/pdfminer or consume worker resources; there is no AV/content-disarm step.
- **Fix (recommended):** run conversion in a constrained worker, add file-size/time limits already present, and scan uploads before processing.
- **Status:** Accepted risk / hardening.

### Low

#### L-01 — AuthGuard is client-side only
- **Location:** `uis/backoffice/components/auth/AuthGuard.tsx`
- **Impact:** protected UI can flash before redirect; all actual data still requires a server-verified token, so this is defense-in-depth.
- **Status:** Open (low).

#### L-02 — Floating image tags, no SBOM/CI enforcement, `mcpauth` pre-release
- **Location:** Dockerfiles (`ghcr.io/astral-sh/uv:latest`, `python:3.13-slim`, `node:22-alpine`, `redis:7-alpine`), `mcps/nexova-tools-mcp/uv.lock`
- **Impact:** supply-chain drift and no automated vulnerability gate.
- **Status:** Open (low/medium).

#### L-03 — Agent memory pending proposal keyed only by client-supplied `conversation_id`
- **Location:** `backrooms/services/support_agent/memory/store.py:388-407`; `memory_nodes.py:218-262`
- **Impact:** a user who knows/guesses another conversation id could resolve its pending proposal; pending facts are guarded and approvals are explicit, so impact is limited.
- **Fix (recommended):** key pending proposals by `(user_id, conversation_id)`.
- **Status:** Open (low).

---

## 9. Remediation log

| File / area | Change | Finding |
|---|---|---|
| `backrooms/services/knowledge/router.py` | Bearer auth on `POST /knowledge/query` | H-01 |
| `backrooms/services/Inventory-API/routers/inventory.py` | Bearer auth on product/order reads | H-02 |
| `backrooms/services/APIs/analyzer-api.py` | Bearer auth on all endpoints; filename sanitization | H-03 |
| `backrooms/services/telemetry/router.py` | Bearer auth on `/telemetry/report` | M-01 |
| `backrooms/services/telemetry/models.py` | 500-event batch cap | M-09 |
| `backrooms/services/Supply_directory_API/routes/users.py` + `models.py` | Invite-only registration, constant-time compare | C-01 |
| `uis/backoffice/app/register/page.tsx`, `lib/auth/{types,session}.ts` | Invite-code field and payload | C-01 |
| `docker-compose.yml` | Loopback bindings for Redis/Qdrant/Prefect/Flower/Keycloak; Flower auth; required Keycloak password | C-03 |
| `.env.example` | Invite code and required Keycloak password documentation | C-01/C-03 |
| `uis/backoffice` + `uis/website` `package.json`/lockfiles | Next.js 16.5.1, eslint-config-next 16.5.1 | C-02 |
| `backrooms/services/security_headers.py` + three FastAPI apps | Baseline security headers | A02 |
| `uis/backoffice/next.config.ts`, `uis/website/next.config.ts` | Baseline headers, opt-in HSTS | A02 |
| `data/pipelines/rag.py` | Untrusted-context wrapper on the direct RAG path | M-04 |
| `uis/backoffice/lib/incidents.ts` | Analyzer calls use `authorizedFetch` | H-03 |
| `mcps/nexova-tools-mcp/keycloak/realm-nexova.json` | Env placeholder for the agent secret; read-only default scopes | H-04 |
| `mcps/nexova-tools-mcp/keycloak/rotate-agent-secret.py` + `keycloak-init` Compose service | Bootstrap rotation through the Keycloak Admin API and scope verification | H-04 |
| `docker-compose.yml` | Requires `MCP_AGENT_CLIENT_SECRET`; waits for `keycloak-init` before the agent starts | H-04 |

---

## 10. Verification

| Check | Result | Evidence |
|---|---|---|
| Full backend suite | 808 passed | `evidence/05-test-runs.txt` |
| Targeted changed-surface suite | 108 passed | same |
| Guardrail suites | 87 passed | same, `evidence/04-prompt-injection.txt` |
| RAG query tests | 3 passed | same |
| Frontend Jest | 292 passed / 35 suites | same |
| Backoffice build / lint / tsc | clean | same |
| Website build / lint | clean | same |
| `npm audit --omit=dev` (both apps) | 0 vulnerabilities | `evidence/06-dependency-audit.txt` |
| Live UI container | Next 16.5.1 | same |
| `uv lock --check` (3 projects) | OK | same |
| `docker compose config -q` | OK with required password; fails closed without it | `evidence/03-server-hardening.txt` |
| Live unauthenticated probe | 401 on all five protected endpoints | `evidence/02-after-remediation.txt` |
| Live authenticated probe | 200 on all five endpoints with a valid token | same |
| Live registration without invite | 403 | same |
| Live prompt injection | blocked with a refusal | `evidence/04-prompt-injection.txt` |
| MCP agent secret rotation | new secret 200, old secret 401 | `evidence/07-mcp-and-registration.txt` |
| MCP agent scopes | `incidents:read inventory:read` only; `create_incident` 403 | same |
| Invite-gated registration | 403 without code; 201 + login + inventory 200 with code | same |
| `docker compose config -q` | passes with `.env`; fails closed without required secrets | same |

---

## 11. Residual risks and production readiness

### Must complete before public production

1. **TLS + reverse proxy** for 3000/3001/8000/8001/8002/8100/8090; set `ENABLE_HSTS=1`; never publish Redis/Qdrant/Prefect/Flower/Keycloak beyond loopback (already done in Compose).
2. **Host hardening evidence:** `PermitRootLogin no`, key-only SSH, dedicated non-root deploy user, explicit folder permissions, host firewall (§4.3). The repository has no host provisioning to verify.
3. **Keycloak/MCP credentials:** rotation is now automated by the `keycloak-init` service, which reads `MCP_AGENT_CLIENT_SECRET` from `.env`/the environment and applies it through the Admin API. Keep `.env`/a vault as the source of truth, verify `keycloak-init` completes on every fresh stack, and rotate the secret periodically. The committed realm contains only an env placeholder.
4. **Rate limits and cost budgets** for login, registration, password reset, `/knowledge/query`, `/agent/query`, `/chat/ws`, and RFP triggers.
5. **Security logging/alerting:** log authentication success/failure and authorization failures; ship off-box; alert on guardrail blocks, MCP write calls, and spend anomalies.
6. **RFP role separation:** define the sales/RFP permission for trigger/list/detail endpoints.
7. **Remove the dev user store from version control:** untrack `backrooms/services/Supply_directory_API/suppliers_db.json`, add it to `.gitignore`, rotate the exposed development password, and seed users from a script using the invite-code flow. Removing it from the current tree does not erase git history.

### Recommended next

- Move the backoffice token out of `localStorage` into an HttpOnly/SameSite cookie with CSRF protection, or add a nonce-aware CSP.
- Add per-chunk provenance hashes/integrity checks to the KB and a review step for KB ingestion.
- Add a non-root `USER` to both Dockerfiles and pin base images by digest; add an SBOM and CI dependency/security gate.
- Replace the WebSocket query-string token with a short-lived ticket.
- Return generic analyzer errors while logging details.
- Add explicit AI-generated-content labelling in the assistant UI.
- Add a kill switch/circuit breaker for agent runs and RFP stages.

### Accepted / documented limitations

- The “white-text CV” injection test cannot be run because no CV scoring API exists in the served stack; the equivalent RFP PDF path is framed as untrusted, and the support-agent §4 case is demonstrated live and in regression.
- The RAG corpus is the company knowledge base, not a candidate database; if a candidate RAG is added later, tenant/ACL filtering at retrieval time is mandatory (LLM02/LLM09).
- No evidence of exploitation was found because the stack does not retain access logs; this is itself part of M-03.

---

## 12. Regulatory mapping

| Framework | Relevance to these findings | Action |
|---|---|---|
| **GDPR (Spain/EU)** — Art. 5, 25, 32, 33/34 | Unauthenticated access to internal records, the public registration bypass, and the committed user PII/password hash involved personal data (user profiles, client/incident data, RFP client contacts). GDPR requires appropriate technical measures and notification to the AEPD within **72 hours** of a breach that poses a risk to individuals. | Complete host hardening, logging, access reviews, and the H-08 untracking/password rotation; document the audit as evidence of Art. 32 controls; keep the incident-response contact path current. |
| **FIPA (Florida)** — Fla. Stat. §501.171 | The Miami operation processes personal information; FIPA requires notice within **30 days** for breaches affecting Florida residents. | Include the US incident-response procedure in the runbook. |
| **FCRA** | Only if Nexova performs background checks as part of selection. No background-check pipeline exists in this repository. | Confirm before building any FCRA-covered workflow. |

---

## Appendix A — Reproduce the evidence

```bash
# Unauthenticated probes (after remediation: 401)
curl -i http://localhost:8001/inventory/products
curl -i http://localhost:8001/inventory/orders
curl -i http://localhost:8001/telemetry/report
curl -i http://localhost:8002/tasks/dead-letter
curl -i -X POST http://localhost:8001/knowledge/query \
  -H 'Content-Type: application/json' -d '{"question":"fee floor"}'

# Registration without the invite code (after: 403)
curl -i -X POST http://localhost:8000/users \
  -H 'Content-Type: application/json' \
  -d '{"email":"probe@example.com","password":"Probe-Pass-123"}'

# Infrastructure ports (after: 127.0.0.1 only)
docker ps --format '{{.Names}} {{.Ports}}' | grep -E 'redis|qdrant|prefect|flower|keycloak'
curl -i http://127.0.0.1:5555/api/workers   # 401

# Dependency state
cd uis/backoffice && npm audit --omit=dev
cd ../website && npm audit --omit=dev

# Tests
cd backrooms/services && ./.venv/Scripts/python.exe -m pytest -q
cd ../.. && npx jest --runInBand
```

## Appendix B — Sign-off checklist

- [x] All 10 OWASP Top 10:2025 categories evaluated separately for backend, frontend, and agent lanes
- [x] LLM Top 10:2026 and Agentic Top 10:2026 evaluated
- [x] Section 3 inventory mapped to actual components with owners
- [x] At least one briefing §4 prompt-injection case demonstrated and blocked
- [x] Section 5 irreversible actions assessed; no candidate-rejection/proposal-send/bulk-ATS actions exist
- [x] Every Critical finding fixed with before/after evidence
- [ ] Host SSH/non-root/firewall evidence captured (requires host access)
- [x] MCP credential rotation and agent scope reduction (one-time `mcps/**` approval granted; `keycloak-init` verified)
- [ ] TLS/reverse proxy and LLM rate budgets deployed

---

*Generated with the `owasp-security` skill (OWASP Top 10:2025, ASVS 5.0, LLM 2026, Agentic 2026).*
