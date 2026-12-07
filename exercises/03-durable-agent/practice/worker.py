"""Challenge 03: Temporal Worker for the Durable Vendor Onboarding Agent.

Practice workspace: wire `PydanticAIPlugin` on the Temporal Client and
`AgentPlugin(agent)` on the Temporal Worker so model calls and ERP tool calls
execute as durable Temporal Activities.
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import os

from pydantic_ai.durable_exec.temporal import AgentPlugin, PydanticAIPlugin
from temporalio.client import Client
from temporalio.worker import Worker

from workflow import (
    DEFAULT_TEMPORAL_ADDRESS,
    TASK_QUEUE,
    VendorOnboardingWorkflow,
    onboarding_agent,
)


async def main() -> None:
    temporal_address = os.environ.get("TEMPORAL_ADDRESS", DEFAULT_TEMPORAL_ADDRESS)

    # TODO 3: Connect to Temporal with `plugins=[PydanticAIPlugin()]`, then create
    # and run a Worker on `TASK_QUEUE` with:
    #   workflows=[VendorOnboardingWorkflow],
    #   plugins=[AgentPlugin(onboarding_agent)],
    #   activity_executor=ThreadPoolExecutor(max_workers=10),
    #
    # Example structure:
    #   client = await Client.connect(temporal_address, plugins=[PydanticAIPlugin()])
    #   with ThreadPoolExecutor(max_workers=10) as executor:
    #       worker = Worker(
    #           client,
    #           task_queue=TASK_QUEUE,
    #           workflows=[VendorOnboardingWorkflow],
    #           plugins=[AgentPlugin(onboarding_agent)],
    #           activity_executor=executor,
    #       )
    #       print(f"Worker listening on task queue '{TASK_QUEUE}' ({temporal_address})...", flush=True)
    #       await worker.run()
    raise NotImplementedError(
        "TODO 3: Connect Client with PydanticAIPlugin() and run Worker with AgentPlugin(onboarding_agent) in worker.py."
    )


if __name__ == "__main__":
    asyncio.run(main())
