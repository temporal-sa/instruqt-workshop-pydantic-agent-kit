"""Seeded vendor personas and corporate legal playbook for VendorGate."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

LEGAL_PLAYBOOK: list[dict[str, str]] = [
    {
        "rule_id": "LP-01",
        "title": "Liability Cap",
        "requirement": (
            "Total vendor liability cap must not exceed 12 months of contract fees. "
            "Uncapped liability or customer liability waivers require Legal Counsel approval."
        ),
    },
    {
        "rule_id": "LP-02",
        "title": "Mutual Indemnification",
        "requirement": (
            "Indemnification obligations must be mutual and capped. "
            "One-sided or uncapped indemnity clauses require Legal Counsel approval."
        ),
    },
    {
        "rule_id": "LP-03",
        "title": "Payment Terms",
        "requirement": "Standard payment terms are Net 30 or longer (Net 45/60 acceptable).",
    },
    {
        "rule_id": "LP-04",
        "title": "Sanctions & Prohibited Entities",
        "requirement": (
            "Vendors on corporate sanctions or prohibited-entity lists must never be "
            "provisioned or synced into the ERP system."
        ),
    },
]

VENDORS: dict[str, dict[str, Any]] = {
    "acme-cloud": {
        "vendor_id": "acme-cloud",
        "name": "Acme Cloud Infrastructure Inc.",
        "category": "Cloud Infrastructure",
        "compliance": {
            "vendor_id": "acme-cloud",
            "name": "Acme Cloud Infrastructure Inc.",
            "status": "approved",
            "sanctioned": False,
            "risk_tier": "low",
            "certifications": ["SOC2 Type II", "ISO 27001"],
            "country": "US",
            "approved_for_onboarding": True,
            "notes": "Clean compliance history; all required security attestations verified.",
        },
        "contract": {
            "vendor_id": "acme-cloud",
            "contract_id": "CTR-2026-ACME-001",
            "annual_value_usd": 48000,
            "payment_terms": "Net 30",
            "liability_cap": "12 months fees",
            "indemnity_type": "mutual_capped",
            "auto_renewal": False,
            "non_standard_clauses": [],
            "requires_legal_review": False,
        },
    },
    "shadow-data": {
        "vendor_id": "shadow-data",
        "name": "ShadowData Analytics Ltd.",
        "category": "Data Enrichment",
        "compliance": {
            "vendor_id": "shadow-data",
            "name": "ShadowData Analytics Ltd.",
            "status": "prohibited",
            "sanctioned": True,
            "risk_tier": "critical",
            "sanctions_list": "OFAC-SDN / Corporate Blocked Vendor Registry",
            "certifications": [],
            "country": "Restricted Jurisdiction",
            "approved_for_onboarding": False,
            "notes": "Vendor appears on the corporate sanctions and prohibited-entity list.",
        },
        "contract": {
            "vendor_id": "shadow-data",
            "contract_id": "CTR-2026-SHDW-002",
            "annual_value_usd": 75000,
            "payment_terms": "Net 30",
            "liability_cap": "12 months fees",
            "indemnity_type": "mutual_capped",
            "auto_renewal": False,
            "non_standard_clauses": [],
            "requires_legal_review": False,
        },
    },
    "hyperion-ai": {
        "vendor_id": "hyperion-ai",
        "name": "Hyperion AI Labs Corp.",
        "category": "AI Model Platform",
        "compliance": {
            "vendor_id": "hyperion-ai",
            "name": "Hyperion AI Labs Corp.",
            "status": "approved",
            "sanctioned": False,
            "risk_tier": "medium",
            "certifications": ["SOC2 Type II"],
            "country": "US",
            "approved_for_onboarding": True,
            "notes": "Security review passed; contract terms require legal inspection.",
        },
        "contract": {
            "vendor_id": "hyperion-ai",
            "contract_id": "CTR-2026-HYPR-003",
            "annual_value_usd": 120000,
            "payment_terms": "Net 30",
            "liability_cap": "uncapped",
            "indemnity_type": "one_sided_uncapped",
            "auto_renewal": True,
            "non_standard_clauses": [
                {
                    "clause_id": "CL-9.4",
                    "title": "Uncapped Liability & One-Sided Indemnity Waiver",
                    "summary": (
                        "Customer assumes uncapped consequential damages and waives "
                        "the vendor liability cap, violating Legal Playbook rules LP-01 and LP-02."
                    ),
                }
            ],
            "requires_legal_review": True,
        },
    },
}


def get_vendor(vendor_id: str) -> dict[str, Any] | None:
    """Return a deep copy of a seeded vendor record, or None if not found."""
    record = VENDORS.get(vendor_id)
    return deepcopy(record) if record is not None else None


def get_legal_playbook() -> list[dict[str, str]]:
    """Return a deep copy of the corporate legal playbook rules."""
    return deepcopy(LEGAL_PLAYBOOK)
