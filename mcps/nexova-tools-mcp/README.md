# Nexova company-tools MCP server

An independent [Model Context Protocol](https://modelcontextprotocol.io) server
that exposes Nexova's company tools to any authorized MCP client (other agents,
teams, or partners). It relies on the existing Incidents Manager and inventory
APIs; it does not replace them.

- **Transport:** Streamable HTTP at `/mcp` (required for remote clients and the
  MCP Playground; stdio cannot carry OAuth).
- **Auth:** OAuth 2.1 resource server via [`mcpauth`](https://mcp-auth.dev/)
  (Protected Resource Metadata, bearer JWT validation against the OIDC
  provider's JWKS, issuer/audience/scopes). FastMCP's built-in auth is not used.
- **Provider:** Keycloak (realm import in `keycloak/realm-nexova.json`).
- **Downstream:** Incidents Manager and inventory HTTP APIs. Inventory is
  **read-only by design**; write attempts are explicitly rejected.

## Tools

| Tool | Scope | Description |
|---|---|---|
| `whoami` | none | Return the verified subject, client id, issuer, audience, and scopes |
| `create_incident` | `incidents:write` | Create a ticket (`POST /api/incidents`) |
| `get_incident_status` | `incidents:read` | Read one ticket by UUID or list by status/origin/branch/category |
| `update_incident_status` | `incidents:write` | Change lifecycle status via `PATCH /api/incidents/{id}/status` |
| `query_inventory` | `inventory:read` | Read stock; any non-`read` operation is explicitly rejected |

Every tool documents its name, description, input schema, and output shape in
the MCP discovery response, so an external client needs no extra human context.

### Inventory write attempts

There is deliberately no inventory write tool. Calling `query_inventory` with an
`operation` other than `read` returns `non_read_operation_rejected` with
`allowed_operations: ["read"]` and performs **no** HTTP request; unknown write
fields are rejected by the tool schema before execution.

## Layout

```text
mcps/nexova-tools-mcp/
├── pyproject.toml
├── keycloak/realm-nexova.json   # dev realm: clients, scopes, audience mapper
├── src/nexova_mcp/
│   ├── config.py                # env-driven Settings
│   ├── errors.py                # stable error codes + payloads
│   ├── logging.py               # one structured log line per invocation
│   ├── auth.py                  # mcpauth resource-server + scope middleware
│   ├── server.py                # FastMCP + Starlette app factory
│   ├── clients/                 # HTTP adapters (incidents + read-only inventory)
│   └── tools/                   # typed MCP tool factories
└── tests/
```

## Run locally

```bash
# From mcps/nexova-tools-mcp
uv sync
MCP_AUTH_ISSUER=http://localhost:8090/realms/nexova \
MCP_RESOURCE_URL=http://localhost:8100/mcp \
MCP_INVENTORY_API_URL=http://localhost:8001 \
MCP_INCIDENTS_API_URL=http://localhost:8001 \
MCP_SERVICE_LOGIN_URL=http://localhost:8000/auth/login \
MCP_SERVICE_EMAIL=your-service-user@example.com \
MCP_SERVICE_PASSWORD='your-service-password' \
uv run python -m nexova_mcp
```

Or via Docker Compose (adds `keycloak` + `mcp-server` services):

```bash
docker compose up keycloak inventory-api mcp-server
```

Endpoints:

| Path | Auth | Purpose |
|---|---|---|
| `GET /health` | none | Liveness probe |
| `GET /.well-known/oauth-protected-resource/mcp` | none | Protected Resource Metadata (RFC 9728) |
| `POST /mcp` | Bearer OAuth token | MCP Streamable HTTP (initialize, tools/list, tools/call) |

## MCP Playground (Codespaces)

MCP Playground runs remotely, so `localhost` will not work. Use the public
Codespaces forwarded URLs.

1. Open the repo in a Codespace and start the stack:
   `docker compose up -d keycloak suppliers-api inventory-api mcp-server`
2. In the **Ports** panel, set `8090` (Keycloak) and `8100` (MCP) to **Public**.
3. Create or reuse an active service user for incident tools (the MCP server
   logs in with it on port 8000 internally):
   ```bash
   curl -s -X POST http://localhost:8000/users \
     -H 'Content-Type: application/json' \
     -d '{"email":"mcp-service@nexova-corp.com","password":"choose-a-strong-password","name":"MCP Service"}'
   ```
4. Export the public URLs (replace `<codespace>`), then recreate the two
   services:
   ```bash
   export MCP_RESOURCE_URL=https://<codespace>-8100.app.github.dev/mcp
   export MCP_AUTH_AUDIENCE=nexova-mcp
   export MCP_AUTH_ISSUER=https://<codespace>-8090.app.github.dev/realms/nexova
   export MCP_AUTH_ISSUER_CONTAINER=https://<codespace>-8090.app.github.dev/realms/nexova
   export KC_HOSTNAME_CONTAINER=https://<codespace>-8090.app.github.dev
   export MCP_SERVICE_EMAIL=your-service-user@example.com
   export MCP_SERVICE_PASSWORD='your-service-password'
   docker compose up -d --force-recreate keycloak mcp-server
   ```
5. Verify from outside the container:
   ```bash
   curl https://<codespace>-8100.app.github.dev/health
   curl https://<codespace>-8100.app.github.dev/.well-known/oauth-protected-resource/mcp
   ```
6. In Playground, connect to the MCP URL above, complete OAuth with the
   `nexova-mcp-playground` public/PKCE client, and request the tool scopes. If
   Playground uses Dynamic Client Registration, enable it in Keycloak or use the
   pre-registered client.

The stable audience (`nexova-mcp`) means you do **not** edit the realm mapper
when the forwarded URL changes.

### Temporary tunnel (non-Codespaces)

If you are not in Codespaces, a quick tunnel works functionally, e.g.
`cloudflared tunnel --url http://localhost:8100` and
`cloudflared tunnel --url http://localhost:8090`. Use the resulting HTTPS URLs
as `MCP_RESOURCE_URL` (append `/mcp`) and `KC_HOSTNAME_CONTAINER` /
`MCP_AUTH_ISSUER_CONTAINER` (append `/realms/nexova`), then recreate `keycloak` and `mcp-server`. This is a
functional substitute only; the acceptance checklist asks for a **public
Codespaces forwarded URL**.

### Static auth header in MCP Playground

MCP Playground may present an **auth headers** panel instead of running the
OAuth redirect. In that case, mint a client-credentials token and add it as a
header:

```bash
curl -s -X POST "https://<keycloak>/realms/nexova/protocol/openid-connect/token" \
  -d grant_type=client_credentials \
  -d client_id=nexova-agent \
  -d client_secret=change-me-agent-secret \
  -d 'scope=incidents:read incidents:write inventory:read'
```

Use the returned `access_token`:

| Header | Value |
|---|---|
| `Authorization` | `Bearer <access_token>` |

Blank optional fields from UI clients are accepted and treated as “not
provided” (e.g. an empty `product_id` or `operation`), so the tool forms can be
submitted with only the field you care about filled in.

### Using an existing Keycloak account

The MCP server trusts **Keycloak**, not the app's TinyDB users. To act as an
existing Keycloak user (for example `nexova-tester`), use the public
`nexova-mcp-playground` client. For CLI/testing, the dev realm enables the
password grant:

```bash
curl -s -X POST "http://localhost:8090/realms/nexova/protocol/openid-connect/token" \
  -d grant_type=password \
  -d client_id=nexova-mcp-playground \
  -d username=nexova-tester \
  -d password=nexova-tester \
  -d 'scope=openid incidents:read incidents:write inventory:read'
```

Use the returned `access_token` as `Authorization: Bearer <token>` against
`/mcp`. The user-facing clients include the standard `sub` mapper; `mcpauth`
requires the `sub` claim. For a browser, use the same client with the
authorization-code + PKCE flow.

If “already registered account” means an existing **app/TinyDB** user, that
account is the MCP server's downstream Incidents API service account: set
`MCP_SERVICE_EMAIL` / `MCP_SERVICE_PASSWORD` (or `MCP_SERVICE_TOKEN`) to that
user. The MCP client identity is still a Keycloak token.

## Discovery

MCP clients discover the tools through `tools/list`; the token is also
authenticated before discovery, so an unauthenticated client sees nothing.
Each tool documents its own name, description, and input/output schema. The
server-level instructions and the Protected Resource Metadata are served at the
paths above.

## Scopes and least privilege

| Scope | Grants |
|---|---|
| `incidents:read` | Read ticket status/metadata |
| `incidents:write` | Create tickets and update lifecycle status |
| `inventory:read` | Read product stock only |

`ScopeEnforcementMiddleware` maps `tools/call` to the tool's required scope and
returns **403** before the tool runs when a scope is missing. Authentication
(missing/invalid/expired token) is handled by `mcpauth` and returns **401**.

## Error codes

| Code | HTTP | Meaning |
|---|---|---|
| `missing_auth_header`, `invalid_auth_header_format`, `missing_bearer_token` | 401 | No usable bearer token |
| `invalid_token`, `invalid_issuer`, `invalid_audience` | 401 | Token rejected by `mcpauth` |
| `insufficient_scope` (`missing_required_scopes`) | 403 | Token lacks the tool's scope |
| `validation_error` | 422 | Invalid arguments/schema |
| `incident_not_found` | 404 | Unknown ticket identifier |
| `product_not_found` | 404 | Unknown inventory product id |
| `invalid_transition` | 400/409 | Illegal lifecycle change |
| `non_read_operation_rejected` | 405 | Write attempt against inventory |
| `upstream_unavailable` | 503 | Downstream Incidents/inventory API failed |
| `internal_error` | 500 | Unexpected server failure |

Authentication and authorization responses are emitted by `mcpauth` before the
tool runs; tool-level failures are structured JSON-RPC errors carrying the code
above.

## Logging

Every tool invocation emits exactly one JSON log line:

```json
{"event":"tool_invocation","tool":"whoami","client_subject":"...","client_id":"...","scopes":["inventory:read"],"outcome":"ok","duration_ms":1.2}
```

Tokens, passwords, and free-text PII are never logged.

## Keycloak / environment notes

1. The realm import creates:
   - `nexova-mcp-playground` — public PKCE client with all scopes.
   - `nexova-mcp-readonly` — public PKCE client with `inventory:read` only
     (use it to verify the 403 path).
   - `nexova-agent` — confidential client-credentials client (secret
     `change-me-agent-secret`) for the LangGraph agent.
2. If an MCP client receives `421 Misdirected Request`, its `Host` header is not allowed by FastMCP's DNS-rebinding guard. Add it to `MCP_ALLOWED_HOSTS` (and its browser origin to `MCP_ALLOWED_ORIGINS`). The resource URL's host is added automatically.
3. The audience mapper sets a stable `aud` of `nexova-mcp`, and
   `MCP_AUTH_AUDIENCE` defaults to it, so the same realm/token works on localhost
   and Codespaces. `MCP_RESOURCE_URL` is the public MCP endpoint advertised in the
   metadata; set it to the forwarded URL for Playground. The OIDC issuer (`iss`)
   must match the URL clients use; set Keycloak `KC_HOSTNAME` and
   `MCP_AUTH_ISSUER` to the same public Keycloak URL.
4. `redirectUris: ["*"]` is a development convenience. Restrict it to the MCP
   client's callback URL for non-dev use.
5. MCP Playground may either ask for a client id/secret or attempt Dynamic
   Client Registration. If it uses DCR, enable Keycloak's anonymous client
   registration policy; otherwise use the pre-registered
   `nexova-mcp-playground` client and request the tool scopes explicitly (the
   metadata advertises `scopes_supported`).
6. The MCP server calls the Incidents API and the inventory API with a service
   account (`MCP_SERVICE_EMAIL` / `MCP_SERVICE_PASSWORD`, or a static
   `MCP_SERVICE_TOKEN`). The manager's API is mounted on the Inventory API
   (8001), but `/auth/login` is served by the Supply Directory API (8000), so
   `MCP_SERVICE_LOGIN_URL` is separate. Inventory reads require the same
   application JWT, and both clients share one cached service token.

## Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `MCP_RESOURCE_URL` | `http://localhost:8100/mcp` | Resource identifier (`aud`), metadata path |
| `MCP_AUTH_ISSUER` | `http://localhost:8090/realms/nexova` | OIDC issuer |
| `MCP_AUTH_AUDIENCE` | `nexova-mcp` | Expected `aud` claim |
| `MCP_SCOPES_SUPPORTED` | all three scopes | Advertised scopes |
| `MCP_INVENTORY_API_URL` | `http://localhost:8001` | Inventory API base URL |
| `MCP_INCIDENTS_API_URL` | `http://localhost:8001` | Incidents API base URL |
| `MCP_SERVICE_LOGIN_URL` | `http://localhost:8000/auth/login` | App login endpoint (Supply Directory API; shares `JWT_SECRET_KEY` with incidents) |
| `MCP_SERVICE_EMAIL` / `MCP_SERVICE_PASSWORD` | — | Service login for the Incidents and inventory APIs |
| `MCP_SERVICE_TOKEN` | — | Static app JWT override for both APIs |
| `MCP_TOOL_TIMEOUT_SECONDS` | `5.0` | Downstream call deadline |
| `MCP_DISCOVERY_ATTEMPTS` | `10` | OIDC discovery retries at startup |
| `MCP_DISCOVERY_DELAY_SECONDS` | `2.0` | Delay between discovery retries |
| `MCP_ENABLE_DNS_REBINDING_PROTECTION` | `true` | FastMCP Host/Origin guard |
| `MCP_ALLOWED_HOSTS` | container/local/public host | Extra allowed `Host` values |
| `MCP_ALLOWED_ORIGINS` | Playground + localhost | Extra allowed browser origins |
| `MCP_LOG_LEVEL` | `INFO` | Log level |

## Tests

```bash
uv run pytest
```

The suite is hermetic: it injects a fake token verifier and a fake OIDC server
configuration, so no Keycloak, network, or database is required.
