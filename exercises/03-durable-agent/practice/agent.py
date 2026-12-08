"""Challenge 03: Make the Agent Durable with Temporal (TemporalDurability).

Practice workspace: starts directly from Challenge 02's working Pydantic AI agent.
All four `@agent.tool_plain` functions and `OnboardingDecision` stay 100% untouched!

TODO 1: Attach `TemporalDurability` so every LLM turn and tool call automatically
executes as a durable Temporal Activity:
  1. Uncomment / add the Temporal imports below:
       from datetime import timedelta
       from pydantic_ai.durable_exec.temporal import TemporalDurability
       from temporalio.common import RetryPolicy
       from temporalio.workflow import ActivityConfig
  2. Create `durability = TemporalDurability(...)` with:
       activity_config=ActivityConfig(
           start_to_close_timeout=timedelta(seconds=30),
           retry_policy=RetryPolicy(
               initial_interval=timedelta(seconds=1),
               maximum_interval=timedelta(seconds=5),
           ),
       )
  3. Pass `name=AGENT_NAME` and `capabilities=[durability]` to `Agent(...)`.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta  # noqa: F401 (used in TODO 1)
import json
import os
import sys
from typing import Any, Literal

import httpx
from pydantic import BaseModel
from pydantic_ai import Agent
from pydantic_ai.durable_exec.temporal import TemporalDurability  # noqa: F401 (used in TODO 1)
from temporalio.common import RetryPolicy  # noqa: F401 (used in TODO 1)
from temporalio.workflow import ActivityConfig  # noqa: F401 (used in TODO 1)

from vendorgate import build_model

DEFAULT_ERP_URL = "http://localhost:8090"
AGENT_NAME = "vendor-onboarding-agent"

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


# TODO 1: Create `durability = TemporalDurability(...)` and pass `name=AGENT_NAME`
# and `capabilities=[durability]` to `Agent(...)` below.
# API shapes:
#   RetryPolicy(
#       initial_interval: timedelta = timedelta(seconds=1),
#       backoff_coefficient: float = 2.0,
#       maximum_interval: timedelta | None = None,
#       maximum_attempts: int = 0,  # 0 = unlimited retries
#       non_retryable_error_types: Sequence[str] | None = None,
#   )
#   ActivityConfig(  # TypedDict
#       start_to_close_timeout: timedelta,
#       retry_policy: RetryPolicy,
#   )
#   TemporalDurability(
#       *,
#       activity_config: ActivityConfig | None = None,
#       model_activity_config: ActivityConfig | None = None,
#   )
#   Agent(
#       model: Model,
#       *,
#       name: str,  # required by TemporalDurability to namespace Activity names
#       output_type: type[OutputT],
#       system_prompt: str,
#       capabilities: Sequence[AgentCapability],
#   )
agent: Agent[None, OnboardingDecision] = Agent(
    build_model(),
    output_type=OnboardingDecision,
    system_prompt=SYSTEM_PROMPT,
)


def get_erp_url() -> str:
    """Resolve the VendorGate Mock ERP base URL from environment or local default."""
    return os.environ.get("VENDORGATE_URL", DEFAULT_ERP_URL).rstrip("/")


async def erp_get(path: str) -> dict[str, Any]:
    """Perform a GET request against VendorGate Mock ERP."""
    print(f"  -> GET  {path}", flush=True)
    async with httpx.AsyncClient(base_url=get_erp_url(), timeout=15.0) as http:
        resp = await http.get(path)
        resp.raise_for_status()
        data = resp.json()
    print(f"  <- {resp.status_code}  {json.dumps(data)}", flush=True)
    return data


async def erp_post(path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """Perform a POST request against VendorGate Mock ERP."""
    body = payload or {}
    print(f"  -> POST {path} {json.dumps(body)}", flush=True)
    async with httpx.AsyncClient(base_url=get_erp_url(), timeout=15.0) as http:
        resp = await http.post(path, json=body)
        resp.raise_for_status()
        data = resp.json()
    print(f"  <- {resp.status_code}  {json.dumps(data)}", flush=True)
    return data


@agent.tool_plain
async def check_vendor_compliance(vendor_id: str) -> dict[str, Any]:
    """Check a vendor's compliance profile, certifications, and sanctions status."""
    return await erp_get(f"/vendors/{vendor_id}/compliance")


@agent.tool_plain
async def review_contract(vendor_id: str) -> dict[str, Any]:
    """Retrieve the vendor's contract clauses and corporate legal playbook."""
    return await erp_get(f"/vendors/{vendor_id}/contract")


@agent.tool_plain
async def provision_vendor(vendor_id: str) -> dict[str, Any]:
    """Provision the vendor account and reserve the Purchase Order budget hold."""
    return await erp_post(f"/vendors/{vendor_id}/provision")


@agent.tool_plain
async def sync_to_erp(vendor_id: str, po_number: str) -> dict[str, Any]:
    """Sync the provisioned vendor and PO number into the downstream ERP."""
    return await erp_post(
        "/erp/sync",
        {"vendor_id": vendor_id, "po_number": po_number},
    )


async def run_onboarding(vendor_id: str) -> OnboardingDecision:
    """Run the Pydantic AI onboarding agent (in-process, outside Temporal)."""
    print(f"=== VendorGate Pydantic AI Agent (erp={get_erp_url()}) ===")
    print(f"Starting onboarding for vendor: {vendor_id}\n")

    result = await agent.run(f"Please onboard vendor '{vendor_id}'.")
    return result.output


def main() -> None:
    vendor_id = sys.argv[1] if len(sys.argv) > 1 else "acme-cloud"
    decision = asyncio.run(run_onboarding(vendor_id))
    print("\n=== Structured OnboardingDecision ===")
    print(decision.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
