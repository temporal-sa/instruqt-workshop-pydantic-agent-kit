"""Challenge 03: Thin Temporal Workflow wrapper around `agent.py`."""

from __future__ import annotations

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from agent import OnboardingDecision, agent

DEFAULT_TEMPORAL_ADDRESS = "localhost:7233"
TASK_QUEUE = "vendor-onboarding"


@workflow.defn(failure_exception_types=[NotImplementedError])
class VendorOnboardingWorkflow:
    """Clean Temporal Workflow wrapper around the existing Pydantic AI agent."""

    @workflow.run
    async def run(self, vendor_id: str) -> OnboardingDecision:
        # TODO 2: Invoke the durable `agent` imported from `agent.py` and return `result.output`.
        # API shape:
        #   await agent.run(user_prompt: str) -> AgentRunResult[OnboardingDecision]
        #     - Inside a Temporal Workflow, `TemporalDurability` intercepts every LLM
        #       turn and `@agent.tool_plain` call and executes it as a Temporal Activity.
        #     - result.output: OnboardingDecision (vendor_id, status, po_number, erp_record_id, summary)
        #
        # Example:
        #   result = await agent.run(f"Please onboard vendor '{vendor_id}'.")
        #   return result.output
        raise NotImplementedError(
            "TODO 2: Call `await agent.run(f\"Please onboard vendor '{vendor_id}'.\")` "
            "and return `result.output` in workflow.py."
        )
