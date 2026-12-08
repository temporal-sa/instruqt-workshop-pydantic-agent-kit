"""Challenge 04: Deterministic Guardrails (Transient 503 Retries vs. 403 Policy Denials).

Practice workspace: starts directly from Challenge 03's working durable agent!
Run `worker.py` and `starter.py shadow-data --no-wait` first to watch Temporal retry
a permanent HTTP 403 endlessly — then complete the two surgical TODOs below:
- TODO 1: Classify HTTP 4xx responses as non-retryable `ApplicationError` in `raise_for_erp_status`
- TODO 2: Register `non_retryable_error_types=[POLICY_DENIAL_ERROR_TYPE]` on `RetryPolicy`

`workflow.py`, `worker.py`, `starter.py`, and all four `@agent.tool_plain` functions stay unchanged!
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
import json
import os
import sys
from typing import Any, Literal

import httpx
from pydantic import BaseModel
from pydantic_ai import Agent
from pydantic_ai.durable_exec.temporal import TemporalDurability
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError  # noqa: F401 (used in TODO 1)
from temporalio.workflow import ActivityConfig

from vendorgate import build_model

DEFAULT_ERP_URL = "http://localhost:8090"
AGENT_NAME = "vendor-onboarding-agent"
POLICY_DENIAL_ERROR_TYPE = "PolicyDenialError"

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


def build_retry_policy() -> RetryPolicy:
    """Build the Temporal RetryPolicy for durable agent tool activities.

    TODO 2: Add `non_retryable_error_types=[POLICY_DENIAL_ERROR_TYPE]` to `RetryPolicy(...)`.

    API shape:
      RetryPolicy(
          initial_interval: timedelta = timedelta(seconds=1),
          backoff_coefficient: float = 2.0,
          maximum_interval: timedelta | None = None,
          maximum_attempts: int = 0,
          non_retryable_error_types: Sequence[str] | None = None,
      )
    """
    return RetryPolicy(
        initial_interval=timedelta(seconds=1),
        maximum_interval=timedelta(seconds=5),
    )


durability = TemporalDurability(
    activity_config=ActivityConfig(
        start_to_close_timeout=timedelta(seconds=30),
        retry_policy=build_retry_policy(),
    ),
)

agent: Agent[None, OnboardingDecision] = Agent(
    build_model(),
    name=AGENT_NAME,
    output_type=OnboardingDecision,
    system_prompt=SYSTEM_PROMPT,
    capabilities=[durability],
)


def get_erp_url() -> str:
    """Resolve the VendorGate Mock ERP base URL from environment or local default."""
    return os.environ.get("VENDORGATE_URL", DEFAULT_ERP_URL).rstrip("/")


def raise_for_erp_status(resp: httpx.Response) -> None:
    """Classify ERP HTTP responses into non-retryable 4xx policy denials vs. retryable 5xx outages.

    TODO 1: Before `resp.raise_for_status()`, check `if 400 <= resp.status_code < 500:`
    (be careful not to flip the comparison and catch `200 OK`!) and raise:
        raise ApplicationError(
            f"ERP policy denial (HTTP {resp.status_code}): {resp.text}",
            type=POLICY_DENIAL_ERROR_TYPE,
            non_retryable=True,
        )

    API shapes:
      resp: httpx.Response
        - resp.status_code: int
        - resp.text: str
        - resp.raise_for_status() -> httpx.Response  (raises HTTPStatusError on 4xx/5xx)
      ApplicationError(
          message: str,
          *details: Any,
          type: str | None = None,       # matched by RetryPolicy.non_retryable_error_types
          non_retryable: bool = False,   # True -> fail activity immediately on Attempt 1
      )
    """
    resp.raise_for_status()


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
