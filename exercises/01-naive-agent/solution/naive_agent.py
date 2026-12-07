"""Challenge 01: Meet the Naive Agent (No Temporal, No Agent SDK).

A plain-Python `while True` agentic loop using the standard `openai` SDK.
Everything lives in local memory inside a single Python process:
- No durable state across crashes
- No automatic retries on transient downstream failures
- No protection against re-running side-effecting tool calls on retry
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any

import httpx
from openai import OpenAI

DEFAULT_ERP_URL = "http://localhost:8090"
DEFAULT_MODEL = "gemini-4-hydrogen"
GEMINI_OPENAI_COMPAT_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

SYSTEM_PROMPT = """You are the VendorGate Corporate Vendor Contracting & Onboarding Agent.
To onboard a vendor, follow these steps in order using the provided tools:
1. Call check_vendor_compliance to verify the vendor's compliance profile.
2. Call review_contract to inspect the vendor's contract clauses against the legal playbook.
3. Call provision_vendor to create the vendor account and reserve the Purchase Order budget hold.
4. Call sync_to_erp with the vendor_id and returned po_number to finalize onboarding in the ERP.
5. Once all steps succeed, provide a concise onboarding summary including the PO number and ERP record ID.
"""

TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "check_vendor_compliance",
            "description": "Check a vendor's compliance profile, certifications, and sanctions status.",
            "parameters": {
                "type": "object",
                "properties": {
                    "vendor_id": {"type": "string", "description": "The vendor slug (e.g. 'acme-cloud')."},
                },
                "required": ["vendor_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "review_contract",
            "description": "Retrieve the vendor's contract metadata, clauses, and corporate legal playbook.",
            "parameters": {
                "type": "object",
                "properties": {
                    "vendor_id": {"type": "string", "description": "The vendor slug (e.g. 'acme-cloud')."},
                },
                "required": ["vendor_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "provision_vendor",
            "description": "Provision the vendor account and reserve the Purchase Order budget hold.",
            "parameters": {
                "type": "object",
                "properties": {
                    "vendor_id": {"type": "string", "description": "The vendor slug (e.g. 'acme-cloud')."},
                },
                "required": ["vendor_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "sync_to_erp",
            "description": "Sync the provisioned vendor and PO number into the downstream ERP system of record.",
            "parameters": {
                "type": "object",
                "properties": {
                    "vendor_id": {"type": "string", "description": "The vendor slug (e.g. 'acme-cloud')."},
                    "po_number": {"type": "string", "description": "The PO number returned by provision_vendor."},
                },
                "required": ["vendor_id", "po_number"],
            },
        },
    },
]


def build_openai_client() -> tuple[OpenAI, str]:
    """Create an OpenAI-compatible client from environment variables."""
    base_url = os.environ.get("OPENAI_BASE_URL", "").strip()
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()

    if base_url and api_key:
        model = (
            os.environ.get("LLM_MODEL", "").strip()
            or os.environ.get("OPENAI_MODEL", "").strip()
            or DEFAULT_MODEL
        )
        return OpenAI(base_url=base_url, api_key=api_key), model

    if gemini_key:
        model = os.environ.get("LLM_MODEL", "").strip() or DEFAULT_MODEL
        return OpenAI(base_url=GEMINI_OPENAI_COMPAT_URL, api_key=gemini_key), model

    raise RuntimeError(
        "No LLM credentials configured. Set either:\n"
        "  1) OPENAI_BASE_URL and OPENAI_API_KEY (Instruqt LiteLLM gateway)\n"
        "  2) GEMINI_API_KEY (direct Google Gemini on your local laptop)"
    )


def execute_tool(erp_url: str, name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Invoke a VendorGate Mock ERP endpoint over HTTP."""
    with httpx.Client(base_url=erp_url, timeout=15.0) as http:
        if name == "check_vendor_compliance":
            resp = http.get(f"/vendors/{args['vendor_id']}/compliance")
        elif name == "review_contract":
            resp = http.get(f"/vendors/{args['vendor_id']}/contract")
        elif name == "provision_vendor":
            resp = http.post(f"/vendors/{args['vendor_id']}/provision", json={})
        elif name == "sync_to_erp":
            resp = http.post(
                "/erp/sync",
                json={
                    "vendor_id": args["vendor_id"],
                    "po_number": args.get("po_number", ""),
                },
            )
        else:
            raise ValueError(f"Unknown tool: {name}")

        # Naive error handling: any 4xx/5xx crashes the entire Python process immediately.
        resp.raise_for_status()
        return resp.json()


def run_onboarding(vendor_id: str) -> str:
    """Run the plain-Python `while True` agentic onboarding loop."""
    erp_url = os.environ.get("VENDORGATE_URL", DEFAULT_ERP_URL).rstrip("/")
    client, model = build_openai_client()

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Please onboard vendor '{vendor_id}'."},
    ]

    print(f"=== VendorGate Naive Agent (model={model}, erp={erp_url}) ===")
    print(f"Starting onboarding for vendor: {vendor_id}\n")

    turn = 0
    while True:
        turn += 1
        print(f"[Turn {turn}] Calling LLM...")
        response = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=TOOLS,
        )
        message = response.choices[0].message

        if not message.tool_calls:
            final_text = message.content or ""
            print(f"\n=== Onboarding Complete ({turn} LLM turns) ===")
            print(final_text)
            return final_text

        messages.append(message.model_dump(exclude_none=True))

        for tool_call in message.tool_calls:
            tool_name = tool_call.function.name
            tool_args = json.loads(tool_call.function.arguments or "{}")
            print(f"  -> Tool call: {tool_name}({json.dumps(tool_args)})")

            tool_result = execute_tool(erp_url, tool_name, tool_args)
            print(f"  <- Result:    {json.dumps(tool_result)}")

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "name": tool_name,
                    "content": json.dumps(tool_result),
                }
            )


def main() -> None:
    vendor_id = sys.argv[1] if len(sys.argv) > 1 else "acme-cloud"
    run_onboarding(vendor_id)


if __name__ == "__main__":
    main()
