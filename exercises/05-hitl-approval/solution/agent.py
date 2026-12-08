"""Challenge 05: Durable Agents for Human-in-the-Loop Legal Approval.

Evolves Challenge 04's `agent.py` by reusing the exact same four untouched tool
functions (`check_vendor_compliance`, `review_contract`, `provision_vendor`,
`sync_to_erp`) across two explicit phases:
- `assessment_agent`: read-only compliance & contract review -> `ContractAssessment`
- `provisioning_agent`: side-effecting provisioning & ERP sync -> `OnboardingDecision`

Splitting read-only assessment from side-effecting provisioning lets
`VendorOnboardingWorkflow` enforce a deterministic Temporal approval gate in between.
"""

from __future__ import annotations

from datetime import timedelta
import json
import os
from typing import Any, Literal

import httpx
from pydantic import BaseModel
from pydantic_ai import Agent
from pydantic_ai.durable_exec.temporal import TemporalDurability
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError
from temporalio.workflow import ActivityConfig

from vendorgate import build_model

DEFAULT_ERP_URL = "http://localhost:8090"
ASSESSMENT_AGENT_NAME = "vendor-assessment-agent"
PROVISIONING_AGENT_NAME = "vendor-provisioning-agent"
POLICY_DENIAL_ERROR_TYPE = "PolicyDenialError"

ASSESSMENT_SYSTEM_PROMPT = """You are the VendorGate Corporate Vendor Contracting & Compliance Reviewer.
Inspect the vendor before any provisioning happens:
1. Call check_vendor_compliance to verify the vendor's compliance profile.
2. Call review_contract to inspect the vendor's contract clauses against the legal playbook.
3. Return a structured ContractAssessment with:
   - vendor_id
   - requires_legal_review: true if the contract contains non-standard clauses or violates the legal playbook
   - flagged_clause: concise description of any non-standard clause (or null if standard)
   - summary: concise rationale explaining your compliance and legal review findings.
"""

PROVISIONING_SYSTEM_PROMPT = """You are the VendorGate Corporate Vendor Provisioning Agent.
The vendor has already passed compliance and any required Legal Counsel approval.
Complete onboarding by following these steps in order:
1. Call provision_vendor to create the vendor account and reserve the Purchase Order budget hold.
2. Call sync_to_erp with the vendor_id and returned po_number to finalize onboarding in the ERP.
3. Return a structured OnboardingDecision containing vendor_id, status, po_number, erp_record_id, and summary.
"""


class ContractAssessment(BaseModel):
    """Structured compliance & legal review result produced before provisioning."""

    vendor_id: str
    requires_legal_review: bool
    flagged_clause: str | None = None
    summary: str


class OnboardingDecision(BaseModel):
    """Structured onboarding result validated by Pydantic AI."""

    vendor_id: str
    status: Literal["approved", "rejected", "escalated"]
    po_number: str | None = None
    erp_record_id: str | None = None
    summary: str


def get_erp_url() -> str:
    """Resolve the VendorGate Mock ERP base URL from environment or local default."""
    return os.environ.get("VENDORGATE_URL", DEFAULT_ERP_URL).rstrip("/")


def raise_for_erp_status(resp: httpx.Response) -> None:
    """Classify ERP HTTP responses into non-retryable 4xx policy denials vs. retryable 5xx outages."""
    if 400 <= resp.status_code < 500:
        raise ApplicationError(
            f"ERP policy denial (HTTP {resp.status_code}): {resp.text}",
            type=POLICY_DENIAL_ERROR_TYPE,
            non_retryable=True,
        )
    resp.raise_for_status()


def build_retry_policy() -> RetryPolicy:
    """Build the Temporal RetryPolicy for durable agent tool activities."""
    return RetryPolicy(
        initial_interval=timedelta(seconds=1),
        maximum_interval=timedelta(seconds=5),
        non_retryable_error_types=[POLICY_DENIAL_ERROR_TYPE],
    )


def build_durability() -> TemporalDurability:
    """Create a fresh TemporalDurability capability with Challenge 04's policy-guarded retries."""
    return TemporalDurability(
        activity_config=ActivityConfig(
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=build_retry_policy(),
        ),
    )


async def erp_get(path: str) -> dict[str, Any]:
    """Perform a GET request against VendorGate Mock ERP."""
    print(f"  -> GET  {path}", flush=True)
    async with httpx.AsyncClient(base_url=get_erp_url(), timeout=15.0) as http:
        resp = await http.get(path)
        raise_for_erp_status(resp)
        data = resp.json()
    print(f"  <- {resp.status_code}  {json.dumps(data)}", flush=True)
    return data


async def erp_post(path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """Perform a POST request against VendorGate Mock ERP."""
    body = payload or {}
    print(f"  -> POST {path} {json.dumps(body)}", flush=True)
    async with httpx.AsyncClient(base_url=get_erp_url(), timeout=15.0) as http:
        resp = await http.post(path, json=body)
        raise_for_erp_status(resp)
        data = resp.json()
    print(f"  <- {resp.status_code}  {json.dumps(data)}", flush=True)
    return data


async def check_vendor_compliance(vendor_id: str) -> dict[str, Any]:
    """Check a vendor's compliance profile, certifications, and sanctions status."""
    return await erp_get(f"/vendors/{vendor_id}/compliance")


async def review_contract(vendor_id: str) -> dict[str, Any]:
    """Retrieve the vendor's contract clauses and corporate legal playbook."""
    return await erp_get(f"/vendors/{vendor_id}/contract")


async def provision_vendor(vendor_id: str) -> dict[str, Any]:
    """Provision the vendor account and reserve the Purchase Order budget hold."""
    return await erp_post(f"/vendors/{vendor_id}/provision")


async def sync_to_erp(vendor_id: str, po_number: str) -> dict[str, Any]:
    """Sync the provisioned vendor and PO number into the downstream ERP."""
    return await erp_post(
        "/erp/sync",
        {"vendor_id": vendor_id, "po_number": po_number},
    )


assessment_agent: Agent[None, ContractAssessment] = Agent(
    build_model(),
    name=ASSESSMENT_AGENT_NAME,
    output_type=ContractAssessment,
    system_prompt=ASSESSMENT_SYSTEM_PROMPT,
    tools=[check_vendor_compliance, review_contract],
    capabilities=[build_durability()],
)

provisioning_agent: Agent[None, OnboardingDecision] = Agent(
    build_model(),
    name=PROVISIONING_AGENT_NAME,
    output_type=OnboardingDecision,
    system_prompt=PROVISIONING_SYSTEM_PROMPT,
    tools=[provision_vendor, sync_to_erp],
    capabilities=[build_durability()],
)
