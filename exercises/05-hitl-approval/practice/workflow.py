"""Challenge 05: Long-Running Human-in-the-Loop Legal Approval.

Practice workspace: starting from Challenge 04's policy-guarded durable agent,
split assessment from provisioning and add a durable Legal Counsel approval gate
using `@workflow.signal`, `@workflow.query`, and `workflow.wait_condition` with a timeout.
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
DEFAULT_APPROVAL_TIMEOUT_SECONDS = 300
TASK_QUEUE = "vendor-onboarding"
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


@dataclass
class LegalDecision:
    """Signal payload delivered by Legal Counsel to approve or reject a flagged contract."""

    approved: bool
    reviewer: str
    notes: str = ""


@dataclass(frozen=True)
class OnboardingDeps:
    """Dependencies injected into every `@agent.tool` via `RunContext`."""

    erp_url: str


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


def build_assessment_agent() -> Agent[OnboardingDeps, ContractAssessment]:
    """Construct the durable assessment agent (read-only compliance & contract review tools)."""
    durability = TemporalDurability(
        activity_config=ActivityConfig(
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=build_retry_policy(),
        ),
    )

    agent: Agent[OnboardingDeps, ContractAssessment] = Agent(
        build_model(),
        name=ASSESSMENT_AGENT_NAME,
        deps_type=OnboardingDeps,
        output_type=ContractAssessment,
        system_prompt=ASSESSMENT_SYSTEM_PROMPT,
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

    return agent


def build_provisioning_agent() -> Agent[OnboardingDeps, OnboardingDecision]:
    """Construct the durable provisioning agent (side-effecting provision & ERP sync tools)."""
    durability = TemporalDurability(
        activity_config=ActivityConfig(
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=build_retry_policy(),
        ),
    )

    agent: Agent[OnboardingDeps, OnboardingDecision] = Agent(
        build_model(),
        name=PROVISIONING_AGENT_NAME,
        deps_type=OnboardingDeps,
        output_type=OnboardingDecision,
        system_prompt=PROVISIONING_SYSTEM_PROMPT,
        capabilities=[durability],
    )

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


assessment_agent = build_assessment_agent()
provisioning_agent = build_provisioning_agent()


@workflow.defn(failure_exception_types=[NotImplementedError])
class VendorOnboardingWorkflow:
    """Durable Temporal Workflow with a Legal Counsel HITL approval gate."""

    def __init__(self) -> None:
        self._legal_decision: LegalDecision | None = None
        self._approval_context: dict[str, Any] = {
            "vendor_id": None,
            "status": "INITIALIZING",
            "flagged_clause": None,
            "agent_rationale": None,
            "reviewer": None,
            "notes": None,
        }

    @workflow.signal
    def submit_legal_decision(self, decision: LegalDecision) -> None:
        """Record Legal Counsel's approval or rejection signal.

        TODO 1:
        Save `decision` onto `self._legal_decision` so `workflow.wait_condition`
        unblocks and `run()` can branch on `decision.approved`.
        """
        raise NotImplementedError(
            "TODO 1: Record `self._legal_decision = decision` inside submit_legal_decision."
        )

    @workflow.query
    def get_approval_context(self) -> dict[str, Any]:
        """Return the current approval audit bundle for Legal Counsel review.

        TODO 2:
        Return a copy of `self._approval_context` (dict with vendor_id, status,
        flagged_clause, agent_rationale, reviewer, notes).
        """
        raise NotImplementedError(
            "TODO 2: Return `dict(self._approval_context)` from get_approval_context."
        )

    async def _await_legal_approval(
        self,
        assessment: ContractAssessment,
        approval_timeout_seconds: int,
    ) -> LegalDecision | None:
        """Pause durably until Legal Counsel signals a decision or the timeout expires.

        TODO 3:
        1. Populate `self._approval_context` with:
           - `"status": "PENDING_LEGAL_REVIEW"`
           - `"flagged_clause": assessment.flagged_clause or "Non-standard liability / indemnity clause requiring Legal Counsel review (LP-01/LP-02)"`
           - `"agent_rationale": assessment.summary`
        2. Wait durably using:
               await workflow.wait_condition(
                   lambda: self._legal_decision is not None,
                   timeout=timedelta(seconds=approval_timeout_seconds),
               )
        3. Catch `TimeoutError`: set `self._approval_context["status"] = "EXPIRED"` and return `None`.
        4. When `self._legal_decision` arrives, update `self._approval_context` with
           `"status": "APPROVED" if self._legal_decision.approved else "REJECTED"`,
           `"reviewer": self._legal_decision.reviewer`, and
           `"notes": self._legal_decision.notes`, then return `self._legal_decision`.
        """
        raise NotImplementedError(
            "TODO 3: Populate self._approval_context, await workflow.wait_condition(..., timeout=...), "
            "handle TimeoutError as EXPIRED, and return self._legal_decision."
        )

    @workflow.run
    async def run(
        self,
        vendor_id: str,
        erp_url: str = DEFAULT_ERP_URL,
        approval_timeout_seconds: int = DEFAULT_APPROVAL_TIMEOUT_SECONDS,
    ) -> OnboardingDecision:
        self._approval_context = {
            "vendor_id": vendor_id,
            "status": "ASSESSING",
            "flagged_clause": None,
            "agent_rationale": None,
            "reviewer": None,
            "notes": None,
        }

        assessment_result = await assessment_agent.run(
            f"Assess compliance and contract clauses for vendor '{vendor_id}'.",
            deps=OnboardingDeps(erp_url=erp_url),
        )
        assessment = assessment_result.output

        if assessment.requires_legal_review:
            decision = await self._await_legal_approval(assessment, approval_timeout_seconds)
            if decision is None:
                return OnboardingDecision(
                    vendor_id=vendor_id,
                    status="escalated",
                    po_number=None,
                    erp_record_id=None,
                    summary=(
                        f"Legal Counsel approval EXPIRED after {approval_timeout_seconds}s for "
                        f"{vendor_id}. Provisioning was blocked and escalated."
                    ),
                )
            if not decision.approved:
                return OnboardingDecision(
                    vendor_id=vendor_id,
                    status="rejected",
                    po_number=None,
                    erp_record_id=None,
                    summary=(
                        f"Legal Counsel ({decision.reviewer}) rejected onboarding for "
                        f"{vendor_id}: {decision.notes or 'No notes provided.'}"
                    ),
                )
        else:
            self._approval_context["status"] = "NOT_REQUIRED"

        provision_result = await provisioning_agent.run(
            f"Provision and sync approved vendor '{vendor_id}' into the ERP.",
            deps=OnboardingDeps(erp_url=erp_url),
        )
        return provision_result.output
