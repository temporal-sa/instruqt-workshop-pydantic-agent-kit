"""Challenge 05: CLI Starter for the HITL-Gated Vendor Onboarding Workflow."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time

from pydantic_ai.durable_exec.temporal import PydanticAIPlugin
from temporalio.client import Client, WorkflowFailureError

from workflow import (
    DEFAULT_APPROVAL_TIMEOUT_SECONDS,
    DEFAULT_ERP_URL,
    DEFAULT_TEMPORAL_ADDRESS,
    TASK_QUEUE,
    VendorOnboardingWorkflow,
)


async def start_onboarding(
    vendor_id: str,
    *,
    workflow_id: str | None = None,
    approval_timeout_seconds: int = DEFAULT_APPROVAL_TIMEOUT_SECONDS,
    wait: bool = True,
) -> str:
    temporal_address = os.environ.get("TEMPORAL_ADDRESS", DEFAULT_TEMPORAL_ADDRESS)
    erp_url = os.environ.get("VENDORGATE_URL", DEFAULT_ERP_URL).rstrip("/")
    wf_id = workflow_id or f"vendor-onboarding-{vendor_id}-{int(time.time())}"

    client = await Client.connect(
        temporal_address,
        plugins=[PydanticAIPlugin()],
    )

    handle = await client.start_workflow(
        VendorOnboardingWorkflow.run,
        args=[vendor_id, erp_url, approval_timeout_seconds],
        id=wf_id,
        task_queue=TASK_QUEUE,
    )

    print("=== Started VendorOnboardingWorkflow ===", flush=True)
    print(f"Workflow ID      : {handle.id}", flush=True)
    print(f"Run ID           : {handle.result_run_id}", flush=True)
    print(f"Vendor           : {vendor_id}", flush=True)
    print(f"Approval Timeout : {approval_timeout_seconds}s", flush=True)
    print(f"Task Queue       : {TASK_QUEUE}", flush=True)
    print(f"Temporal UI      : http://localhost:8233/namespaces/default/workflows/{handle.id}", flush=True)

    if wait:
        print("\nWaiting for durable workflow to complete...", flush=True)
        try:
            decision = await handle.result()
        except WorkflowFailureError as err:
            cause = err.cause
            root = getattr(cause, "cause", None) or cause or err
            print("\n=== Workflow Failed ===", flush=True)
            print(f"Workflow ID : {handle.id}", flush=True)
            print(f"Error       : {root}", flush=True)
            sys.exit(1)

        print("\n=== Structured OnboardingDecision ===", flush=True)
        print(decision.model_dump_json(indent=2), flush=True)

    return handle.id


def main() -> None:
    parser = argparse.ArgumentParser(description="Start a HITL-gated VendorOnboardingWorkflow.")
    parser.add_argument("vendor_id", nargs="?", default="hyperion-ai", help="Vendor ID to onboard")
    parser.add_argument("--workflow-id", default=None, help="Optional explicit Temporal Workflow ID")
    parser.add_argument(
        "--approval-timeout",
        type=int,
        default=DEFAULT_APPROVAL_TIMEOUT_SECONDS,
        help="Legal Counsel approval timeout in seconds (default: 300)",
    )
    parser.add_argument(
        "--no-wait",
        action="store_true",
        help="Start the workflow and return immediately without waiting for completion",
    )
    args = parser.parse_args()
    asyncio.run(
        start_onboarding(
            args.vendor_id,
            workflow_id=args.workflow_id,
            approval_timeout_seconds=args.approval_timeout,
            wait=not args.no_wait,
        )
    )


if __name__ == "__main__":
    main()
