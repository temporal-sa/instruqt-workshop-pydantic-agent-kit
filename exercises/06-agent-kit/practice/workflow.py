"""Challenge 06 (Bonus): Upgrade to Temporal Agent Kit & Built-In Web Console.

Practice workspace: replace Challenge 05's manual HITL Signal/Query/wait_condition
plumbing with Temporal Agent Kit (`TemporalAgentKitDurability`, declarative
`ToolApprovalPolicy`, and `@agent.activity_tool_defn(inherently_safe=...)`).
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
import json
import os
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.contrib.workflow_streams import WorkflowStream
from temporalio.exceptions import ApplicationError
from temporalio.workflow import ActivityConfig

with workflow.unsafe.imports_passed_through():
    import httpx
    from pydantic import BaseModel
    from pydantic_ai import Agent
    from pydantic_ai.messages import ModelMessage
    from temporal_agent_kit import AgentWorkflowRunner, agent
    from temporal_agent_kit.agent_protocol import AgentConfig, MidTurn, ToolApprovalPolicy
    from temporal_agent_kit.ai_sdks.pydantic_ai import (
        KitDeps,
        TemporalAgentKitDurability,
        build_kit_toolset,
        kit_model,
    )
    from vendorgate import build_model

DEFAULT_ERP_URL = "http://localhost:8090"
DEFAULT_TEMPORAL_ADDRESS = "localhost:7233"
TASK_QUEUE = "vendor-onboarding-agent-kit"
AGENT_KEY = "vendor-onboarding"
AGENT_WORKFLOW_TYPE = "VendorOnboardingAgent"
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


class AskMessage(BaseModel):
    """User message requesting vendor vetting, contract review, and onboarding."""

    text: str


class OnboardingReply(BaseModel):
    """Agent reply summarizing the vendor onboarding outcome."""

    text: str


def get_erp_url() -> str:
    """Resolve the VendorGate Mock ERP base URL from environment or local default."""
    return os.environ.get("VENDORGATE_URL", DEFAULT_ERP_URL)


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


@agent.activity_tool_defn(inherently_safe=True, activity_config=TOOL_ACTIVITY_CONFIG)
async def check_vendor_compliance(vendor_id: str) -> dict[str, Any]:
    """Check a vendor's compliance profile, certifications, and sanctions status (read-only)."""
    return await asyncio.to_thread(erp_get, get_erp_url(), f"/vendors/{vendor_id}/compliance")


@agent.activity_tool_defn(inherently_safe=True, activity_config=TOOL_ACTIVITY_CONFIG)
async def review_contract(vendor_id: str) -> dict[str, Any]:
    """Retrieve the vendor's contract clauses and corporate legal playbook (read-only)."""
    return await asyncio.to_thread(erp_get, get_erp_url(), f"/vendors/{vendor_id}/contract")


@agent.activity_tool_defn(inherently_safe=False, activity_config=TOOL_ACTIVITY_CONFIG)
async def provision_vendor(vendor_id: str) -> dict[str, Any]:
    """Provision the vendor account and reserve the Purchase Order budget hold (side-effecting)."""
    return await asyncio.to_thread(erp_post, get_erp_url(), f"/vendors/{vendor_id}/provision")


@agent.activity_tool_defn(inherently_safe=False, activity_config=TOOL_ACTIVITY_CONFIG)
async def sync_to_erp(vendor_id: str, po_number: str) -> dict[str, Any]:
    """Sync the provisioned vendor and PO number into the downstream ERP (side-effecting)."""
    return await asyncio.to_thread(
        erp_post,
        get_erp_url(),
        "/erp/sync",
        {"vendor_id": vendor_id, "po_number": po_number},
    )


AGENT_KIT_TOOLS = [
    check_vendor_compliance,
    review_contract,
    provision_vendor,
    sync_to_erp,
]


def build_approval_policy() -> ToolApprovalPolicy:
    """Declarative approval policy: auto-approve read-only tools, gate destructive tools.

    TODO 1:
    Return `ToolApprovalPolicy(auto_approve_inherently_safe=True)` so read-only
    tools (`check_vendor_compliance`, `review_contract`) execute automatically while
    side-effecting tools (`provision_vendor`, `sync_to_erp`) pause for human approval
    in the Agent Kit Web Console.
    """
    raise NotImplementedError(
        "TODO 1: Return ToolApprovalPolicy(auto_approve_inherently_safe=True)."
    )


def build_vendor_agent() -> Agent[KitDeps, str]:
    """Construct the Pydantic AI agent wired to TemporalAgentKitDurability and Agent Kit tools.

    TODO 2:
    1. Build the Agent Kit toolset:
           toolset = build_kit_toolset(AGENT_KIT_TOOLS, id="vendor_onboarding_tools")
    2. Create `TemporalAgentKitDurability(model_activity_config=ActivityConfig(start_to_close_timeout=timedelta(seconds=60)))`.
    3. Return `Agent(kit_model(build_model()), name=AGENT_NAME, deps_type=KitDeps, system_prompt=SYSTEM_PROMPT, toolsets=[toolset], capabilities=[durability])`.
    """
    raise NotImplementedError(
        "TODO 2: Build the Pydantic AI Agent with kit_model(build_model()), "
        "build_kit_toolset(AGENT_KIT_TOOLS, ...), and TemporalAgentKitDurability(...)."
    )


vendor_agent: Agent[KitDeps, str] | None = None


def get_vendor_agent() -> Agent[KitDeps, str]:
    """Return the module-level Agent Kit Pydantic AI agent (built lazily for practice stubs)."""
    global vendor_agent
    if vendor_agent is None:
        vendor_agent = build_vendor_agent()
    return vendor_agent


@agent.defn(name=AGENT_WORKFLOW_TYPE)
class VendorOnboardingAgent:
    """Durable Temporal Agent Kit workflow with declarative tool approvals and live streaming."""

    @agent.init
    def __init__(self, config: AgentConfig) -> None:
        self._runner = AgentWorkflowRunner(
            config,
            stream=WorkflowStream(),
            approval_policy_default=build_approval_policy(),
        )
        self._message_history: list[ModelMessage] = []

    @agent.accepts(mid_turn=MidTurn.ENQUEUE)
    async def ask(self, msg: AskMessage) -> OnboardingReply:
        """Vet, contract-review, provision, and ERP-sync a vendor."""
        result = await get_vendor_agent().run(
            msg.text,
            deps=KitDeps(runner=self._runner),
            message_history=self._message_history,
        )
        self._message_history = list(result.all_messages())
        return OnboardingReply(text=str(result.output))
