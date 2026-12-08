"""Challenge 03: Thin Temporal Workflow wrapper around `agent.py`."""

from __future__ import annotations

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from agent import OnboardingDecision, agent

DEFAULT_TEMPORAL_ADDRESS = "localhost:7233"
TASK_QUEUE = "vendor-onboarding"


@workflow.defn
class VendorOnboardingWorkflow:
    """Clean Temporal Workflow wrapper around the existing Pydantic AI agent."""

    @workflow.run
    async def run(self, vendor_id: str) -> OnboardingDecision:
        result = await agent.run(f"Please onboard vendor '{vendor_id}'.")
        return result.output
