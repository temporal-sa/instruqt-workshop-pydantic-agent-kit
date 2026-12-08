"""Challenge 06 (Bonus): Temporal Worker for the Agent Kit Vendor Onboarding Agent."""

from __future__ import annotations

import asyncio
import os
from typing import Any

from pydantic_ai.durable_exec.temporal import AgentPlugin, PydanticAIPlugin
from temporal_agent_kit.plugin import AgentKitPlugin
from temporalio.client import Client
from temporalio.worker import Worker

from agent import AGENT_KIT_TOOLS, get_vendor_agent
from workflow import DEFAULT_TEMPORAL_ADDRESS, TASK_QUEUE, VendorOnboardingAgent


def build_client_plugins() -> list[Any]:
    """Register PydanticAIPlugin first and AgentKitPlugin LAST on the Temporal Client.

    API shapes:
      PydanticAIPlugin() -> ClientPlugin
      AgentKitPlugin(
          *,
          tools: Sequence[Callable[..., Any]] = (),
      ) -> ClientPlugin

    TODO 3:
    Return `[PydanticAIPlugin(), AgentKitPlugin(tools=AGENT_KIT_TOOLS)]`.
    CRITICAL: `AgentKitPlugin` MUST be registered LAST after `PydanticAIPlugin()` so
    Agent Kit's data converter and activity registrations compose cleanly.
    """
    raise NotImplementedError(
        "TODO 3: Return [PydanticAIPlugin(), AgentKitPlugin(tools=AGENT_KIT_TOOLS)] "
        "(AgentKitPlugin MUST be registered LAST)."
    )


async def main() -> None:
    temporal_address = os.environ.get("TEMPORAL_ADDRESS", DEFAULT_TEMPORAL_ADDRESS)
    vendor_agent = get_vendor_agent()

    client = await Client.connect(
        temporal_address,
        plugins=build_client_plugins(),
    )

    worker = Worker(
        client,
        task_queue=TASK_QUEUE,
        workflows=[VendorOnboardingAgent],
        plugins=[AgentPlugin(vendor_agent)],
    )
    print(
        f"Agent Kit Worker listening on task queue '{TASK_QUEUE}' ({temporal_address})...",
        flush=True,
    )
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
