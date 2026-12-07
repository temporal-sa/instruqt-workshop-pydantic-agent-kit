"""Challenge 05: Legal Counsel CLI helper for querying and signaling VendorOnboardingWorkflow."""

from __future__ import annotations

import argparse
import asyncio
import json
import os

from pydantic_ai.durable_exec.temporal import PydanticAIPlugin
from temporalio.client import Client

from workflow import (
    DEFAULT_TEMPORAL_ADDRESS,
    LegalDecision,
    VendorOnboardingWorkflow,
)


async def query_status(workflow_id: str) -> dict[str, object]:
    temporal_address = os.environ.get("TEMPORAL_ADDRESS", DEFAULT_TEMPORAL_ADDRESS)
    client = await Client.connect(temporal_address, plugins=[PydanticAIPlugin()])
    handle = client.get_workflow_handle(workflow_id)
    context = await handle.query(VendorOnboardingWorkflow.get_approval_context)
    print(json.dumps(context, indent=2), flush=True)
    return context


async def send_decision(
    workflow_id: str,
    *,
    approved: bool,
    reviewer: str,
    notes: str,
) -> None:
    temporal_address = os.environ.get("TEMPORAL_ADDRESS", DEFAULT_TEMPORAL_ADDRESS)
    client = await Client.connect(temporal_address, plugins=[PydanticAIPlugin()])
    handle = client.get_workflow_handle(workflow_id)
    decision = LegalDecision(approved=approved, reviewer=reviewer, notes=notes)
    await handle.signal(VendorOnboardingWorkflow.submit_legal_decision, decision)
    action = "APPROVED" if approved else "REJECTED"
    print(
        f"Sent Legal Counsel signal ({action}) to workflow '{workflow_id}' as {reviewer}.",
        flush=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Query approval context or send a Legal Counsel decision signal."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    status_parser = subparsers.add_parser("status", help="Query get_approval_context on a workflow")
    status_parser.add_argument("workflow_id", help="Target Temporal Workflow ID")

    for cmd in ("approve", "reject"):
        sub = subparsers.add_parser(cmd, help=f"Send submit_legal_decision ({cmd}) signal")
        sub.add_argument("workflow_id", help="Target Temporal Workflow ID")
        sub.add_argument(
            "--reviewer",
            default="general-counsel@vendorgate.io",
            help="Legal Counsel reviewer identity",
        )
        sub.add_argument(
            "--notes",
            default="",
            help="Optional legal review notes",
        )

    args = parser.parse_args()
    if args.command == "status":
        asyncio.run(query_status(args.workflow_id))
    else:
        asyncio.run(
            send_decision(
                args.workflow_id,
                approved=(args.command == "approve"),
                reviewer=args.reviewer,
                notes=args.notes,
            )
        )


if __name__ == "__main__":
    main()
