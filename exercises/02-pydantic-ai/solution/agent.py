"""Challenge 02: Adopt Pydantic AI (Still Fragile — No Temporal Yet).

Reference solution: replaces the naive `while True` loop with a typed
Pydantic AI Agent, structured `OnboardingDecision` output, and `@agent.tool`
wrappers. Developer ergonomics improve dramatically, yet the agent still runs
in a single local process with no durability across crashes or ERP outages.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import os
import sys
from typing import Any, Literal

import httpx
from pydantic import BaseModel
from pydantic_ai import Agent, RunContext

from vendorgate import build_model

DEFAULT_ERP_URL = "http://localhost:8090"

SYSTEM_PROMPT = """You are the VendorGate Corporate Vendor Contracting & Onboarding Agent.
To onboard a vendor, follow these steps in order using your tools:
1. Call check_vendor_compliance to verify the vendor's compliance profile.
2. Call review_contract to inspect the vendor's contract clauses against the legal playbook.
3. Call provision_vendor to create the vendor account and reserve the Purchase Order budget hold.
4. Call sync_to_erp with the vendor_id and returned po_number to finalize onboarding in the ERP.
5. Return a structured OnboardingDecision containing the vendor_id, status, po_number,
   erp_record_id, and a concise summary.
"""


class OnboardingDecision(BaseModel):
    """Structured onboarding result validated by Pydantic AI."""

    vendor_id: str
    status: Literal["approved", "rejected", "escalated"]
    po_number: str | None = None
    erp_record_id: str | None = None
    summary: str


@dataclass(frozen=True)
class OnboardingDeps:
    """Dependencies injected into every `@agent.tool` via `RunContext`."""

    erp_url: str


def erp_get(erp_url: str, path: str) -> dict[str, Any]:
    """Perform a GET request against VendorGate Mock ERP."""
    print(f"  -> GET  {path}")
    with httpx.Client(base_url=erp_url, timeout=15.0) as http:
        resp = http.get(path)
        resp.raise_for_status()
        data = resp.json()
    print(f"  <- 200  {json.dumps(data)}")
    return data


def erp_post(erp_url: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """Perform a POST request against VendorGate Mock ERP."""
    body = payload or {}
    print(f"  -> POST {path} {json.dumps(body)}")
    with httpx.Client(base_url=erp_url, timeout=15.0) as http:
        resp = http.post(path, json=body)
        resp.raise_for_status()
        data = resp.json()
    print(f"  <- {resp.status_code}  {json.dumps(data)}")
    return data


def build_agent() -> Agent[OnboardingDeps, OnboardingDecision]:
    """Construct the Pydantic AI agent and register its typed ERP tools."""
    agent: Agent[OnboardingDeps, OnboardingDecision] = Agent(
        build_model(),
        deps_type=OnboardingDeps,
        output_type=OnboardingDecision,
        system_prompt=SYSTEM_PROMPT,
    )

    @agent.tool
    def check_vendor_compliance(
        ctx: RunContext[OnboardingDeps],
        vendor_id: str,
    ) -> dict[str, Any]:
        """Check a vendor's compliance profile, certifications, and sanctions status."""
        return erp_get(ctx.deps.erp_url, f"/vendors/{vendor_id}/compliance")

    @agent.tool
    def review_contract(
        ctx: RunContext[OnboardingDeps],
        vendor_id: str,
    ) -> dict[str, Any]:
        """Retrieve the vendor's contract clauses and corporate legal playbook."""
        return erp_get(ctx.deps.erp_url, f"/vendors/{vendor_id}/contract")

    @agent.tool
    def provision_vendor(
        ctx: RunContext[OnboardingDeps],
        vendor_id: str,
    ) -> dict[str, Any]:
        """Provision the vendor account and reserve the Purchase Order budget hold."""
        return erp_post(ctx.deps.erp_url, f"/vendors/{vendor_id}/provision")

    @agent.tool
    def sync_to_erp(
        ctx: RunContext[OnboardingDeps],
        vendor_id: str,
        po_number: str,
    ) -> dict[str, Any]:
        """Sync the provisioned vendor and PO number into the downstream ERP."""
        return erp_post(
            ctx.deps.erp_url,
            "/erp/sync",
            {"vendor_id": vendor_id, "po_number": po_number},
        )

    return agent


async def run_onboarding(vendor_id: str) -> OnboardingDecision:
    """Run the Pydantic AI onboarding agent (in-process, no Temporal durability)."""
    erp_url = os.environ.get("VENDORGATE_URL", DEFAULT_ERP_URL).rstrip("/")
    deps = OnboardingDeps(erp_url=erp_url)
    agent = build_agent()

    print(f"=== VendorGate Pydantic AI Agent (erp={erp_url}) ===")
    print(f"Starting onboarding for vendor: {vendor_id}\n")

    result = await agent.run(f"Please onboard vendor '{vendor_id}'.", deps=deps)
    return result.output


def main() -> None:
    vendor_id = sys.argv[1] if len(sys.argv) > 1 else "acme-cloud"
    decision = asyncio.run(run_onboarding(vendor_id))
    print("\n=== Structured OnboardingDecision ===")
    print(decision.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
