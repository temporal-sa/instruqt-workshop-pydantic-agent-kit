"""Challenge 04: Deterministic Guardrails (Transient 503 Retries vs. 403 Policy Denials).

Practice workspace: starting from Challenge 03's durable onboarding agent,
classify permanent HTTP 4xx policy rejections as non-retryable while preserving
automatic Temporal retries for transient HTTP 5xx outages.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import json
from typing import Any, Literal

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError
from temporalio.workflow import ActivityConfig

with workflow.unsafe.imports_passed_through():
    import httpx
    from pydantic import BaseModel
    from pydantic_ai import Agent, RunContext
    from pydantic_ai.durable_exec.temporal import TemporalDurability
    from vendorgate import build_model

DEFAULT_ERP_URL = "http://localhost:8090"
DEFAULT_TEMPORAL_ADDRESS = "localhost:7233"
TASK_QUEUE = "vendor-onboarding"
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


@dataclass(frozen=True)
class OnboardingDeps:
    """Dependencies injected into every `@agent.tool` via `RunContext`."""

    erp_url: str


def raise_for_erp_status(resp: httpx.Response) -> None:
    """Classify ERP HTTP responses into non-retryable 4xx policy denials vs. retryable 5xx outages.

    TODO 1:
    - If `400 <= resp.status_code < 500` (be careful not to flip the comparison
      and accidentally catch `200 OK`!), raise:
          ApplicationError(
              f"ERP policy denial (HTTP {resp.status_code}): {resp.text}",
              type=POLICY_DENIAL_ERROR_TYPE,
              non_retryable=True,
          )
    - Otherwise, call `resp.raise_for_status()` so `2xx` responses pass cleanly
      and transient `5xx` outages remain retryable by Temporal.
    """
    raise NotImplementedError(
        "TODO 1: Classify HTTP 4xx responses as non-retryable ApplicationError("
        "type=POLICY_DENIAL_ERROR_TYPE, non_retryable=True) and call resp.raise_for_status() otherwise."
    )


def build_retry_policy() -> RetryPolicy:
    """Build the Temporal RetryPolicy for durable agent tool activities.

    TODO 2:
    Return a `RetryPolicy` with:
    - `initial_interval=timedelta(seconds=1)`
    - `maximum_interval=timedelta(seconds=5)`
    - `non_retryable_error_types=[POLICY_DENIAL_ERROR_TYPE]`
    """
    raise NotImplementedError(
        "TODO 2: Return RetryPolicy(initial_interval=timedelta(seconds=1), "
        "maximum_interval=timedelta(seconds=5), non_retryable_error_types=[POLICY_DENIAL_ERROR_TYPE])."
    )


def erp_get(erp_url: str, path: str) -> dict[str, Any]:
    """Perform a GET request against VendorGate Mock ERP."""
    print(f"  -> GET  {path}", flush=True)
    with httpx.Client(base_url=erp_url, timeout=15.0) as http:
        resp = http.get(path)
        raise_for_erp_status(resp)
        data = resp.json()
    print(f"  <- {resp.status_code}  {json.dumps(data)}", flush=True)
    return data


def erp_post(erp_url: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """Perform a POST request against VendorGate Mock ERP."""
    body = payload or {}
    print(f"  -> POST {path} {json.dumps(body)}", flush=True)
    with httpx.Client(base_url=erp_url, timeout=15.0) as http:
        resp = http.post(path, json=body)
        raise_for_erp_status(resp)
        data = resp.json()
    print(f"  <- {resp.status_code}  {json.dumps(data)}", flush=True)
    return data


def build_agent() -> Agent[OnboardingDeps, OnboardingDecision]:
    """Construct the durable Pydantic AI agent backed by TemporalDurability."""
    durability = TemporalDurability(
        activity_config=ActivityConfig(
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=build_retry_policy(),
        ),
    )

    agent: Agent[OnboardingDeps, OnboardingDecision] = Agent(
        build_model(),
        name=AGENT_NAME,
        deps_type=OnboardingDeps,
        output_type=OnboardingDecision,
        system_prompt=SYSTEM_PROMPT,
        capabilities=[durability],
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


onboarding_agent = build_agent()


@workflow.defn
class VendorOnboardingWorkflow:
    """Durable Temporal Workflow wrapping the Pydantic AI onboarding agent."""

    @workflow.run
    async def run(
        self,
        vendor_id: str,
        erp_url: str = DEFAULT_ERP_URL,
    ) -> OnboardingDecision:
        result = await onboarding_agent.run(
            f"Please onboard vendor '{vendor_id}'.",
            deps=OnboardingDeps(erp_url=erp_url),
        )
        return result.output
