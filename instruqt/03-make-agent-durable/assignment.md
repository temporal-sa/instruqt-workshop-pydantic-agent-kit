---
slug: make-agent-durable
type: challenge
title: 3. Make the Agent Durable with Temporal
teaser: Wrap your Pydantic AI agent in a durable Temporal Workflow with TemporalDurability, kill your Worker mid-outage, restart it, and prove exact-once provisioning.
notes:
- type: text
  contents: |-
    # Durable AI Agents with Temporal
    In Challenges 01 and 02, an ERP outage or process crash lost every LLM turn
    and caused duplicate vendor provisioning on retry.

    Now you'll attach `TemporalDurability` to your Pydantic AI `Agent`, run it
    inside a Temporal Workflow, and survive both an ERP 503 outage and a live
    `Ctrl-C` Worker kill with exact-once provisioning.
tabs:
- id: tab-editor-03
  title: Editor
  type: service
  hostname: workstation
  port: 8080
- id: tab-server-03
  title: Server
  type: terminal
  hostname: workstation
  workdir: /root/workshop
  cmd: tmux new-session -A -s server -c /root/workshop
- id: tab-erp-03
  title: ERP
  type: terminal
  hostname: workstation
  workdir: /root/workshop
  cmd: tmux new-session -A -s erp -c /root/workshop
- id: tab-worker-03
  title: Worker
  type: terminal
  hostname: workstation
  workdir: /root/workshop
  cmd: tmux new-session -A -s worker -c /root/workshop
- id: tab-cli-03
  title: CLI
  type: terminal
  hostname: workstation
  workdir: /root/workshop
  cmd: tmux new-session -A -s cli -c /root/workshop
- id: tab-temporal-ui-03
  title: Temporal UI
  type: service
  hostname: workstation
  port: 8233
- id: tab-download-03
  title: Download
  type: service
  hostname: workstation
  port: 8000
  new_window: true
difficulty: intermediate
timelimit: 1500
enhanced_loading: null
---

# Challenge 03: Make the Agent Durable with Temporal

**Goal:** Start directly from Challenge 02's `agent.py`, attach `TemporalDurability` so every LLM turn and `@agent.tool_plain` tool automatically executes as a durable Temporal Activity, wrap your existing agent in a tiny ~15-line `workflow.py`, and register `PydanticAIPlugin` + `AgentPlugin` in `worker.py` — then run straight into an ERP outage, kill your own Worker with `Ctrl-C` mid-retry, restart it, and prove via Temporal Web UI and the ERP audit ledger that zero completed LLM turns or provisioning calls re-executed.

## Step 1: Make Your Existing Agent Durable in Three Minimal Edits

Open the three files below in the [button label="Editor"](tab-0) tab. Notice how `03-durable-agent/practice/agent.py` starts directly from Challenge 02's working `agent.py` — **zero tool functions change** — and `starter.py` is already pre-wired for you:

1. **`03-durable-agent/practice/agent.py` — `TODO 1` (attach `TemporalDurability` to your existing `Agent`)**:
   - Create a `TemporalDurability` capability with an `ActivityConfig`:
     ```python
     durability = TemporalDurability(
         activity_config=ActivityConfig(
             start_to_close_timeout=timedelta(seconds=30),
             retry_policy=RetryPolicy(
                 initial_interval=timedelta(seconds=1),
                 maximum_interval=timedelta(seconds=5),
             ),
         ),
     )
     ```
   - Add `name=AGENT_NAME` and `capabilities=[durability]` to your existing `Agent(...)` constructor.
2. **`03-durable-agent/practice/workflow.py` — `TODO 2` (wrap your existing agent in ~15 lines)**:
   - Inside `VendorOnboardingWorkflow.run(self, vendor_id: str)`, invoke the imported `agent` from `agent.py`:
     ```python
     result = await agent.run(f"Please onboard vendor '{vendor_id}'.")
     return result.output
     ```
3. **`03-durable-agent/practice/worker.py` — `TODO 3a` & `TODO 3b` (wire the two plugins)**:
   - Pass `plugins=[PydanticAIPlugin()]` to `Client.connect(...)`.
   - Pass `plugins=[AgentPlugin(agent)]` to `Worker(...)`.

> [!TIP]
> Notice how extraordinarily small the diff is compared to Challenge 02: your four `@agent.tool_plain` functions and `OnboardingDecision` stay **100% untouched** inside `agent.py`, `TemporalDurability` turns every LLM call and tool call into a durable Temporal Activity automatically, and `workflow.py` is just a clean ~15-line wrapper around your existing agent! If you get stuck, compare against `03-durable-agent/solution/`.

## Step 2: Start the Durable Temporal Worker

Switch to the [button label="Worker"](tab-3) tab and start your Worker:

```bash,run
uv run python exercises/03-durable-agent/practice/worker.py
```

Leave it running — you should see `Worker listening on task queue 'vendor-onboarding' (localhost:7233)...`.

## Step 3: Run Directly Into an ERP Outage

Challenge 03 setup already enabled chaos mode on VendorGate ERP (`POST /erp/sync` returns `503 Service Unavailable`). Confirm chaos is ON and the audit ledger is clean in the [button label="CLI"](tab-4) tab:

```bash,run
curl -s -X POST http://localhost:8090/audit/reset | jq && curl -s -X POST http://localhost:8090/chaos/on | jq
```

Now start the durable onboarding workflow for `acme-cloud` in the [button label="CLI"](tab-4) tab (using `--no-wait` so the workflow runs durably in the background while your terminal stays free):

```bash,run
uv run python exercises/03-durable-agent/practice/starter.py acme-cloud --no-wait
```

Watch the [button label="Worker"](tab-3) tab logs: `check_vendor_compliance`, `review_contract`, and `provision_vendor` all succeed, and then `sync_to_erp` hits `503 Service Unavailable` — **but the workflow does not crash**. Temporal keeps retrying `sync_to_erp` automatically.

## Step 4: Inspect Event History & Predict Before You Kill the Worker

Open the [button label="Temporal UI"](tab-5) tab and click your **Running** `VendorOnboardingWorkflow` execution.

Inspect the Event History and **Pending Activities** panel:
- Completed `model_request` activities (every LLM turn so far is durably checkpointed).
- Completed `call_tool` activities for `check_vendor_compliance`, `review_contract`, and `provision_vendor`.
- One pending `call_tool` activity (`sync_to_erp`) with an incrementing **Attempt** counter and the last `503 Service Unavailable` failure.

> [!IMPORTANT]
> **Predict before you look:** You are about to kill your Worker process with `Ctrl-C` while `sync_to_erp` is mid-retry. When you start a brand-new Worker and turn chaos off:
> 1. Will Temporal re-run the earlier LLM turns or `provision_vendor`?
> 2. What will `provision_count` be in `GET /audit`?

## Step 5: Kill the Worker Mid-Retry, Restart It, and Recover

1. Open the [button label="Worker"](tab-3) tab and press **`Ctrl-C`** to kill the running Worker process mid-retry.
2. Start a fresh Worker in the [button label="Worker"](tab-3) tab:

```bash,run
uv run python exercises/03-durable-agent/practice/worker.py
```

3. Turn ERP chaos OFF in the [button label="CLI"](tab-4) tab:

```bash,run
curl -s -X POST http://localhost:8090/chaos/off | jq
```

Watch the workflow complete automatically! In the [button label="Temporal UI"](tab-5) tab, confirm the workflow status is now **Completed** and the `sync_to_erp` activity succeeded on `Attempt > 1`.

Finally, inspect the VendorGate ERP audit ledger in the [button label="CLI"](tab-4) tab:

```bash,run
curl -s http://localhost:8090/audit | jq '.vendors["acme-cloud"]'
```

Verify:
- **`provision_count` is `1`** and **`total_budget_reserved_usd` is `$48,000`** — exact-once provisioning across a live outage AND a hard Worker crash!
- **`erp_sync_failures` >= `1`** and **`erp_sync_successes` == `1`** — Temporal retried only the failed `sync_to_erp` activity and resumed the final LLM turn from Event History.

Click **Check** to verify your Temporal Event History (`max(attempt) > 1`) and exact-once ERP audit ledger!

## Optional Stretch (for fast finishers)

Inspect the raw Temporal Event History JSON from the CLI (`temporal workflow list -o json` and `temporal workflow show -w <workflow-id> -o json | jq '[.events[] | select(.activityTaskScheduledEventAttributes) | .activityTaskScheduledEventAttributes.activityType.name]'`), or experiment with `backoff_coefficient=1.5` in `TemporalDurability`'s `RetryPolicy` and observe the retry intervals in Temporal Web UI.
