"""Challenge 03: Temporal Worker for the Durable Vendor Onboarding Agent.

Reference solution: wires `PydanticAIPlugin` on the Temporal Client and
`AgentPlugin(agent)` on the Temporal Worker.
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

    client = await Client.connect(
        temporal_address,
        plugins=[PydanticAIPlugin()],
    )

    with ThreadPoolExecutor(max_workers=10) as executor:
        worker = Worker(
            client,
            task_queue=TASK_QUEUE,
            workflows=[VendorOnboardingWorkflow],
            plugins=[AgentPlugin(onboarding_agent)],
            activity_executor=executor,
        )
        print(
            f"Worker listening on task queue '{TASK_QUEUE}' ({temporal_address})...",
            flush=True,
        )
        await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
