"""Endpoint tests for user management (``/users``).

Registration (``POST /users``) is covered by ``test_register.py``; these tests
focus on the backoffice management endpoints — listing, reading, updating, and
deleting users — and the ownership/admin authorization rules behind them.
"""

from services.Supply_directory_API.auth.services import get_user_by_id
from services.Supply_directory_API.database import get_db


def _me_id(client, headers) -> int:
    return client.get("/auth/me", headers=headers).json()["id"]


def _register(client, email, password="some-password-123"):
    return client.post(
        "/users",
        json={
            "email": email,
            "password": password,
            "invite_code": "test-invite-code",
        },
    )


# --- List -------------------------------------------------------------------


def test_list_users_returns_registered_users(client, registered_user, auth_headers):
    user_id = _me_id(client, auth_headers)
    response = client.get("/users", headers=auth_headers)
    assert response.status_code == 200

    body = response.json()
    assert user_id in [item["id"] for item in body]
    # The list projection is slim: no email and no internal uuid leak.
    for item in body:
        assert set(item) == {"id", "role", "is_active"}


def test_list_users_requires_authentication(client):
    assert client.get("/users").status_code == 401


# --- Get by id --------------------------------------------------------------


def test_get_user_returns_own_record(client, registered_user, auth_headers):
    user_id = _me_id(client, auth_headers)
    response = client.get(f"/users/{user_id}", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["email"] == registered_user["email"]


def test_get_user_allows_admin_for_any_record(client, admin_headers, auth_headers):
    user_id = _me_id(client, auth_headers)
    response = client.get(f"/users/{user_id}", headers=admin_headers)
    assert response.status_code == 200


def test_get_user_rejects_non_owner_non_admin(client, auth_headers):
    other = _register(client, "other@nexova.com")
    other_id = other.json()["id"]
    assert client.get(f"/users/{other_id}", headers=auth_headers).status_code == 403


def test_get_user_unknown_id_returns_404(client, admin_headers):
    # An admin passes the ownership check, so the unknown id surfaces as 404.
    assert client.get("/users/9999", headers=admin_headers).status_code == 404


# --- Update -----------------------------------------------------------------


def test_update_user_changes_own_email(client, auth_headers):
    user_id = _me_id(client, auth_headers)
    response = client.put(
        f"/users/{user_id}", headers=auth_headers, json={"email": "renamed@nexova.com"}
    )
    assert response.status_code == 200
    assert response.json()["email"] == "renamed@nexova.com"


def test_update_user_rejects_taken_email(client, auth_headers):
    _register(client, "taken@nexova.com")
    user_id = _me_id(client, auth_headers)
    response = client.put(
        f"/users/{user_id}", headers=auth_headers, json={"email": "taken@nexova.com"}
    )
    assert response.status_code == 409


def test_update_user_rejects_non_owner(client, auth_headers):
    other = _register(client, "other@nexova.com")
    other_id = other.json()["id"]
    response = client.put(
        f"/users/{other_id}", headers=auth_headers, json={"email": "x@nexova.com"}
    )
    assert response.status_code == 403


def test_update_role_requires_admin(client, auth_headers):
    # A regular user cannot promote themselves.
    user_id = _me_id(client, auth_headers)
    response = client.put(f"/users/{user_id}", headers=auth_headers, json={"role": "admin"})
    assert response.status_code == 403


def test_admin_can_update_role(client, auth_headers, admin_headers):
    other_id = _me_id(client, auth_headers)
    response = client.put(f"/users/{other_id}", headers=admin_headers, json={"role": "manager"})
    assert response.status_code == 200
    assert response.json()["role"] == "manager"


# --- Delete -----------------------------------------------------------------


def test_delete_user_removes_own_record(client, auth_headers):
    user_id = _me_id(client, auth_headers)
    assert client.delete(f"/users/{user_id}", headers=auth_headers).status_code == 200

    with get_db() as db:
        assert get_user_by_id(db, user_id) is None


def test_delete_user_rejects_non_owner(client, auth_headers):
    other = _register(client, "other@nexova.com")
    other_id = other.json()["id"]
    assert client.delete(f"/users/{other_id}", headers=auth_headers).status_code == 403


def test_delete_user_unknown_id_returns_404(client, admin_headers):
    assert client.delete("/users/9999", headers=admin_headers).status_code == 404


# --- Part 3 approval access -------------------------------------------------


def test_approval_access_requires_admin(client, auth_headers):
    assert client.get("/users/approval-access", headers=auth_headers).status_code == 403
    user_id = _me_id(client, auth_headers)
    assert (
        client.put(
            f"/users/{user_id}/approval-access",
            headers=auth_headers,
            json={"department_ids": ["seleccion"], "is_arbiter": False},
        ).status_code
        == 403
    )


def test_admin_assigns_departments_and_arbiter_and_me_reflects_it(
    client, admin_headers
):
    admin_id = _me_id(client, admin_headers)
    response = client.put(
        f"/users/{admin_id}/approval-access",
        headers=admin_headers,
        json={"department_ids": ["seleccion", "soporte"], "is_arbiter": True},
    )
    assert response.status_code == 200
    assert response.json()["department_ids"] == ["seleccion", "soporte"]
    assert response.json()["is_arbiter"] is True

    me = client.get("/auth/me", headers=admin_headers).json()
    assert me["department_ids"] == ["seleccion", "soporte"]
    assert me["is_arbiter"] is True

    listed = client.get("/users/approval-access", headers=admin_headers)
    assert listed.status_code == 200
    record = next(item for item in listed.json() if item["id"] == admin_id)
    assert record["department_ids"] == ["seleccion", "soporte"]
    assert record["is_arbiter"] is True


def test_approval_access_validates_department_and_user(client, admin_headers):
    admin_id = _me_id(client, admin_headers)
    bad = client.put(
        f"/users/{admin_id}/approval-access",
        headers=admin_headers,
        json={"department_ids": ["marketing"], "is_arbiter": False},
    )
    assert bad.status_code == 400
    missing = client.put(
        "/users/9999/approval-access",
        headers=admin_headers,
        json={"department_ids": [], "is_arbiter": False},
    )
    assert missing.status_code == 404


def test_approval_access_deduplicates_departments(client, admin_headers):
    admin_id = _me_id(client, admin_headers)
    response = client.put(
        f"/users/{admin_id}/approval-access",
        headers=admin_headers,
        json={"department_ids": ["seleccion", "seleccion"], "is_arbiter": False},
    )
    assert response.status_code == 200
    assert response.json()["department_ids"] == ["seleccion"]
