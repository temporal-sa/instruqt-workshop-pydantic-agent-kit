"""Challenge 05: Long-Running Human-in-the-Loop Legal Approval.

Reference solution: enforces a durable Legal Counsel approval gate between
`assessment_agent` and `provisioning_agent` using `@workflow.signal`,
`@workflow.query`, and `workflow.wait_condition` with a timeout.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from agent import (
        ContractAssessment,
        OnboardingDecision,
        assessment_agent,
        provisioning_agent,
    )

DEFAULT_TEMPORAL_ADDRESS = "localhost:7233"
DEFAULT_APPROVAL_TIMEOUT_SECONDS = 300
TASK_QUEUE = "vendor-onboarding"


@dataclass
class LegalDecision:
    """Signal payload delivered by Legal Counsel to approve or reject a flagged contract."""

    approved: bool
    reviewer: str
    notes: str = ""


@workflow.defn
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
        """Record Legal Counsel's approval or rejection signal."""
        self._legal_decision = decision

    @workflow.query
    def get_approval_context(self) -> dict[str, Any]:
        """Return the current approval audit bundle for Legal Counsel review."""
        return dict(self._approval_context)

    async def _await_legal_approval(
        self,
        assessment: ContractAssessment,
        approval_timeout_seconds: int,
    ) -> LegalDecision | None:
        """Pause durably until Legal Counsel signals a decision or the timeout expires."""
        self._approval_context["status"] = "PENDING_LEGAL_REVIEW"
        self._approval_context["flagged_clause"] = (
            assessment.flagged_clause
            or "Non-standard liability / indemnity clause requiring Legal Counsel review (LP-01/LP-02)"
        )
        self._approval_context["agent_rationale"] = assessment.summary

        try:
            await workflow.wait_condition(
                lambda: self._legal_decision is not None,
                timeout=timedelta(seconds=approval_timeout_seconds),
            )
        except TimeoutError:
            self._approval_context["status"] = "EXPIRED"
            return None

        assert self._legal_decision is not None
        self._approval_context["status"] = (
            "APPROVED" if self._legal_decision.approved else "REJECTED"
        )
        self._approval_context["reviewer"] = self._legal_decision.reviewer
        self._approval_context["notes"] = self._legal_decision.notes
        return self._legal_decision

    @workflow.run
    async def run(
        self,
        vendor_id: str,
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
            f"Assess compliance and contract clauses for vendor '{vendor_id}'."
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
            f"Provision and sync approved vendor '{vendor_id}' into the ERP."
        )
        return provision_result.output
