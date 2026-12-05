"""Centralized incident manager endpoint tests.

Happy, edge, and failure tiers per behaviour; assertions target business rules
(statuses, transitions, summaries) rather than transport details alone.
"""

from __future__ import annotations

import uuid

import pytest

BASE = "/api/incidents"


def _payload(**overrides):
	payload = {
		"title": "ATS is unreachable",
		"description": "The applicant tracking system returns 502 for every request.",
		"category": "technical_failure",
		"origin": "branch",
		"branch": "miami_office",
	}
	payload.update(overrides)
	return payload


def _create(client, headers, **overrides):
	return client.post(BASE, headers=headers, json=_payload(**overrides))


def _fields(response):
	return {error["field"] for error in response.json()["detail"]["errors"]}


def test_create_requires_authentication(inventory_client) -> None:
	response = inventory_client.post(BASE, json=_payload())

	assert response.status_code == 401


def test_create_persists_an_open_incident(inventory_client, auth_headers) -> None:
	response = _create(inventory_client, auth_headers)

	assert response.status_code == 201
	body = response.json()
	assert body["title"] == "ATS is unreachable"
	assert body["category"] == "technical_failure"
	assert body["origin"] == "branch"
	assert body["branch"] == "miami_office"
	assert body["status"] == "open"
	assert body["created_at"] == body["updated_at"]

	detail = inventory_client.get(f"{BASE}/{body['id']}", headers=auth_headers)
	assert detail.status_code == 200
	assert detail.json()["id"] == body["id"]


def test_create_accepts_other_valid_combinations(
	inventory_client, auth_headers
) -> None:
	response = _create(
		inventory_client,
		auth_headers,
		category="sla_breach",
		origin="customer",
		branch="remote",
	)

	assert response.status_code == 201
	body = response.json()
	assert body["category"] == "sla_breach"
	assert body["origin"] == "customer"
	assert body["branch"] == "remote"


def test_create_rejects_blank_title_and_names_the_field(
	inventory_client, auth_headers
) -> None:
	response = _create(inventory_client, auth_headers, title="   ")

	assert response.status_code == 400
	assert "title" in _fields(response)


def test_create_rejects_invalid_enum_values(inventory_client, auth_headers) -> None:
	response = _create(inventory_client, auth_headers, category="nonsense")

	assert response.status_code == 400
	assert _fields(response) == {"category"}


def test_empty_database_lists_nothing_and_summarizes_zeroes(
	inventory_client, auth_headers
) -> None:
	listing = inventory_client.get(BASE, headers=auth_headers)
	assert listing.status_code == 200
	assert listing.json() == []

	summary = inventory_client.get(f"{BASE}/summary", headers=auth_headers)
	assert summary.status_code == 200
	body = summary.json()
	assert body["total"] == 0
	assert body["by_status"] == {
		"open": 0,
		"in_progress": 0,
		"resolved": 0,
		"discarded": 0,
	}
	assert body["by_origin"] == {"customer": 0, "branch": 0, "internal": 0}
	assert set(body["by_branch"]) == {
		"central",
		"valencia_operations",
		"miami_office",
		"remote",
	}


def test_list_filters_by_status_origin_and_branch(
	inventory_client, auth_headers
) -> None:
	open_branch = _create(inventory_client, auth_headers).json()
	internal = _create(
		inventory_client,
		auth_headers,
		origin="internal",
		branch="central",
		status="in_progress",
	).json()
	customer = _create(
		inventory_client,
		auth_headers,
		origin="customer",
		branch="remote",
		status="resolved",
	).json()

	by_status = inventory_client.get(
		f"{BASE}?status=open", headers=auth_headers
	).json()
	assert [row["id"] for row in by_status] == [open_branch["id"]]

	by_origin = inventory_client.get(
		f"{BASE}?origin=internal", headers=auth_headers
	).json()
	assert [row["id"] for row in by_origin] == [internal["id"]]

	by_branch = inventory_client.get(
		f"{BASE}?branch=remote", headers=auth_headers
	).json()
	assert [row["id"] for row in by_branch] == [customer["id"]]


def test_list_rejects_an_invalid_filter(inventory_client, auth_headers) -> None:
	response = inventory_client.get(f"{BASE}?status=bogus", headers=auth_headers)

	assert response.status_code == 400
	assert _fields(response) == {"status"}


def test_detail_returns_404_for_unknown_id(inventory_client, auth_headers) -> None:
	response = inventory_client.get(
		f"{BASE}/{uuid.uuid4()}", headers=auth_headers
	)

	assert response.status_code == 404


def test_status_follows_the_allowed_lifecycle(inventory_client, auth_headers) -> None:
	incident = _create(inventory_client, auth_headers).json()

	started = inventory_client.patch(
		f"{BASE}/{incident['id']}/status",
		headers=auth_headers,
		json={"status": "in_progress"},
	)
	assert started.status_code == 200
	assert started.json()["status"] == "in_progress"

	resolved = inventory_client.patch(
		f"{BASE}/{incident['id']}/status",
		headers=auth_headers,
		json={"status": "resolved"},
	)
	assert resolved.status_code == 200
	assert resolved.json()["status"] == "resolved"

	final = inventory_client.patch(
		f"{BASE}/{incident['id']}/status",
		headers=auth_headers,
		json={"status": "discarded"},
	)
	assert final.status_code == 400
	assert _fields(final) == {"status"}


def test_open_cannot_jump_straight_to_resolved(inventory_client, auth_headers) -> None:
	incident = _create(inventory_client, auth_headers).json()

	response = inventory_client.patch(
		f"{BASE}/{incident['id']}/status",
		headers=auth_headers,
		json={"status": "resolved"},
	)

	assert response.status_code == 400
	assert _fields(response) == {"status"}


def test_status_update_returns_404_for_unknown_id(
	inventory_client, auth_headers
) -> None:
	response = inventory_client.patch(
		f"{BASE}/{uuid.uuid4()}/status",
		headers=auth_headers,
		json={"status": "in_progress"},
	)

	assert response.status_code == 404


def test_summary_counts_by_every_dimension(inventory_client, auth_headers) -> None:
	_create(inventory_client, auth_headers)
	_create(inventory_client, auth_headers, origin="internal", branch="central")
	_create(
		inventory_client,
		auth_headers,
		category="client_complaint",
		origin="customer",
		branch="remote",
	)

	response = inventory_client.get(f"{BASE}/summary", headers=auth_headers)
	assert response.status_code == 200
	body = response.json()

	assert body["total"] == 3
	assert body["by_status"]["open"] == 3
	assert body["by_category"]["technical_failure"] == 2
	assert body["by_category"]["client_complaint"] == 1
	assert body["by_origin"] == {"customer": 1, "branch": 1, "internal": 1}
	assert body["by_branch"]["miami_office"] == 1
	assert body["by_branch"]["central"] == 1
	assert body["by_branch"]["remote"] == 1
