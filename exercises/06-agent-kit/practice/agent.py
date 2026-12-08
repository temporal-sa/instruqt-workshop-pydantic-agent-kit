"""Challenge 06 (Bonus): Upgrade `agent.py` to Temporal Agent Kit.

Practice workspace: evolves Challenge 04's `agent.py` with the EXACT SAME four
untouched `async def` tool functions, HTTP helpers, `raise_for_erp_status`, and
`build_retry_policy` — swapping `@agent.tool_plain` for
`@agent.activity_tool_defn(inherently_safe=..., activity_config=...)`!
"""

from __future__ import annotations

from datetime import timedelta
import json
import os
from typing import Any

import httpx
from pydantic_ai import Agent
from temporal_agent_kit import agent
from temporal_agent_kit.ai_sdks.pydantic_ai import (
    KitDeps,
    TemporalAgentKitDurability,
    build_kit_toolset,
    kit_model,
)
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError
from temporalio.workflow import ActivityConfig

from vendorgate import build_model

DEFAULT_ERP_URL = "http://localhost:8090"
AGENT_NAME = "vendor-onboarding-kit-agent"
POLICY_DENIAL_ERROR_TYPE = "PolicyDenialError"

SYSTEM_PROMPT = """You are the VendorGate Corporate Vendor Contracting & Onboarding Agent.
Follow these steps in order when asked to onboard a vendor:
1. Call check_vendor_compliance to verify the vendor's compliance profile and sanctions status.
2. Call review_contract to inspect the vendor's contract clauses against the legal playbook.
3. Call provision_vendor to create the vendor account and reserve the Purchase Order budget hold.
   (Temporal Agent Kit automatically pauses for human approval before destructive tools execute.)
4. Call sync_to_erp with the vendor_id and returned po_number to finalize onboarding in the ERP.
5. Reply concisely with the vendor_id, compliance/contract findings, PO number, ERP record ID, and final status.
"""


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


TOOL_ACTIVITY_CONFIG = ActivityConfig(
    start_to_close_timeout=timedelta(seconds=30),
    retry_policy=build_retry_policy(),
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


@agent.activity_tool_defn(inherently_safe=True, activity_config=TOOL_ACTIVITY_CONFIG)
async def check_vendor_compliance(vendor_id: str) -> dict[str, Any]:
    """Check a vendor's compliance profile, certifications, and sanctions status (read-only)."""
    return await erp_get(f"/vendors/{vendor_id}/compliance")


@agent.activity_tool_defn(inherently_safe=True, activity_config=TOOL_ACTIVITY_CONFIG)
async def review_contract(vendor_id: str) -> dict[str, Any]:
    """Retrieve the vendor's contract clauses and corporate legal playbook (read-only)."""
    return await erp_get(f"/vendors/{vendor_id}/contract")


@agent.activity_tool_defn(inherently_safe=False, activity_config=TOOL_ACTIVITY_CONFIG)
async def provision_vendor(vendor_id: str) -> dict[str, Any]:
    """Provision the vendor account and reserve the Purchase Order budget hold (side-effecting)."""
    return await erp_post(f"/vendors/{vendor_id}/provision")


@agent.activity_tool_defn(inherently_safe=False, activity_config=TOOL_ACTIVITY_CONFIG)
async def sync_to_erp(vendor_id: str, po_number: str) -> dict[str, Any]:
    """Sync the provisioned vendor and PO number into the downstream ERP (side-effecting)."""
    return await erp_post(
        "/erp/sync",
        {"vendor_id": vendor_id, "po_number": po_number},
    )


AGENT_KIT_TOOLS = [
    check_vendor_compliance,
    review_contract,
    provision_vendor,
    sync_to_erp,
]


def build_vendor_agent() -> Agent[KitDeps, str]:
    """Construct the Pydantic AI agent wired to TemporalAgentKitDurability and Agent Kit tools.

    API shapes:
      build_kit_toolset(
          tool_callables: Sequence[Callable[..., Awaitable[Any]]],
          *,
          id: str = "kit_tools",
      ) -> FunctionToolset[Any]
      TemporalAgentKitDurability(
          *,
          model_activity_config: ActivityConfig | None = None,
          activity_config: ActivityConfig | None = None,
      )
      kit_model(model: Model) -> KitStreamingModel  # enables live SSE token/tool streaming
      Agent(
          model: Model,
          *,
          name: str,
          deps_type: type[KitDeps],
          system_prompt: str,
          toolsets: Sequence[AbstractToolset],
          capabilities: Sequence[AgentCapability],
      ) -> Agent[KitDeps, str]

    TODO 1:
    1. Build the Agent Kit toolset:
           toolset = build_kit_toolset(AGENT_KIT_TOOLS, id="vendor_onboarding_tools")
    2. Create `TemporalAgentKitDurability(model_activity_config=ActivityConfig(start_to_close_timeout=timedelta(seconds=60)))`.
    3. Return `Agent(kit_model(build_model()), name=AGENT_NAME, deps_type=KitDeps, system_prompt=SYSTEM_PROMPT, toolsets=[toolset], capabilities=[durability])`.
    """
    raise NotImplementedError(
        "TODO 1: Build the Pydantic AI Agent with kit_model(build_model()), "
        "build_kit_toolset(AGENT_KIT_TOOLS, ...), and TemporalAgentKitDurability(...)."
    )


vendor_agent: Agent[KitDeps, str] | None = None


def get_vendor_agent() -> Agent[KitDeps, str]:
    """Return the module-level Agent Kit Pydantic AI agent (built lazily for practice stubs)."""
    global vendor_agent
    if vendor_agent is None:
        vendor_agent = build_vendor_agent()
    return vendor_agent
