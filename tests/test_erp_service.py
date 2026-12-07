"""Behavioral tests for the VendorGate Mock ERP & Compliance HTTP service."""

from __future__ import annotations

import pytest

from vendorgate.erp_service import create_app


@pytest.fixture()
def client():
    app = create_app(delay_seconds=0.0)
    app.config["TESTING"] = True
    with app.test_client() as test_client:
        yield test_client


def test_health_and_seeded_vendor_profiles(client):
    health = client.get("/health")
    assert health.status_code == 200
    health_data = health.get_json()
    assert health_data["status"] == "ok"
    assert health_data["service"] == "vendorgate-erp"
    assert health_data["chaos_mode"] is False

    # Standard compliant vendor: acme-cloud
    acme_comp = client.get("/vendors/acme-cloud/compliance")
    assert acme_comp.status_code == 200
    acme_comp_data = acme_comp.get_json()
    assert acme_comp_data["vendor_id"] == "acme-cloud"
    assert acme_comp_data["sanctioned"] is False
    assert acme_comp_data["approved_for_onboarding"] is True

    acme_contract = client.get("/vendors/acme-cloud/contract")
    assert acme_contract.status_code == 200
    acme_contract_data = acme_contract.get_json()
    assert acme_contract_data["requires_legal_review"] is False
    assert acme_contract_data["non_standard_clauses"] == []
    assert len(acme_contract_data["legal_playbook"]) >= 3

    # Prohibited/sanctioned vendor: shadow-data
    shadow_comp = client.get("/vendors/shadow-data/compliance")
    assert shadow_comp.status_code == 200
    shadow_comp_data = shadow_comp.get_json()
    assert shadow_comp_data["vendor_id"] == "shadow-data"
    assert shadow_comp_data["sanctioned"] is True
    assert shadow_comp_data["approved_for_onboarding"] is False

    shadow_contract = client.get("/vendors/shadow-data/contract")
    assert shadow_contract.status_code == 200
    assert shadow_contract.get_json()["vendor_id"] == "shadow-data"

    # Non-standard liability clause vendor: hyperion-ai
    hyperion_comp = client.get("/vendors/hyperion-ai/compliance")
    assert hyperion_comp.status_code == 200
    assert hyperion_comp.get_json()["sanctioned"] is False

    hyperion_contract = client.get("/vendors/hyperion-ai/contract")
    assert hyperion_contract.status_code == 200
    hyperion_contract_data = hyperion_contract.get_json()
    assert hyperion_contract_data["requires_legal_review"] is True
    assert len(hyperion_contract_data["non_standard_clauses"]) >= 1

    # Unknown vendor returns 404
    assert client.get("/vendors/unknown-corp/compliance").status_code == 404
    assert client.get("/vendors/unknown-corp/contract").status_code == 404


def test_provision_accumulates_audit_ledger_and_reset_clears_state(client):
    first = client.post("/vendors/acme-cloud/provision", json={"requested_by": "agent-run-1"})
    assert first.status_code in (200, 201)
    first_data = first.get_json()
    assert first_data["vendor_id"] == "acme-cloud"
    assert first_data["po_amount_usd"] == 48000
    assert first_data["provision_count"] == 1
    assert first_data["duplicate_warning"] is False
    assert first_data["po_number"].startswith("PO-")

    second = client.post("/vendors/acme-cloud/provision", json={"requested_by": "agent-run-2"})
    assert second.status_code in (200, 201)
    second_data = second.get_json()
    assert second_data["provision_count"] == 2
    assert second_data["total_budget_reserved_usd"] == 96000
    assert second_data["duplicate_warning"] is True
    assert second_data["po_number"] != first_data["po_number"]

    audit = client.get("/audit")
    assert audit.status_code == 200
    audit_data = audit.get_json()
    assert audit_data["total_provisions"] == 2
    assert audit_data["total_budget_reserved_usd"] == 96000
    acme_audit = audit_data["vendors"]["acme-cloud"]
    assert acme_audit["provision_count"] == 2
    assert acme_audit["total_budget_reserved_usd"] == 96000
    assert len(acme_audit["po_numbers"]) == 2
    assert len(audit_data["events"]) == 2

    # Unknown vendor returns 404
    assert client.post("/vendors/unknown-corp/provision", json={}).status_code == 404

    # Reset clears audit state cleanly
    reset = client.post("/audit/reset")
    assert reset.status_code == 200
    assert reset.get_json()["status"] == "reset"

    after_reset = client.get("/audit").get_json()
    assert after_reset["total_provisions"] == 0
    assert after_reset["total_budget_reserved_usd"] == 0
    assert after_reset["vendors"] == {}
    assert after_reset["events"] == []


def test_erp_sync_chaos_and_prohibited_vendor_semantics(client):
    # Chaos starts off
    assert client.get("/chaos").get_json()["chaos_mode"] is False

    # Compliant vendor succeeds with 200 when chaos is off
    ok_resp = client.post(
        "/erp/sync",
        json={"vendor_id": "acme-cloud", "po_number": "PO-ACME-CLOUD-0001"},
    )
    assert ok_resp.status_code == 200
    assert ok_resp.get_json()["status"] == "synced"

    # Prohibited vendor returns 403 when chaos is off
    denied_off = client.post(
        "/erp/sync",
        json={"vendor_id": "shadow-data", "po_number": "PO-SHADOW-DATA-0001"},
    )
    assert denied_off.status_code == 403
    assert denied_off.get_json()["code"] == "PROHIBITED_VENDOR"
    assert denied_off.get_json()["retryable"] is False

    # Enable chaos mode
    on_resp = client.post("/chaos/on")
    assert on_resp.status_code == 200
    assert on_resp.get_json()["chaos_mode"] is True
    assert client.get("/chaos").get_json()["chaos_mode"] is True

    # Compliant vendor fails with 503 when chaos is on
    outage_resp = client.post(
        "/erp/sync",
        json={"vendor_id": "acme-cloud", "po_number": "PO-ACME-CLOUD-0001"},
    )
    assert outage_resp.status_code == 503
    assert outage_resp.get_json()["retryable"] is True

    # Prohibited vendor STILL returns 403 even when chaos is on
    denied_on = client.post(
        "/erp/sync",
        json={"vendor_id": "shadow-data", "po_number": "PO-SHADOW-DATA-0001"},
    )
    assert denied_on.status_code == 403
    assert denied_on.get_json()["code"] == "PROHIBITED_VENDOR"

    # Disable chaos mode -> compliant vendor recovers with 200
    off_resp = client.post("/chaos/off")
    assert off_resp.status_code == 200
    assert off_resp.get_json()["chaos_mode"] is False

    recovered = client.post(
        "/erp/sync",
        json={"vendor_id": "acme-cloud", "po_number": "PO-ACME-CLOUD-0001"},
    )
    assert recovered.status_code == 200

    # Validation edge cases
    assert client.post("/erp/sync", json={}).status_code == 400
    assert client.post("/erp/sync", json={"vendor_id": "unknown-corp"}).status_code == 404

    # Audit reflects sync attempts
    audit = client.get("/audit").get_json()
    assert audit["vendors"]["acme-cloud"]["erp_sync_attempts"] == 3
    assert audit["vendors"]["acme-cloud"]["erp_sync_successes"] == 2
    assert audit["vendors"]["acme-cloud"]["erp_sync_failures"] == 1
    assert audit["vendors"]["shadow-data"]["erp_sync_attempts"] == 2
    assert audit["vendors"]["shadow-data"]["erp_sync_failures"] == 2


@pytest.mark.parametrize(
    "invalid_amount",
    [None, "not-a-number", True, False, ["48000"], {"amount": 48000}],
)
def test_provision_rejects_invalid_po_amount_with_400(client, invalid_amount):
    resp = client.post(
        "/vendors/acme-cloud/provision",
        json={"po_amount_usd": invalid_amount},
    )
    assert resp.status_code == 400
    data = resp.get_json()
    assert data["error"] == "INVALID_PO_AMOUNT"
    assert "po_amount_usd" in data["message"]

    audit = client.get("/audit").get_json()
    assert audit["total_provisions"] == 0


