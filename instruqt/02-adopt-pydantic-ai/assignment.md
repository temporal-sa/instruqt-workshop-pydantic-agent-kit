---
slug: adopt-pydantic-ai
type: challenge
title: 2. Adopt Pydantic AI (Still Fragile)
teaser: Replace the naive loop with a typed Pydantic AI agent and structured output, then discover that an agent SDK alone still crashes and double-provisions under chaos.
notes:
- type: text
  contents: |-
    # Upgrading to Pydantic AI
    Hand-rolled JSON tool schemas and `while True` loops don't scale.
    In this challenge, you'll replace the naive loop with a typed Pydantic AI
    `Agent`, `@agent.tool` wrappers, and a validated `OnboardingDecision` model.

    Then you'll test whether an agent SDK alone survives an ERP outage.
tabs:
- id: tab-editor-02
  title: Editor
  type: service
  hostname: workstation
  port: 8080
- id: tab-server-02
  title: Server
  type: terminal
  hostname: workstation
  workdir: /root/workshop
  cmd: tmux new-session -A -s server -c /root/workshop
- id: tab-erp-02
  title: ERP
  type: terminal
  hostname: workstation
  workdir: /root/workshop
  cmd: tmux new-session -A -s erp -c /root/workshop
- id: tab-worker-02
  title: Worker
  type: terminal
  hostname: workstation
  workdir: /root/workshop
  cmd: tmux new-session -A -s worker -c /root/workshop
- id: tab-cli-02
  title: CLI
  type: terminal
  hostname: workstation
  workdir: /root/workshop
  cmd: tmux new-session -A -s cli -c /root/workshop
- id: tab-temporal-ui-02
  title: Temporal UI
  type: service
  hostname: workstation
  port: 8233
- id: tab-download-02
  title: Download
  type: service
  hostname: workstation
  port: 8000
  new_window: true
difficulty: basic
timelimit: 900
enhanced_loading: null
---

# Challenge 02: Adopt Pydantic AI (Still Fragile — No Temporal Yet)

**Goal:** Replace the hand-rolled `while True` loop with a typed **Pydantic AI** `Agent`, structured `OnboardingDecision` output, and `@agent.tool` wrappers — then run it into an ERP outage to see firsthand that an agent SDK improves developer ergonomics without solving durability.

## Step 1: Complete the Pydantic AI agent

Open `02-pydantic-ai/practice/agent.py` in the [button label="Editor"](tab-0) tab.

We have pre-wired the imports, the `OnboardingDecision` Pydantic model, `OnboardingDeps`, the `erp_get` / `erp_post` HTTP helpers, and a complete worked example for the first `@agent.tool` (`check_vendor_compliance`).

Fill in the five `TODO`s (each currently raises `NotImplementedError`):

1. **`TODO 1` (`build_agent`)**: Instantiate `Agent(build_model(), deps_type=OnboardingDeps, output_type=OnboardingDecision, system_prompt=SYSTEM_PROMPT)` and assign it to `agent`.
2. **`TODO 2` (`review_contract`)**: Call `erp_get(ctx.deps.erp_url, f"/vendors/{vendor_id}/contract")`.
3. **`TODO 3` (`provision_vendor`)**: Call `erp_post(ctx.deps.erp_url, f"/vendors/{vendor_id}/provision")`.
4. **`TODO 4` (`sync_to_erp`)**: Call `erp_post(ctx.deps.erp_url, "/erp/sync", {"vendor_id": vendor_id, "po_number": po_number})`.
5. **`TODO 5` (`run_onboarding`)**: Run `result = await agent.run(f"Please onboard vendor '{vendor_id}'.", deps=deps)` and return `result.output`.

> [!TIP]
> Notice how much boilerplate disappears compared to Challenge 01: no hand-written JSON tool schemas, no manual `while True` message loop, and guaranteed Pydantic validation on `result.output`. If you get stuck, compare against `02-pydantic-ai/solution/agent.py`.

## Step 2: Run the happy path and inspect typed output

In the [button label="CLI"](tab-4) tab, run your Pydantic AI agent against `acme-cloud`:

```bash,run
uv run python exercises/02-pydantic-ai/practice/agent.py acme-cloud
```

You should see each ERP tool call execute in sequence, followed by a validated JSON `OnboardingDecision` containing `vendor_id`, `status: "approved"`, `po_number`, `erp_record_id`, and `summary`.

Confirm the ERP audit ledger in the [button label="CLI"](tab-4) tab:

```bash,run
curl -s http://localhost:8090/audit | jq '.vendors["acme-cloud"]'
```

Verify `"provision_count": 1` and `"erp_sync_successes": 1`.

## Step 3: Trigger ERP chaos — does Pydantic AI save us?

Before running the next commands, **predict**: now that we're using a modern agent SDK with typed tools and structured outputs, what happens if `POST /erp/sync` returns `503 Service Unavailable` (or if you interrupt the process mid-run with `Ctrl-C`) and re-run the script?

Reset the audit ledger and turn chaos mode on in the [button label="CLI"](tab-4) tab:

```bash,run
curl -s -X POST http://localhost:8090/audit/reset | jq && curl -s -X POST http://localhost:8090/chaos/on | jq
```

Run the Pydantic AI agent into the outage in the [button label="CLI"](tab-4) tab:

```bash,run
uv run python exercises/02-pydantic-ai/practice/agent.py acme-cloud
```

It provisions `acme-cloud`, hits `503 Service Unavailable` on `sync_to_erp`, and crashes the Python process. Now retry it once more in the [button label="CLI"](tab-4) tab:

```bash,run
uv run python exercises/02-pydantic-ai/practice/agent.py acme-cloud
```

Inspect the audit ledger in the [button label="CLI"](tab-4) tab:

```bash,run
curl -s http://localhost:8090/audit | jq '.vendors["acme-cloud"]'
```

Look at the result:
- **`provision_count` is `2`** and **`total_budget_reserved_usd` is `$96,000`** — identical duplicate provisioning to Challenge 01.
- **Every prior LLM turn was lost and re-executed** because Pydantic AI runs inside a single ephemeral Python process.

**Key takeaway:** Agent SDKs solve *developer ergonomics* (typed tools, model abstraction, structured outputs). They do **not** solve *durable execution*.

## Step 4: Restore healthy state and verify

Turn chaos mode off, reset the audit ledger, and run one clean onboarding in the [button label="CLI"](tab-4) tab:

```bash,run
curl -s -X POST http://localhost:8090/chaos/off | jq && curl -s -X POST http://localhost:8090/audit/reset | jq
```

Run the agent one final time in the [button label="CLI"](tab-4) tab:

```bash,run
uv run python exercises/02-pydantic-ai/practice/agent.py acme-cloud
```

Click **Check** to verify your completed onboarding run and continue to Challenge 03, where we add Temporal durability!

## Optional Stretch (for fast finishers)

In `02-pydantic-ai/practice/agent.py`, print token usage from `result.usage` inside `run_onboarding` (in Pydantic AI 2.x, `result.usage` is a property exposing `request_tokens`, `response_tokens`, and `total_tokens`), or add a `compliance_verified: bool` field to `OnboardingDecision` and re-run `acme-cloud` to see Pydantic AI populate and validate it automatically.
