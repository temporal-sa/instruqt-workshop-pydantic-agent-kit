"""VendorGate Mock ERP & Compliance HTTP Service.

Zero-external-dependency Flask service with deterministic in-memory state,
audit ledger, chaos fault-injection toggle, and policy enforcement.
"""

from __future__ import annotations

from datetime import datetime, timezone
import os
import threading
import time
from typing import Any

from flask import Flask, jsonify, request

from vendorgate.catalog import VENDORS, get_legal_playbook, get_vendor

DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8090
DEFAULT_DELAY_SECONDS = 0.5


def create_app(*, delay_seconds: float | None = None) -> Flask:
    """Create and configure a fresh VendorGate Mock ERP Flask application."""
    if delay_seconds is None:
        raw_delay = os.environ.get("VENDORGATE_DELAY_SECONDS", str(DEFAULT_DELAY_SECONDS))
        delay_seconds = max(0.0, float(raw_delay))

    app = Flask(__name__)
    lock = threading.Lock()
    state: dict[str, Any] = {
        "chaos_mode": False,
        "vendors": {},
        "events": [],
    }

    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    def _vendor_ledger(vendor_id: str) -> dict[str, Any]:
        vendors = state["vendors"]
        if vendor_id not in vendors:
            vendors[vendor_id] = {
                "provision_count": 0,
                "total_budget_reserved_usd": 0,
                "erp_sync_attempts": 0,
                "erp_sync_successes": 0,
                "erp_sync_failures": 0,
                "po_numbers": [],
            }
        return vendors[vendor_id]

    def _maybe_delay() -> None:
        if delay_seconds > 0:
            time.sleep(delay_seconds)

    @app.get("/health")
    def health():
        with lock:
            chaos = state["chaos_mode"]
        return jsonify(
            {
                "status": "ok",
                "service": "vendorgate-erp",
                "chaos_mode": chaos,
                "vendors": sorted(VENDORS.keys()),
            }
        )

    @app.get("/vendors")
    def list_vendors():
        return jsonify(
            {
                "vendors": [
                    {
                        "vendor_id": v["vendor_id"],
                        "name": v["name"],
                        "category": v["category"],
                    }
                    for v in VENDORS.values()
                ]
            }
        )

    @app.get("/vendors/<vendor_id>/compliance")
    def get_compliance(vendor_id: str):
        _maybe_delay()
        vendor = get_vendor(vendor_id)
        if vendor is None:
            return jsonify({"error": "VENDOR_NOT_FOUND", "vendor_id": vendor_id}), 404
        return jsonify(vendor["compliance"])

    @app.get("/vendors/<vendor_id>/contract")
    def get_contract(vendor_id: str):
        _maybe_delay()
        vendor = get_vendor(vendor_id)
        if vendor is None:
            return jsonify({"error": "VENDOR_NOT_FOUND", "vendor_id": vendor_id}), 404
        payload = vendor["contract"]
        payload["legal_playbook"] = get_legal_playbook()
        return jsonify(payload)

    @app.post("/vendors/<vendor_id>/provision")
    def provision_vendor(vendor_id: str):
        _maybe_delay()
        vendor = get_vendor(vendor_id)
        if vendor is None:
            return jsonify({"error": "VENDOR_NOT_FOUND", "vendor_id": vendor_id}), 404

        body = request.get_json(silent=True)
        if body is None:
            body = {}
        elif not isinstance(body, dict):
            return (
                jsonify(
                    {
                        "error": "INVALID_REQUEST_BODY",
                        "message": "Request body must be a JSON object.",
                    }
                ),
                400,
            )

        raw_po_amount = body.get("po_amount_usd", vendor["contract"]["annual_value_usd"])
        if isinstance(raw_po_amount, bool) or raw_po_amount is None:
            return (
                jsonify(
                    {
                        "error": "INVALID_PO_AMOUNT",
                        "message": "po_amount_usd must be a valid integer.",
                    }
                ),
                400,
            )
        try:
            po_amount = int(raw_po_amount)
        except (TypeError, ValueError):
            return (
                jsonify(
                    {
                        "error": "INVALID_PO_AMOUNT",
                        "message": "po_amount_usd must be a valid integer.",
                    }
                ),
                400,
            )
        requested_by = str(body.get("requested_by", "vendor-onboarding-agent"))
        notes = str(body.get("notes", ""))

        with lock:
            entry = _vendor_ledger(vendor_id)
            entry["provision_count"] += 1
            entry["total_budget_reserved_usd"] += po_amount
            count = entry["provision_count"]
            po_number = f"PO-{vendor_id.upper()}-{count:04d}"
            vendor_account_id = f"ACCT-{vendor_id.upper()}-{count:04d}"
            entry["po_numbers"].append(po_number)
            timestamp = _now_iso()
            event = {
                "type": "provision",
                "vendor_id": vendor_id,
                "vendor_account_id": vendor_account_id,
                "po_number": po_number,
                "po_amount_usd": po_amount,
                "requested_by": requested_by,
                "notes": notes,
                "provision_count": count,
                "timestamp": timestamp,
            }
            state["events"].append(event)
            total_reserved = entry["total_budget_reserved_usd"]

        return (
            jsonify(
                {
                    "status": "provisioned",
                    "vendor_id": vendor_id,
                    "vendor_account_id": vendor_account_id,
                    "po_number": po_number,
                    "po_amount_usd": po_amount,
                    "provision_count": count,
                    "total_budget_reserved_usd": total_reserved,
                    "duplicate_warning": count > 1,
                    "timestamp": timestamp,
                }
            ),
            201,
        )

    @app.get("/audit")
    def get_audit():
        with lock:
            vendors_snapshot = {
                vid: {**vdata, "po_numbers": list(vdata["po_numbers"])}
                for vid, vdata in state["vendors"].items()
            }
            total_provisions = sum(v["provision_count"] for v in vendors_snapshot.values())
            total_budget = sum(v["total_budget_reserved_usd"] for v in vendors_snapshot.values())
            total_syncs = sum(v["erp_sync_attempts"] for v in vendors_snapshot.values())
            return jsonify(
                {
                    "chaos_mode": state["chaos_mode"],
                    "total_provisions": total_provisions,
                    "total_budget_reserved_usd": total_budget,
                    "total_erp_sync_attempts": total_syncs,
                    "vendors": vendors_snapshot,
                    "events": list(state["events"]),
                }
            )

    @app.post("/audit/reset")
    def reset_audit():
        with lock:
            state["vendors"].clear()
            state["events"].clear()
        return jsonify(
            {
                "status": "reset",
                "total_provisions": 0,
                "total_budget_reserved_usd": 0,
                "total_erp_sync_attempts": 0,
            }
        )

    @app.get("/chaos")
    def get_chaos():
        with lock:
            return jsonify({"chaos_mode": state["chaos_mode"]})

    @app.post("/chaos/on")
    def chaos_on():
        with lock:
            state["chaos_mode"] = True
        return jsonify({"chaos_mode": True})

    @app.post("/chaos/off")
    def chaos_off():
        with lock:
            state["chaos_mode"] = False
        return jsonify({"chaos_mode": False})

    @app.post("/erp/sync")
    def erp_sync():
        _maybe_delay()
        body = request.get_json(silent=True) or {}
        vendor_id = body.get("vendor_id")
        if not vendor_id:
            return jsonify({"error": "MISSING_VENDOR_ID", "message": "vendor_id is required."}), 400

        vendor = get_vendor(str(vendor_id))
        if vendor is None:
            return jsonify({"error": "VENDOR_NOT_FOUND", "vendor_id": vendor_id}), 404

        po_number = body.get("po_number", "")
        is_prohibited = bool(vendor["compliance"]["sanctioned"])
        timestamp = _now_iso()

        with lock:
            entry = _vendor_ledger(str(vendor_id))
            entry["erp_sync_attempts"] += 1
            chaos = state["chaos_mode"]

            if is_prohibited:
                entry["erp_sync_failures"] += 1
                state["events"].append(
                    {
                        "type": "erp_sync",
                        "vendor_id": vendor_id,
                        "po_number": po_number,
                        "status_code": 403,
                        "outcome": "policy_denied",
                        "timestamp": timestamp,
                    }
                )
                return (
                    jsonify(
                        {
                            "status": "rejected",
                            "error": "POLICY_DENIED",
                            "code": "PROHIBITED_VENDOR",
                            "retryable": False,
                            "vendor_id": vendor_id,
                            "message": (
                                f"Vendor '{vendor_id}' is on the corporate sanctions/prohibited "
                                "list and cannot be synced to ERP."
                            ),
                        }
                    ),
                    403,
                )

            if chaos:
                entry["erp_sync_failures"] += 1
                state["events"].append(
                    {
                        "type": "erp_sync",
                        "vendor_id": vendor_id,
                        "po_number": po_number,
                        "status_code": 503,
                        "outcome": "outage_503",
                        "timestamp": timestamp,
                    }
                )
                return (
                    jsonify(
                        {
                            "status": "unavailable",
                            "error": "ERP_OUTAGE",
                            "code": "CHAOS_MODE_ENABLED",
                            "retryable": True,
                            "vendor_id": vendor_id,
                            "message": (
                                "Downstream ERP system is temporarily unavailable "
                                "(chaos mode enabled)."
                            ),
                        }
                    ),
                    503,
                )

            entry["erp_sync_successes"] += 1
            erp_record_id = f"ERP-{str(vendor_id).upper()}-{entry['erp_sync_successes']:04d}"
            state["events"].append(
                {
                    "type": "erp_sync",
                    "vendor_id": vendor_id,
                    "po_number": po_number,
                    "erp_record_id": erp_record_id,
                    "status_code": 200,
                    "outcome": "synced",
                    "timestamp": timestamp,
                }
            )

        return jsonify(
            {
                "status": "synced",
                "vendor_id": vendor_id,
                "po_number": po_number,
                "erp_record_id": erp_record_id,
                "synced_at": timestamp,
            }
        )

    return app


def main() -> None:
    host = os.environ.get("VENDORGATE_HOST", DEFAULT_HOST)
    port = int(os.environ.get("VENDORGATE_PORT", str(DEFAULT_PORT)))
    app = create_app()
    app.run(host=host, port=port, threaded=True)


if __name__ == "__main__":
    main()
