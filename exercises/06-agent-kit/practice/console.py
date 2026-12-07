"""Challenge 06 (Bonus): Built-in Temporal Agent Kit FastAPI + Svelte Web Console."""

from __future__ import annotations

import os

from fastapi import FastAPI
from temporal_agent_kit.ui import packaged_ui_dist
from temporal_agent_kit.web import AgentRegistration, create_agent_kit_app
import uvicorn

from workflow import (
    AGENT_KEY,
    AGENT_WORKFLOW_TYPE,
    DEFAULT_TEMPORAL_ADDRESS,
    TASK_QUEUE,
)

DEFAULT_CONSOLE_HOST = "0.0.0.0"
DEFAULT_CONSOLE_PORT = 8081


def build_console_app() -> FastAPI:
    """Create the Agent Kit Web Console FastAPI app pre-registered with VendorOnboardingAgent."""
    os.environ.setdefault("TEMPORAL_ADDRESS", DEFAULT_TEMPORAL_ADDRESS)
    registration = AgentRegistration(
        key=AGENT_KEY,
        workflow_type=AGENT_WORKFLOW_TYPE,
        task_queue=TASK_QUEUE,
        label="Vendor Onboarding Agent",
        description=(
            "Durable Pydantic AI vendor contracting agent with declarative "
            "ToolApprovalPolicy and live event streaming."
        ),
    )
    return create_agent_kit_app(
        registrations=[registration],
        static_dir=packaged_ui_dist(),
    )


def main() -> None:
    host = os.environ.get("AGENT_CONSOLE_HOST", DEFAULT_CONSOLE_HOST)
    port = int(os.environ.get("AGENT_CONSOLE_PORT", str(DEFAULT_CONSOLE_PORT)))
    print(
        f"Starting Temporal Agent Kit Web Console on http://{host}:{port} ...",
        flush=True,
    )
    uvicorn.run(build_console_app(), host=host, port=port)


if __name__ == "__main__":
    main()
