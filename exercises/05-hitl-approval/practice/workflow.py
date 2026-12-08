"""Challenge 05: Long-Running Human-in-the-Loop Legal Approval.

Practice workspace: starts with Challenge 04's ungoverned behavior — even when
`assessment_agent` flags `requires_legal_review=True`, `_await_legal_approval()`
currently bypasses human review and lets `provisioning_agent` run immediately!

Run `worker.py` and `starter.py hyperion-ai` first to observe the ungoverned agent
provision a risky contract without human sign-off, then complete the three inline TODOs:
- TODO 1 (`submit_legal_decision`): store `decision` on `self._legal_decision`
- TODO 2 (`get_approval_context`): return `dict(self._approval_context)`
- TODO 3 (`_await_legal_approval`): pause durably with `workflow.wait_condition(..., timeout=...)`
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta  # noqa: F401 (used in TODO 3)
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
        """Record Legal Counsel's approval or rejection signal.

        TODO 1: Save `decision` onto `self._legal_decision` so `workflow.wait_condition`
        unblocks and `run()` can branch on `decision.approved`.

        API shape:
          decision: LegalDecision
            - decision.approved: bool
            - decision.reviewer: str
            - decision.notes: str = ""
        """
        pass

    @workflow.query
    def get_approval_context(self) -> dict[str, Any]:
        """Return the current approval audit bundle for Legal Counsel review.

        TODO 2: Return `dict(self._approval_context)`.

        API shape of `self._approval_context`:
          dict[str, Any] with keys:
            - "vendor_id": str | None
            - "status": str ("INITIALIZING" | "ASSESSING" | "PENDING_LEGAL_REVIEW" |
                             "APPROVED" | "REJECTED" | "EXPIRED" | "NOT_REQUIRED")
            - "flagged_clause": str | None
            - "agent_rationale": str | None
            - "reviewer": str | None
            - "notes": str | None
        """
        return {}

    async def _await_legal_approval(
        self,
        assessment: ContractAssessment,
        approval_timeout_seconds: int,
    ) -> LegalDecision | None:
        """Pause durably until Legal Counsel signals a decision or the timeout expires.

        API shapes:
          assessment: ContractAssessment
            - assessment.vendor_id: str
            - assessment.requires_legal_review: bool
            - assessment.flagged_clause: str | None
            - assessment.summary: str
          await workflow.wait_condition(
              fn: Callable[[], bool],
              *,
              timeout: timedelta | float | None = None,
          ) -> None  # raises TimeoutError if timeout expires before fn() returns True
          self._legal_decision: LegalDecision | None (approved: bool, reviewer: str, notes: str)

        TODO 3: Replace the ungoverned auto-approve bypass below with:
        1. Populate `self._approval_context`:
             self._approval_context["status"] = "PENDING_LEGAL_REVIEW"
             self._approval_context["flagged_clause"] = (
                 assessment.flagged_clause
                 or "Non-standard liability / indemnity clause requiring Legal Counsel review (LP-01/LP-02)"
             )
             self._approval_context["agent_rationale"] = assessment.summary
        2. Pause durably with a timeout:
             try:
                 await workflow.wait_condition(
                     lambda: self._legal_decision is not None,
                     timeout=timedelta(seconds=approval_timeout_seconds),
                 )
             except TimeoutError:
                 self._approval_context["status"] = "EXPIRED"
                 return None
        3. Record the decision in `self._approval_context` and return `self._legal_decision`:
             assert self._legal_decision is not None
             self._approval_context["status"] = (
                 "APPROVED" if self._legal_decision.approved else "REJECTED"
             )
             self._approval_context["reviewer"] = self._legal_decision.reviewer
             self._approval_context["notes"] = self._legal_decision.notes
             return self._legal_decision
        """
        # Ungoverned default (Challenge 04 behavior): provisions without waiting for Legal Counsel!
        return LegalDecision(
            approved=True,
            reviewer="UNGOVERNED_AGENT",
            notes="Bypassed human legal review",
        )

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
