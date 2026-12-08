"""Challenge 02: Adopt Pydantic AI (Still Fragile — No Temporal Yet).

Practice workspace: starts directly from Challenge 01's working naive agent.
Notice that the four ERP tool functions (`check_vendor_compliance`,
`review_contract`, `provision_vendor`, `sync_to_erp`) are ALREADY written — you
will NOT touch a single line of their API call code!

Instead, follow the four inline TODOs to:
1. Define `OnboardingDecision` and instantiate a Pydantic AI `Agent`
2. Decorate the four existing tool functions with `@agent.tool_plain`
3. Delete the manual `TOOLS` JSON schema, `TOOL_FUNCS`, `build_gemini_client()`,
   and `while True` loop — replacing `run_onboarding()` with `await agent.run(...)`
4. Print the validated `OnboardingDecision` JSON in `main()`
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import json
import os
import sys
from typing import Any, Literal  # noqa: F401 (used by OnboardingDecision)

import httpx
# TODO 1: Replace the `google.genai` imports below with Pydantic AI:
#   from pydantic import BaseModel
#   from pydantic_ai import Agent
#   from vendorgate import build_model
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
5. Return a structured OnboardingDecision containing the vendor_id, status, po_number,
   erp_record_id, and a concise summary.
"""


# TODO 1 (continued): Define `OnboardingDecision(BaseModel)` and instantiate `agent`.
# API shapes:
#   OnboardingDecision(BaseModel):
#     - vendor_id: str
#     - status: Literal["approved", "rejected", "escalated"]
#     - po_number: str | None = None
#     - erp_record_id: str | None = None
#     - summary: str
#   build_model() -> Model
#   Agent(
#       model: Model,
#       *,
#       output_type: type[OutputT],
#       system_prompt: str,
#   ) -> Agent[None, OutputT]
#
# class OnboardingDecision(BaseModel):
#     """Structured onboarding result validated by Pydantic AI."""
#
#     vendor_id: str
#     status: Literal["approved", "rejected", "escalated"]
#     po_number: str | None = None
#     erp_record_id: str | None = None
#     summary: str
#
#
# agent: Agent[None, OnboardingDecision] = Agent(
#     build_model(),
#     output_type=OnboardingDecision,
#     system_prompt=SYSTEM_PROMPT,
# )


def get_erp_url() -> str:
    """Resolve the VendorGate Mock ERP base URL from environment or local default."""
    return os.environ.get("VENDORGATE_URL", DEFAULT_ERP_URL).rstrip("/")


async def erp_get(path: str) -> dict[str, Any]:
    """Perform a GET request against VendorGate Mock ERP."""
    print(f"  -> GET  {path}", flush=True)
    async with httpx.AsyncClient(base_url=get_erp_url(), timeout=15.0) as http:
        resp = await http.get(path)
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
        resp.raise_for_status()
        data = resp.json()
    print(f"  <- {resp.status_code}  {json.dumps(data)}", flush=True)
    return data


# TODO 2: Add `@agent.tool_plain` directly above each of these four existing functions.
# API shape:
#   @agent.tool_plain  # registers a plain function (no RunContext parameter);
#                      # tool name, JSON parameter schema, and description are
#                      # derived automatically from the function signature & docstring.
# Do NOT rewrite any of the API calls!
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


# TODO 3: Delete TOOL_FUNCS, TOOLS, _normalize_gateway_base_url, and build_gemini_client —
# Pydantic AI handles tool schemas, dispatch, and model construction automatically!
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


async def run_onboarding(vendor_id: str) -> Any:
    """TODO 3 (continued): Replace the manual `while True` loop below with `agent.run(...)`.

    API shape:
      await agent.run(user_prompt: str) -> AgentRunResult[OnboardingDecision]
        - result.output: OnboardingDecision  (validated structured output)
        - result.usage: RunUsage             (request_tokens, response_tokens, total_tokens)

    Example:
        print(f"=== VendorGate Pydantic AI Agent (erp={get_erp_url()}) ===")
        print(f"Starting onboarding for vendor: {vendor_id}\\n")
        result = await agent.run(f"Please onboard vendor '{vendor_id}'.")
        return result.output
    """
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
    # TODO 4: Capture `decision: OnboardingDecision = asyncio.run(run_onboarding(vendor_id))`
    # API shape:
    #   decision.model_dump_json(indent: int | None = None) -> str
    # Print:
    #   print("\n=== Structured OnboardingDecision ===")
    #   print(decision.model_dump_json(indent=2))
    asyncio.run(run_onboarding(vendor_id))


if __name__ == "__main__":
    main()
