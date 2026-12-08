"""Challenge 06 (Bonus): Thin Temporal Agent Kit Workflow wrapper around `agent.py`.

Practice workspace: replaces Challenge 05's manual Signal/Query/wait_condition
plumbing with a declarative `ToolApprovalPolicy` and `@agent.defn`.
"""

from __future__ import annotations

from temporalio import workflow
from temporalio.contrib.workflow_streams import WorkflowStream

with workflow.unsafe.imports_passed_through():
    from pydantic import BaseModel
    from pydantic_ai.messages import ModelMessage
    from temporal_agent_kit import AgentWorkflowRunner, agent
    from temporal_agent_kit.agent_protocol import AgentConfig, MidTurn, ToolApprovalPolicy
    from temporal_agent_kit.ai_sdks.pydantic_ai import KitDeps

    from agent import get_vendor_agent

DEFAULT_TEMPORAL_ADDRESS = "localhost:7233"
TASK_QUEUE = "vendor-onboarding-agent-kit"
AGENT_KEY = "vendor-onboarding"
AGENT_WORKFLOW_TYPE = "VendorOnboardingAgent"


class AskMessage(BaseModel):
    """User message requesting vendor vetting, contract review, and onboarding."""

    text: str


class OnboardingReply(BaseModel):
    """Agent reply summarizing the vendor onboarding outcome."""

    text: str


def build_approval_policy() -> ToolApprovalPolicy:
    """Declarative approval policy: auto-approve read-only tools, gate destructive tools.

    API shape:
      ToolApprovalPolicy(
          *,
          auto_approve_inherently_safe: bool = False,
          auto_approve_tools: frozenset[str] = frozenset(),
          dangerously_skip_all_approvals: bool = False,
          auto_mode_enabled: bool = False,
      )

    TODO 2:
    Return `ToolApprovalPolicy(auto_approve_inherently_safe=True)` so read-only
    tools (`check_vendor_compliance`, `review_contract`) execute automatically while
    side-effecting tools (`provision_vendor`, `sync_to_erp`) pause for human approval
    in the Agent Kit Web Console.
    """
    raise NotImplementedError(
        "TODO 2: Return ToolApprovalPolicy(auto_approve_inherently_safe=True)."
    )


@agent.defn(name=AGENT_WORKFLOW_TYPE)
class VendorOnboardingAgent:
    """Durable Temporal Agent Kit workflow wrapping `agent.py` with declarative approvals."""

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
