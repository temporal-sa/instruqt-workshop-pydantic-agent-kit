"""Challenge 01: Meet the Naive Agent (No Temporal, No Agent SDK).

A plain-Python `while True` agentic loop using the Google GenAI SDK (`google-genai`).
The four ERP tool functions are already clean, standalone async methods — the rest
of the file is hand-rolled tool schema JSON, client setup, and a manual turn loop.
Everything lives in local memory inside a single Python process:
- No durable state across crashes
- No automatic retries on transient downstream failures
- No protection against re-running side-effecting tool calls on retry
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import json
import os
import sys
from typing import Any

import httpx
from google import genai
from google.genai import types

DEFAULT_ERP_URL = "http://localhost:8090"
DEFAULT_MODEL = "gemini-4-hydrogen"

SYSTEM_PROMPT = """You are the VendorGate Corporate Vendor Contracting & Onboarding Agent.
To onboard a vendor, follow these steps in order using your tools:
1. Call check_vendor_compliance to verify the vendor's compliance profile.
2. Call review_contract to inspect the vendor's contract clauses against the legal playbook.
3. Call provision_vendor to create the vendor account and reserve the Purchase Order budget hold.
4. Call sync_to_erp with the vendor_id and returned po_number to finalize onboarding in the ERP.
5. Once all steps succeed, provide a concise onboarding summary including the PO number and ERP record ID.
"""


def get_erp_url() -> str:
    """Resolve the VendorGate Mock ERP base URL from environment or local default."""
    return os.environ.get("VENDORGATE_URL", DEFAULT_ERP_URL).rstrip("/")


async def erp_get(path: str) -> dict[str, Any]:
    """Perform a GET request against VendorGate Mock ERP."""
    print(f"  -> GET  {path}", flush=True)
    async with httpx.AsyncClient(base_url=get_erp_url(), timeout=15.0) as http:
        resp = await http.get(path)
        # Naive error handling: any 4xx/5xx crashes the entire Python process immediately.
        resp.raise_for_status()
        data = resp.json()
    print(f"  <- {resp.status_code}  {json.dumps(data)}", flush=True)
    return data


async def erp_post(path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """Perform a POST request against VendorGate Mock ERP."""
    body = payload or {}
    print(f"  -> POST {path} {json.dumps(body)}", flush=True)
    async with httpx.AsyncClient(base_url=get_erp_url(), timeout=15.0) as http:
        resp = await http.post(path, json=body)
        # Naive error handling: any 4xx/5xx crashes the entire Python process immediately.
        resp.raise_for_status()
        data = resp.json()
    print(f"  <- {resp.status_code}  {json.dumps(data)}", flush=True)
    return data


async def check_vendor_compliance(vendor_id: str) -> dict[str, Any]:
    """Check a vendor's compliance profile, certifications, and sanctions status."""
    return await erp_get(f"/vendors/{vendor_id}/compliance")


async def review_contract(vendor_id: str) -> dict[str, Any]:
    """Retrieve the vendor's contract clauses and corporate legal playbook."""
    return await erp_get(f"/vendors/{vendor_id}/contract")


async def provision_vendor(vendor_id: str) -> dict[str, Any]:
    """Provision the vendor account and reserve the Purchase Order budget hold."""
    return await erp_post(f"/vendors/{vendor_id}/provision")


async def sync_to_erp(vendor_id: str, po_number: str) -> dict[str, Any]:
    """Sync the provisioned vendor and PO number into the downstream ERP."""
    return await erp_post(
        "/erp/sync",
        {"vendor_id": vendor_id, "po_number": po_number},
    )


TOOL_FUNCS: dict[str, Callable[..., Awaitable[dict[str, Any]]]] = {
    "check_vendor_compliance": check_vendor_compliance,
    "review_contract": review_contract,
    "provision_vendor": provision_vendor,
    "sync_to_erp": sync_to_erp,
}

TOOLS = [
    types.Tool(
        function_declarations=[
            types.FunctionDeclaration(
                name="check_vendor_compliance",
                description="Check a vendor's compliance profile, certifications, and sanctions status.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "vendor_id": types.Schema(
                            type=types.Type.STRING,
                            description="The vendor slug (e.g. 'acme-cloud').",
                        ),
                    },
                    required=["vendor_id"],
                ),
            ),
            types.FunctionDeclaration(
                name="review_contract",
                description="Retrieve the vendor's contract clauses and corporate legal playbook.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "vendor_id": types.Schema(
                            type=types.Type.STRING,
                            description="The vendor slug (e.g. 'acme-cloud').",
                        ),
                    },
                    required=["vendor_id"],
                ),
            ),
            types.FunctionDeclaration(
                name="provision_vendor",
                description="Provision the vendor account and reserve the Purchase Order budget hold.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "vendor_id": types.Schema(
                            type=types.Type.STRING,
                            description="The vendor slug (e.g. 'acme-cloud').",
                        ),
                    },
                    required=["vendor_id"],
                ),
            ),
            types.FunctionDeclaration(
                name="sync_to_erp",
                description="Sync the provisioned vendor and PO number into the downstream ERP.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "vendor_id": types.Schema(
                            type=types.Type.STRING,
                            description="The vendor slug (e.g. 'acme-cloud').",
                        ),
                        "po_number": types.Schema(
                            type=types.Type.STRING,
                            description="The PO number returned by provision_vendor.",
                        ),
                    },
                    required=["vendor_id", "po_number"],
                ),
            ),
        ]
    )
]


def _normalize_gateway_base_url(url: str) -> str:
    """Strip an OpenAI-style trailing `/v1` suffix so Google GenAI calls `/v1beta/...`."""
    cleaned = url.strip().rstrip("/")
    if cleaned.endswith("/v1"):
        cleaned = cleaned[:-3]
    return cleaned


def build_gemini_client() -> tuple[genai.Client, str]:
    """Create a Google GenAI client from environment variables."""
    gateway_url = (
        os.environ.get("GOOGLE_GEMINI_BASE_URL", "").strip()
        or os.environ.get("OPENAI_BASE_URL", "").strip()
    )
    gateway_key = (
        os.environ.get("OPENAI_API_KEY", "").strip()
        or os.environ.get("GEMINI_API_KEY", "").strip()
    )
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()

    if gateway_url and gateway_key:
        model = (
            os.environ.get("LLM_MODEL", "").strip()
            or os.environ.get("OPENAI_MODEL", "").strip()
            or DEFAULT_MODEL
        )
        base_url = _normalize_gateway_base_url(gateway_url)
        client = genai.Client(
            api_key=gateway_key,
            http_options=types.HttpOptions(
                base_url=base_url,
                headers={"x-goog-api-key": gateway_key},
            ),
        )
        return client, model

    if gemini_key:
        model = os.environ.get("LLM_MODEL", "").strip() or DEFAULT_MODEL
        return genai.Client(api_key=gemini_key), model

    raise RuntimeError(
        "No LLM credentials configured. Set either:\n"
        "  1) OPENAI_BASE_URL and OPENAI_API_KEY (Instruqt LiteLLM gateway)\n"
        "  2) GEMINI_API_KEY (direct Google Gemini on your local laptop)"
    )


async def run_onboarding(vendor_id: str) -> str:
    """Run the plain-Python `while True` agentic onboarding loop using Google GenAI."""
    erp_url = get_erp_url()
    client, model = build_gemini_client()

    contents: list[types.Content] = [
        types.Content(
            role="user",
            parts=[types.Part.from_text(text=f"Please onboard vendor '{vendor_id}'.")],
        )
    ]

    print(f"=== VendorGate Naive Agent (model={model}, erp={erp_url}) ===")
    print(f"Starting onboarding for vendor: {vendor_id}\n")

    turn = 0
    while True:
        turn += 1
        print(f"[Turn {turn}] Calling Gemini...")
        response = client.models.generate_content(
            model=model,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                tools=TOOLS,
            ),
        )

        if response.candidates and response.candidates[0].content:
            contents.append(response.candidates[0].content)

        function_calls = response.function_calls or []
        if not function_calls:
            final_text = response.text or ""
            print(f"\n=== Onboarding Complete ({turn} LLM turns) ===")
            print(final_text)
            return final_text

        response_parts: list[types.Part] = []
        for fc in function_calls:
            tool_name = fc.name or ""
            tool_args = dict(fc.args or {})
            print(f"  -> Tool call: {tool_name}({json.dumps(tool_args)})")

            tool_fn = TOOL_FUNCS.get(tool_name)
            if tool_fn is None:
                raise ValueError(f"Unknown tool: {tool_name}")
            tool_result = await tool_fn(**tool_args)

            response_parts.append(
                types.Part.from_function_response(
                    name=tool_name,
                    response=tool_result,
                )
            )

        contents.append(types.Content(role="user", parts=response_parts))


def main() -> None:
    vendor_id = sys.argv[1] if len(sys.argv) > 1 else "acme-cloud"
    asyncio.run(run_onboarding(vendor_id))


if __name__ == "__main__":
    main()
