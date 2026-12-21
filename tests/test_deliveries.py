from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, OperationalError

from app.db import engine, session_scope
from app.main import app

PATH = "/api/v1/deliveries"


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def headers(role):
    return {"X-Role": role, "X-Actor": "Test User"}


@pytest.fixture
def delivery(client):
    response = client.post(PATH, headers=headers("supplier"), json={
        "supplier": "Example Supplier", "sku": str(uuid4()), "warehouse": "Central",
        "waybill": "WB-12", "expected_date": "2027-01-15", "expected_quantity": 20,
    })
    assert response.status_code == 201, response.text
    return response.json()


def action(client, delivery, code, role, **data):
    return client.post(f"{PATH}/{delivery['id']}/actions/{code}", headers=headers(role), json=data)


def start_inspection(client, delivery):
    assert action(client, delivery, "submit", "supplier").status_code == 200
    assert action(client, delivery, "start_inspection", "warehouse").status_code == 200


def test_create_and_history(client, delivery):
    assert delivery["status"] == "draft"
    assert delivery["number"].startswith("IN-")
    history = client.get(f"{PATH}/{delivery['id']}/history").json()
    assert len(history) == 1
    assert history[0]["action"] == "create"
    assert history[0]["from_status"] is None
    assert history[0]["to_status"] == "draft"


def test_rework_and_resubmit(client, delivery):
    assert action(client, delivery, "submit", "supplier").json()["status"] == "review"
    assert action(client, delivery, "request_changes", "warehouse").json()["status"] == "draft"
    response = action(client, delivery, "submit", "supplier", expected_quantity=21)
    assert response.json()["expected_quantity"] == 21
    assert response.json()["status"] == "review"


def test_wrong_state_and_role(client, delivery):
    wrong_state = action(client, delivery, "post_receipt", "accounting")
    assert wrong_state.status_code == 409
    assert wrong_state.json()["error"] == "invalid_action"
    assert action(client, delivery, "submit", "warehouse").status_code == 403
    assert len(client.get(f"{PATH}/{delivery['id']}/history").json()) == 1


@pytest.mark.parametrize("quantity_first", [True, False])
def test_parallel_results_and_receipt(client, delivery, quantity_first):
    start_inspection(client, delivery)
    checks = [
        ("record_quantity", "warehouse", {"actual_quantity": 20}),
        ("record_quality", "quality", {"quality_result": "pass"}),
    ]
    if not quantity_first:
        checks.reverse()
    for code, role, data in checks:
        assert action(client, delivery, "accept", "system").status_code == 422
        assert action(client, delivery, code, role, **data).json()["status"] == "inspection"
        assert action(client, delivery, code, role, **data).status_code == 422
    assert action(client, delivery, "reject", "system").status_code == 422
    assert action(client, delivery, "accept", "system").json()["status"] == "accepted"
    completed = action(client, delivery, "post_receipt", "accounting", accounting_reference="INV-8")
    assert completed.json()["status"] == "received"
    assert action(client, delivery, "cancel", "supplier").status_code == 409


@pytest.mark.parametrize(("quantity", "quality"), [(19, "pass"), (20, "fail")])
def test_failed_inspection(client, delivery, quantity, quality):
    start_inspection(client, delivery)
    action(client, delivery, "record_quantity", "warehouse", actual_quantity=quantity)
    action(client, delivery, "record_quality", "quality", quality_result=quality)
    assert action(client, delivery, "accept", "system").status_code == 422
    assert action(client, delivery, "reject", "system").json()["status"] == "rejected"


@pytest.mark.parametrize(("code", "role", "submit"), [
    ("expire", "system", False), ("cancel", "supplier", False), ("cancel", "supplier", True),
])
def test_cancellation(client, delivery, code, role, submit):
    if submit:
        action(client, delivery, "submit", "supplier")
    assert action(client, delivery, code, role).json()["status"] == "cancelled"


def test_list_actions_and_validation(client, delivery):
    assert client.get(f"{PATH}/{delivery['id']}/actions", headers=headers("supplier")).json() == {
        "actions": ["submit", "cancel"],
    }
    filters = [
        ("status", "draft"), ("status", "review"), ("sku", delivery["sku"]), ("limit", 1),
    ]
    response = client.get(PATH, params=filters)
    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert len(response.json()["items"]) == 1
    assert client.get(f"{PATH}/{uuid4()}").status_code == 404
    invalid = client.get(PATH, params={"limit": 101})
    assert invalid.status_code == 422
    assert set(invalid.json()) == {"error", "detail"}


def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "db": "ok"}


def test_health_without_database(client):
    def unavailable():
        raise OperationalError("SELECT 1", {}, Exception("db offline"))

    app.dependency_overrides[session_scope] = unavailable
    try:
        response = client.get("/health")
        assert response.status_code == 503
        assert response.json()["error"] == "database_unavailable"
    finally:
        del app.dependency_overrides[session_scope]


def test_history_is_append_only(delivery):
    if engine.dialect.name != "postgresql":
        pytest.skip("Trigger is defined on PostgreSQL")
    with pytest.raises(DBAPIError, match="append-only"):
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM delivery_history WHERE delivery_id = :id"),
                         {"id": delivery["id"]})
