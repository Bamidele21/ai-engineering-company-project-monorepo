#!/usr/bin/env python3
"""Rotate the ``nexova-agent`` Keycloak client secret from the environment.

The committed realm file deliberately contains only the placeholder
``${env.MCP_AGENT_CLIENT_SECRET}``: a real credential must never live in a
tracked file. Keycloak's realm import does not expand that placeholder, so
this one-shot bootstrap script updates the client through the Admin API after
the realm is imported.

Usage (Compose runs this as the ``keycloak-init`` service):

    KC_BOOTSTRAP_ADMIN_PASSWORD=... \
    MCP_AGENT_CLIENT_SECRET=... \
    python rotate-agent-secret.py

Only status lines and non-secret scope names are printed.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


REALM = "nexova"
CLIENT_ID = "nexova-agent"
DEFAULT_SCOPES = ["incidents:read", "inventory:read"]


def _required(name: str) -> str:
    value = (os.getenv(name) or "").strip()
    if not value:
        raise SystemExit(f"{name} must be set")
    return value


def _http(
    url: str,
    *,
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    method: str | None = None,
) -> tuple[int, bytes]:
    request = urllib.request.Request(
        url, data=data, headers=headers or {}, method=method
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def _admin_token(base_url: str, username: str, password: str) -> str:
    body = urllib.parse.urlencode(
        {
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": username,
            "password": password,
        }
    ).encode()
    status, payload = _http(
        f"{base_url}/realms/master/protocol/openid-connect/token",
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    if status != 200:
        raise RuntimeError(f"admin token request failed with HTTP {status}")
    return json.loads(payload)["access_token"]


def _wait_for_keycloak(
    base_url: str, username: str, password: str, attempts: int = 30
) -> str:
    last_error: Exception | None = None
    for _ in range(attempts):
        try:
            return _admin_token(base_url, username, password)
        except Exception as error:  # noqa: BLE001 - retried while Keycloak boots
            last_error = error
            time.sleep(2)
    raise RuntimeError(f"Keycloak did not become ready: {last_error}")


def _client_credentials_token(
    base_url: str, secret: str, scopes: list[str]
) -> dict:
    body = urllib.parse.urlencode(
        {
            "grant_type": "client_credentials",
            "client_id": CLIENT_ID,
            "client_secret": secret,
            "scope": " ".join(scopes),
        }
    ).encode()
    status, payload = _http(
        f"{base_url}/realms/{REALM}/protocol/openid-connect/token",
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    if status != 200:
        raise RuntimeError(f"client-credentials verification failed with HTTP {status}")
    token = json.loads(payload)["access_token"]
    claims = token.split(".")[1]
    claims += "=" * (-len(claims) % 4)
    return json.loads(base64.urlsafe_b64decode(claims))


def main() -> int:
    base_url = (os.getenv("KEYCLOAK_URL") or "http://keycloak:8080").rstrip("/")
    admin_user = (os.getenv("KC_BOOTSTRAP_ADMIN_USERNAME") or "admin").strip()
    admin_password = _required("KC_BOOTSTRAP_ADMIN_PASSWORD")
    agent_secret = _required("MCP_AGENT_CLIENT_SECRET")

    admin_token = _wait_for_keycloak(base_url, admin_user, admin_password)
    auth = {"Authorization": f"Bearer {admin_token}"}

    status, payload = _http(
        f"{base_url}/admin/realms/{REALM}/clients?clientId={CLIENT_ID}",
        headers=auth,
    )
    if status != 200:
        raise RuntimeError(f"client lookup failed with HTTP {status}")
    clients = json.loads(payload)
    if not clients:
        raise RuntimeError(f"client {CLIENT_ID!r} not found")

    client = clients[0]
    client["secret"] = agent_secret
    client["defaultClientScopes"] = list(DEFAULT_SCOPES)
    status, payload = _http(
        f"{base_url}/admin/realms/{REALM}/clients/{client['id']}",
        data=json.dumps(client).encode(),
        headers={**auth, "Content-Type": "application/json"},
        method="PUT",
    )
    if status not in (204, 200):
        raise RuntimeError(f"client update failed with HTTP {status}")

    claims = _client_credentials_token(base_url, agent_secret, DEFAULT_SCOPES)
    scopes = str(claims.get("scope", "")).split()
    if "incidents:write" in scopes:
        raise RuntimeError("rotated token still carries incidents:write")
    print(f"nexova-agent secret rotated; granted scopes: {' '.join(sorted(scopes))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
