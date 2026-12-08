"""Challenge 03: Temporal Worker for the Durable Vendor Onboarding Agent.

Practice workspace: the Worker boilerplate is already wired — just register
`PydanticAIPlugin()` on the Temporal Client and `AgentPlugin(agent)` on the Worker.
"""

from __future__ import annotations

import asyncio
import os

from pydantic_ai.durable_exec.temporal import AgentPlugin, PydanticAIPlugin  # noqa: F401
from temporalio.client import Client
from temporalio.worker import Worker

from agent import agent
from workflow import DEFAULT_TEMPORAL_ADDRESS, TASK_QUEUE, VendorOnboardingWorkflow


async def main() -> None:
    temporal_address = os.environ.get("TEMPORAL_ADDRESS", DEFAULT_TEMPORAL_ADDRESS)

    # TODO 3a: Register `PydanticAIPlugin()` in `plugins=[...]` on the Client.
    # API shape:
    #   PydanticAIPlugin() -> ClientPlugin  (configures Pydantic payload serialization & sandbox)
    #   await Client.connect(target_host: str, *, plugins: Sequence[ClientPlugin] = ()) -> Client
    client = await Client.connect(
        temporal_address,
        plugins=[],
    )

    # TODO 3b: Register `AgentPlugin(agent)` in `plugins=[...]` on the Worker.
    # API shape:
    #   AgentPlugin(agent: AbstractAgent[Any, Any]) -> WorkerPlugin
    #     (auto-registers the agent's model_request and call_tool Temporal Activities)
    #   Worker(client: Client, *, task_queue: str, workflows: Sequence[type], plugins: Sequence[WorkerPlugin])
    worker = Worker(
        client,
        task_queue=TASK_QUEUE,
        workflows=[VendorOnboardingWorkflow],
        plugins=[],
    )
    print(
        f"Worker listening on task queue '{TASK_QUEUE}' ({temporal_address})...",
        flush=True,
    )
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
