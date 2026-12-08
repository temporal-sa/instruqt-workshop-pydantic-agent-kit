---
slug: deterministic-guardrails
type: challenge
title: 4. Deterministic Guardrails — 503 Retries vs. 403 Policy Denials
teaser: Watch Temporal retry a permanent HTTP 403 policy block endlessly, then add non-retryable ApplicationError classification and RetryPolicy guardrails so 4xx fails fast while 5xx still self-heals.
notes:
- type: text
  contents: |-
    # Deterministic Guardrails with Temporal
    Automatic retries are a superpower for transient outages (`503 Service Unavailable`),
    but a liability for permanent compliance blocks (`403 Forbidden`).

    In this challenge you will observe `shadow-data` retrying `403` forever,
    terminate the stuck execution, and configure `ApplicationError(..., non_retryable=True)`
    plus `RetryPolicy(non_retryable_error_types=[...])` so policy denials fail fast
    on Attempt 1 while transient outages continue to recover automatically.
tabs:
- id: tab-editor-04
  title: Editor
  type: service
  hostname: workstation
  port: 8080
- id: tab-server-04
  title: Server
  type: terminal
  hostname: workstation
  workdir: /root/workshop
  cmd: tmux new-session -A -s server -c /root/workshop
- id: tab-erp-04
  title: ERP
  type: terminal
  hostname: workstation
  workdir: /root/workshop
  cmd: tmux new-session -A -s erp -c /root/workshop
- id: tab-worker-04
  title: Worker
  type: terminal
  hostname: workstation
  workdir: /root/workshop
  cmd: tmux new-session -A -s worker -c /root/workshop
- id: tab-cli-04
  title: CLI
  type: terminal
  hostname: workstation
  workdir: /root/workshop
  cmd: tmux new-session -A -s cli -c /root/workshop
- id: tab-temporal-ui-04
  title: Temporal UI
  type: service
  hostname: workstation
  port: 8233
- id: tab-download-04
  title: Download
  type: service
  hostname: workstation
  port: 8000
  new_window: true
difficulty: intermediate
timelimit: 1200
enhanced_loading: null
---

# Challenge 04: Deterministic Guardrails (Transient 503 Retries vs. 403 Policy Denials)

**Goal:** Starting directly from Challenge 03's working durable agent, separate **transient infrastructure outages** (`HTTP 503 Service Unavailable`) from **permanent business/policy rejections** (`HTTP 403 Forbidden`) using Temporal's non-retryable `ApplicationError` and `RetryPolicy(non_retryable_error_types=[...])` — so compliance blocks fail fast on Attempt 1 while transient ERP outages still self-heal automatically.

## Step 1: Observe the Problem — Watch Temporal Retry a Permanent `403` Forever

In Challenge 03, automatic retries saved us from a transient `503` ERP outage. But by default, Temporal retries **every** unhandled exception — including permanent policy rejections that will never succeed.

`04-guardrails-retries/practice/` starts directly with your working Challenge 03 code, so you can observe the problem firsthand right here:

1. Start the Worker in the [button label="Worker"](tab-3) tab:

```bash,run
uv run python exercises/04-guardrails-retries/practice/worker.py
```

2. In the [button label="CLI"](tab-4) tab, confirm ERP chaos is OFF and trigger onboarding for the prohibited/sanctioned vendor **`shadow-data`** (`--no-wait` keeps your terminal free):

```bash,run
curl -s -X POST http://localhost:8090/chaos/off | jq && uv run python exercises/04-guardrails-retries/practice/starter.py shadow-data --workflow-id ch04-endless-retry-shadow-data --no-wait
```

3. Watch the [button label="Worker"](tab-3) tab logs and open [button label="Temporal UI"](tab-5) to inspect `ch04-endless-retry-shadow-data`:
   - `POST /erp/sync` returns **`403 Forbidden`** (`POLICY_DENIED` / `PROHIBITED_VENDOR`).
   - Because `httpx.HTTPStatusError` is retryable by default, Temporal keeps retrying `sync_to_erp` endlessly (`Attempt 1, 2, 3, 4...`), burning worker slots and hammering the compliance API for a vendor that is permanently sanctioned.

4. Terminate the stuck workflow from the [button label="CLI"](tab-4) tab:

```bash,run
temporal workflow terminate -w ch04-endless-retry-shadow-data --reason "Permanent 403 policy denial"
```

5. Switch back to the [button label="Worker"](tab-3) tab and press **`Ctrl-C`** to stop the Worker before editing your code.

## Step 2: Classify Permanent `4xx` Denials vs. Transient `5xx` Outages

Notice that `workflow.py`, `worker.py`, `starter.py`, and all four `@agent.tool_plain` functions stay **100% identical** to Challenge 03 — you only make two tiny edits in **`04-guardrails-retries/practice/agent.py`**!

Open **`04-guardrails-retries/practice/agent.py`** in the [button label="Editor"](tab-0) tab and complete the two inline `TODO`s:

1. **`TODO 1` (`raise_for_erp_status`)**:
   - Before `resp.raise_for_status()`, check `if 400 <= resp.status_code < 500:` and raise:
     ```python
     if 400 <= resp.status_code < 500:
         raise ApplicationError(
             f"ERP policy denial (HTTP {resp.status_code}): {resp.text}",
             type=POLICY_DENIAL_ERROR_TYPE,
             non_retryable=True,
         )
     resp.raise_for_status()
     ```
   - `2xx` responses still pass cleanly, and transient `5xx` outages still raise `httpx.HTTPStatusError` so Temporal keeps retrying them automatically.
2. **`TODO 2` (`build_retry_policy`)**:
   - Add `non_retryable_error_types=[POLICY_DENIAL_ERROR_TYPE]` to `RetryPolicy(...)`.

> [!WARNING]
> **Two classic pitfalls to avoid:**
> 1. **Flipped range check:** Double-check that you wrote `400 <= resp.status_code < 500` — writing `resp.status_code < 500` or flipping the comparison accidentally catches `200 OK` and breaks compliant vendors!
> 2. **Stale Worker:** Always restart the Worker after editing `agent.py`, otherwise Temporal keeps running your previous code.
>
> If you get stuck, compare against `04-guardrails-retries/solution/agent.py`.

## Step 3: Restart Your Policy-Guarded Worker

Start your updated Challenge 04 Worker in the [button label="Worker"](tab-3) tab:

```bash,run
uv run python exercises/04-guardrails-retries/practice/worker.py
```

Leave it running — you should see `Worker listening on task queue 'vendor-onboarding' (localhost:7233)...`.

## Step 4: Verify Fast Failure on Attempt 1 for `shadow-data`

Reset the ERP audit ledger and run `shadow-data` in the [button label="CLI"](tab-4) tab:

```bash,run
curl -s -X POST http://localhost:8090/audit/reset | jq && uv run python exercises/04-guardrails-retries/practice/starter.py shadow-data
```

Observe:
- The CLI immediately prints **`=== Workflow Failed Fast ===`** with the `HTTP 403` `PolicyDenialError` message (zero retry loop!).
- Open [button label="Temporal UI"](tab-5) and inspect the failed execution: `sync_to_erp` failed on **Attempt 1** (`nonRetryable: true`), and the workflow transitioned straight to **Failed**.

## Step 5: Run the Happy-Path Regression Check for `acme-cloud`

Now confirm your `4xx` guardrail did **not** misclassify `200 OK` responses by onboarding the compliant vendor `acme-cloud` in the [button label="CLI"](tab-4) tab:

```bash,run
uv run python exercises/04-guardrails-retries/practice/starter.py acme-cloud
```

Confirm:
- `acme-cloud` **Completes** cleanly with `"status": "approved"` and `"erp_record_id": "ERP-ACME-CLOUD-0001"`.
- Inspect the ERP audit ledger in the [button label="CLI"](tab-4) tab to verify `shadow-data` had `erp_sync_attempts == 1` (zero pointless retries) while `acme-cloud` succeeded:

```bash,run
curl -s http://localhost:8090/audit | jq '.vendors'
```

Click **Check** to verify via Temporal Event History that `shadow-data` failed fast on Attempt 1 AND `acme-cloud` completed cleanly!

## Optional Stretch (for fast finishers)

**Hot-fix a tool bug mid-retry without restarting the workflow:**
1. Turn chaos ON (`POST /chaos/on`) and start `acme-cloud` with `--no-wait` so `sync_to_erp` pauses in a `503` retry loop (proving transient `5xx` retryability is still intact!).
2. Temporarily introduce a simulated bug in `sync_to_erp` inside `agent.py` (e.g., `raise RuntimeError("transient bug")` before `erp_post`), restart the Worker, and watch Temporal retry the new error without losing workflow state.
3. Remove the bug, restart the Worker, and turn chaos OFF (`POST /chaos/off`) — watch the **exact same workflow execution** finish cleanly from where it left off!
