# Challenge 01: Meet the Naive Agent (No Temporal, No Agent SDK)

**Goal:** Run a plain-Python `while True` agentic loop against the local VendorGate Mock ERP service, watch it succeed when healthy, then trigger an ERP outage to witness lost LLM work and duplicate vendor provisioning on retry.

No code edits are required in this challenge. Focus on observing what happens under the hood before we introduce Pydantic AI or Temporal.

## Step 1: Start the local services

In the [button label="ERP"](tab-2) tab, start the VendorGate Mock ERP & Compliance service (port `8090`):

```bash,run
uv run python -m vendorgate.erp_service
```

In the [button label="Server"](tab-1) tab, start the Temporal dev server:

```bash,run
temporal server start-dev --ip 0.0.0.0 --ui-ip 0.0.0.0 --db-filename /root/temporal.db
```

Open the [button label="Temporal UI"](tab-5) tab to confirm it loads cleanly (it will be empty for now — we'll add Temporal in Challenge 03).

> [!IMPORTANT]
> Leave both services running for the entire workshop. The terminal tabs attach to persistent `tmux` sessions, so anything you start here stays alive across challenges.

## Step 2: Run the naive agent (happy path)

Skim `01-naive-agent/practice/agent.py` in the [button label="Editor"](tab-0) tab. Notice how the file is structured:
- The four ERP tool methods (`check_vendor_compliance`, `review_contract`, `provision_vendor`, `sync_to_erp`) are already clean, standalone async functions — you will carry these exact four methods untouched through the entire workshop!
- Everything else is plain-Python boilerplate: hand-written JSON tool schemas (`TOOLS`), client setup (`build_gemini_client`), and a `while True` turn loop using the Google GenAI Python SDK (`google-genai`) — zero Temporal, zero agent framework.

In the [button label="CLI"](tab-4) tab, onboard our standard compliant vendor (`acme-cloud`):

```bash,run
uv run python exercises/01-naive-agent/practice/agent.py acme-cloud
```

Watch the agent execute four sequential tool calls (`check_vendor_compliance` -> `review_contract` -> `provision_vendor` -> `sync_to_erp`) and print a final onboarding summary.

Inspect the ERP audit ledger in the [button label="CLI"](tab-4) tab:

```bash,run
curl -s http://localhost:8090/audit | jq
```

Confirm `"provision_count": 1` and `"erp_sync_successes": 1` for `acme-cloud`.

## Step 3: Trigger an ERP outage and watch it break

Reset the audit ledger and enable chaos mode (so `POST /erp/sync` returns `503 Service Unavailable`) in the [button label="CLI"](tab-4) tab:

```bash,run
curl -s -X POST http://localhost:8090/audit/reset | jq && curl -s -X POST http://localhost:8090/chaos/on | jq
```

Now run the naive agent again in the [button label="CLI"](tab-4) tab:

```bash,run
uv run python exercises/01-naive-agent/practice/agent.py acme-cloud
```

Watch what happens:
1. The agent spends multiple LLM turns vetting compliance and reviewing the contract.
2. It calls `provision_vendor` — creating a real vendor account and reserving **$48,000** in PO budget.
3. It calls `sync_to_erp`, hits `503 Service Unavailable`, and crashes the Python process.

## Step 4: Retry the naive agent — and inspect the damage

What happens if an operator simply re-runs the script after a crash? Run it a second time in the [button label="CLI"](tab-4) tab:

```bash,run
uv run python exercises/01-naive-agent/practice/agent.py acme-cloud
```

Now inspect the audit ledger in the [button label="CLI"](tab-4) tab:

```bash,run
curl -s http://localhost:8090/audit | jq '.vendors["acme-cloud"]'
```

Look at the numbers:
- **`provision_count` is now `2`** — two vendor accounts and two PO numbers were created for the same request.
- **`total_budget_reserved_usd` is `$96,000`** — double the contract value.
- **Every prior LLM turn was re-run and re-billed** because conversation state died with the process.

Turn chaos mode back off in the [button label="CLI"](tab-4) tab before moving on:

```bash,run
curl -s -X POST http://localhost:8090/chaos/off | jq
```

When both VendorGate ERP and Temporal Server are running, click **Check** to continue to Challenge 02.
