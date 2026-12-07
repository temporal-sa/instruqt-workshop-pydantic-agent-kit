# Challenge 03: Make the Agent Durable with Temporal

**Goal:** Convert your Pydantic AI vendor onboarding agent into a durable **Temporal Workflow** using `TemporalDurability`, `PydanticAIPlugin`, and `AgentPlugin` — then run straight into an ERP outage, kill your own Worker with `Ctrl-C` mid-retry, restart it, and prove via Temporal Web UI and the ERP audit ledger that zero completed LLM turns or provisioning calls re-executed.

## Step 1: Wire Temporal Durability into the Agent and Worker

Open the two files below in the [button label="Editor"](tab-0) tab and complete the three `TODO`s (each currently raises `NotImplementedError`):

1. **`03-durable-agent/practice/workflow.py` — `TODO 1` (`build_agent`)**:
   - Create a `TemporalDurability` capability with an `ActivityConfig`:
     - `start_to_close_timeout=timedelta(seconds=30)`
     - `retry_policy=RetryPolicy(initial_interval=timedelta(seconds=1), maximum_interval=timedelta(seconds=5))`
   - Instantiate `Agent(build_model(), name=AGENT_NAME, deps_type=OnboardingDeps, output_type=OnboardingDecision, system_prompt=SYSTEM_PROMPT, capabilities=[durability])` and assign it to `agent`.
2. **`03-durable-agent/practice/workflow.py` — `TODO 2` (`VendorOnboardingWorkflow.run`)**:
   - Call `result = await onboarding_agent.run(f"Please onboard vendor '{vendor_id}'.", deps=OnboardingDeps(erp_url=erp_url))` and return `result.output`.
3. **`03-durable-agent/practice/worker.py` — `TODO 3` (`main`)**:
   - Connect to Temporal with `client = await Client.connect(temporal_address, plugins=[PydanticAIPlugin()])`.
   - Start a `Worker` on `TASK_QUEUE` with `workflows=[VendorOnboardingWorkflow]`, `plugins=[AgentPlugin(onboarding_agent)]`, and `activity_executor=executor` (inside a `ThreadPoolExecutor(max_workers=10)`).

> [!TIP]
> Notice how little code changes compared to Challenge 02: all four `@agent.tool` definitions and `OnboardingDecision` stay intact. `TemporalDurability` turns every LLM turn and tool call into a durable Temporal Activity automatically. If you get stuck, compare against `03-durable-agent/solution/`.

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
