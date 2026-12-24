**English** · [한국어](README.ko.md)

# Elastic x Slack bot: Agent Builder chat and Workflows in Slack threads

Mention the bot in Slack to ask an Agent Builder question. Use the same thread to follow up or run a workflow. Start with a test channel and a workflow whose effects you have checked.

[Engineering Notes](https://munsik.github.io/engineering-notes/en/) · [Run agents and workflows in production](https://munsik.github.io/engineering-notes/en/search/09-agents-in-production/) · [Tools](https://munsik.github.io/engineering-notes/en/tools/#slack)

## The problem

Elastic Agent Builder and Elastic Workflows live inside Kibana. Teams work in Slack. Every question
means switching tools, so the agent gets used less than it could be.

## What it does

- Mention the bot with a question. The agent answers in the thread and shows progress while it
  reasons, calls tools and writes. Replies in the same thread continue the conversation.
- Ask for `workflow`, pick one from a list, fill in a form built from the workflow's inputs, and get
  the result posted back in the thread.
- Each answer links to the same conversation or execution in Kibana.
- One Python process with outbound connections only, so a POV runs from a laptop. The
  [POV to production guide](#pov--production-guide) covers what changes for real use.

This is a POV, not a product. Some APIs it calls can change between minor versions, so check
[Verify against your stack version](#verify-against-your-stack-version) first.

---

## Table of Contents
- [What is this? (No Elastic knowledge required)](#what-is-this-no-elastic-knowledge-required)
- [Capabilities this demo shows](#capabilities-this-demo-shows)
- [Architecture & data flow](#architecture--data-flow)
- [Quickstart](#quickstart)
- [Detailed setup](#detailed-setup)
- [Usage](#usage)
- [Development / debugging](#development--debugging)
- [Project structure](#project-structure)
- [Why this design](#why-this-design)
- [POV → Production guide](#pov--production-guide)
- [Verify against your stack version](#verify-against-your-stack-version)
- [Troubleshooting](#troubleshooting)
- [Learn more (official Elastic docs)](#learn-more-official-elastic-docs)
- [Disclaimer](#disclaimer)

---

## What is this? (No Elastic knowledge required)

This bot is a thin **bridge between Slack and Elastic**. Three concepts are enough to follow along:

- **Elasticsearch** — an engine that stores and searches large volumes of data such as logs, metrics,
  traces, and security events. Your Observability, Security, and Search data lives here.
- **[Elastic Agent Builder](https://www.elastic.co/elasticsearch/agent-builder)** (GA) — build **AI
  Agents** on top of your Elasticsearch data. Given a natural-language question, an agent **reasons** on
  its own and **calls tools** — built-in or custom, e.g. an **ES|QL** query — so answers are *grounded
  in your data*. It can handle requests like "analyze the 5xx error trend over the last hour." Agents are
  reachable from Kibana chat or programmatically, and can be exposed to external clients (Claude Desktop,
  Cursor, LangChain, …) over the built-in **MCP** and **A2A** servers.
- **[Elastic Workflows](https://www.elastic.co/elasticsearch/workflows)** (GA in 9.4) — the **native
  automation engine** built into the Elastic platform. You declare automation as **YAML** (triggers →
  steps → actions) that runs *right where your data lives* — no external automation tool or middleware.
  Think of it as a versionable playbook. Agent Builder and Workflows **compose bidirectionally**: an
  agent can trigger a workflow, and a workflow can call an agent (the `ai.agent` step).

The catch is that these capabilities live **inside Kibana**, while teams actually work in Slack. Asking
one question means opening Kibana and context-switching every time. **This bot removes that friction.**
From Slack, you mention the bot to ask the Agent, or pick a workflow and run it — classic **ChatOps**.

> One line: **"Bring Elastic's AI Agent and automation into the Slack your team already uses."**

---

## Capabilities this demo shows

### Scenario 1 — Natural-language chat with Agent Builder (multi-turn)
- In a channel, `@elastic-agent <question>` → the Agent answers.
- While the answer is being produced you get **live progress**: a spinner plus the stages
  "reasoning → running tool → writing answer" (transparent view of what the Agent is doing).
- **Multi-turn**: just **reply in the thread** (no need to re-mention) and the conversation continues
  with the same chat history / context.
- The answer ends with an **🔗 Open in Kibana** button that jumps to the same conversation in Kibana.

### Scenario 2 — Pick a workflow → enter variables → run → see results
- Search enabled workflows by name with `@elastic-agent workflow`. Results are capped at 100 per query and cached for 15 seconds. Refine your query or check connectivity if the list is empty.
- Optionally set `WORKFLOW_TAG=slack` and a comma-separated Slack user ID allowlist such as `WORKFLOW_SLACK_USERS=U123,U456`. Empty values add no restrictions. Selection and submission recheck eligibility. Execution still uses the configured Kibana API key.
- The bot reads `round.response.message` on `round_complete` and tracks conversation IDs by channel and thread.
- Picking one opens an **input modal** for the variables that workflow requires (required/optional,
  type, defaults, and dropdowns are built automatically).
- Post the workflow output in the thread. Read logs only for completed runs without an output.
- An **🔗 Open execution in Kibana** button takes you to the full execution detail.

---

## Architecture & data flow

```mermaid
flowchart LR
    U["👤 User"] -->|"@mention / thread reply / button·modal"| S["Slack"]
    S <-->|"Socket Mode (outbound WebSocket)"| B["Bolt bot (single process)<br/>app.py + elastic.py<br/>workflow_picker.py + workflow_result.py"]
    B -->|"HTTPS · Authorization: ApiKey"| K["Kibana"]
    subgraph EL["Elastic"]
      K -->|"Agent Builder converse (SSE)"| A["AI Agent + Tools"]
      K -->|"Workflows run / logs"| W["Workflow Engine"]
      A --> E[("Elasticsearch")]
      W --> E
    end
```

Key point: the bot only makes **outbound connections** (a WebSocket to Slack, HTTPS to Kibana). That
means **no public IP, reverse proxy, TLS certificate, or inbound port is needed** — it even runs from a laptop.

### Scenario 1 data flow

```mermaid
sequenceDiagram
    participant U as User (Slack)
    participant B as Bolt bot
    participant K as Kibana · Agent Builder
    U->>B: @elastic-agent question
    B->>U: "thinking…" (placeholder)
    B->>K: POST /api/agent_builder/converse/async (SSE)
    loop streaming
      K-->>B: reasoning / tool_call / message_chunk
      B->>U: chat.update (progress + partial answer)
    end
    K-->>B: message_complete + conversation_id
    B->>U: final answer + 🔗 Kibana link
    Note over B: store thread_ts → conversation_id
    U->>B: (same thread) follow-up question
    B->>K: POST /converse/async (with conversation_id)
    K-->>B: continued answer (context kept)
    B->>U: answer
```

### Scenario 2 data flow

```mermaid
sequenceDiagram
    participant U as User (Slack)
    participant B as Bolt bot
    participant K as Kibana · Workflows
    U->>B: @elastic-agent workflow
    B->>U: external_select
    U->>B: Type a name
    B->>K: GET /api/workflows?enabled=true&query=...
    K-->>B: Active workflows
    B->>U: Matching options
    U->>B: select a workflow
    B->>K: GET /api/workflows/workflow/{id} (inputs spec)
    B->>U: Input or confirmation dialog
    U->>B: Submit to run
    B->>K: Recheck enabled state and tag after user check
    B->>K: POST /api/workflows/workflow/{id}/run {inputs}
    K-->>B: executionId
    loop poll status (~40s)
      B->>K: GET /api/workflows/executions/{id}
    end
    B->>K: GET execution with includeOutput=true
    opt Completed without output
      B->>K: GET /api/workflows/executions/{id}/logs
    end
    B->>U: Result and Kibana execution link
```

---

## Quickstart

**Prerequisites**: Python 3.10+, a Slack workspace (with permission to install an app), and Kibana
(with Agent Builder · Workflows available) plus an API Key.

```bash
git clone https://github.com/Munsik/elastic-slack-automation.git
cd elastic-slack-automation
test -e .env || cp .env.example .env
```

Edit `.env` using the setup table below. Set both `WORKFLOW_TAG` and `WORKFLOW_SLACK_USERS` for the test before starting. Keep keys and tokens out of version control.

```bash
./run.sh
```

`run.sh` handles `.venv` creation → installing `requirements.txt` → `python app.py`. To do it manually:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Once the bot is up, invite it to a channel (`/invite @elastic-agent`) and mention it.

---

### First five minutes

Start with an installed Slack app and a test Kibana Space. For a new installation, complete the app and key setup below first.

1. Invite the bot to a private test channel. Enable one workflow tagged `slack-demo` that only returns a fixed `demo-ok` string. Exclude notifications, document changes and ticket creation. Give the test agent read-only tools.
2. Set both values in `.env`. Replace the sample ID with the tester’s Slack member ID before starting the bot. Restart after configuration changes.

```dotenv
WORKFLOW_TAG=slack-demo
WORKFLOW_SLACK_USERS=U0123456789
```

3. Use `@elastic-agent workflow` to search by name. Select the workflow, **cancel** the dialog and verify that Kibana has no corresponding run. The dialog opens even with no inputs.
4. Select it again and press **Run** once. Match `demo-ok` in the thread to one execution in Kibana. A test user outside the list should see no choices. Stop rollout if other tags appear or execution counts differ.
5. Ask the agent one question. After the answer finishes, reply in the same thread and verify that both turns open the same Kibana conversation.

**Access boundaries** apply separately. The two variables restrict workflow selection and submission in the bot. Manage agent conversations, agent tools and channel readership separately. The bot uses a shared Kibana key. Slack membership does not map automatically to Elastic user privileges. See [API key management](https://www.elastic.co/docs/deploy-manage/api-keys) and [Workflows](https://www.elastic.co/docs/explore-analyze/workflows).

### First checks on failure

| Symptom | Check and stop condition |
|---|---|
| No choices | Check member ID, tag, enabled state, Space and key permissions. Identical searches are cached for 15 seconds. Keep restrictions in place. |
| Submission outcome unclear | Check Kibana first using the channel context, submission time and execution ID when available. Slack polling can end while execution continues. Never resubmit while external effects are uncertain. |
| Completed without a visible result | Inspect final output and logs in Kibana. A workflow that writes only to an index may have nothing to display. |
| Waiting for input | Continue in Kibana. The bot cannot clear the wait or resume tracking automatically. |

### Verify before sharing

Run from the repository root in the virtual environment with dependencies installed. Mocks exercise selection and result handling. Check real permissions and workflow effects separately in the test channel.

```bash
python -B -m unittest discover
```

Before rollout, assign approval and key rotation owners, define idempotency keys and document recovery. Return summaries only. Keep secrets, raw logs and sensitive inputs out of Slack. Leave `DEBUG_SSE` and `DEBUG_WF` off except in an isolated environment with synthetic data.

## Detailed setup

### 1) Create the Slack app (paste a manifest)
[api.slack.com/apps](https://api.slack.com/apps) → **Create New App** → **From an app manifest** → paste this YAML:

```yaml
display_information:
  name: Elastic Agent
features:
  bot_user:
    display_name: elastic-agent
    always_online: true
oauth_config:
  scopes:
    bot:
      - app_mentions:read
      - chat:write
      - commands
      - channels:history
      - groups:history
settings:
  event_subscriptions:
    bot_events:
      - app_mention
      - message.channels
      - message.groups
  interactivity:
    is_enabled: true
  socket_mode_enabled: true
```

Then:
- **Basic Information → App-Level Tokens**: create a token with the `connections:write` scope → `SLACK_APP_TOKEN` (`xapp-…`)
- After **Install to Workspace**, copy the **Bot User OAuth Token** → `SLACK_BOT_TOKEN` (`xoxb-…`)

> ⚠️ For multi-turn (thread replies) to work, the bot must be a **member of the channel**, and the
> manifest needs the `message.channels`/`message.groups` events plus the `channels:history`/`groups:history`
> scopes. If you changed the manifest, **reinstall the app**.

### 2) Create a Kibana API Key

Treat the example as a starting point. Grant only the target Space, features and data patterns the demo needs. Remove unused privileges, set an expiration and verify with a dedicated test identity before sharing.
Kibana **Dev Tools** or Stack Management → API keys. You need Agent Builder + Workflows privileges (example):

```json
POST /_security/api_key
{
  "name": "slack-demo",
  "role_descriptors": {
    "slack": {
      "cluster": ["monitor_inference"],
      "indices": [{ "names": ["logs-*","metrics-*"], "privileges": ["read","view_index_metadata"] }],
      "applications": [{
        "application": "kibana-.kibana",
        "privileges": ["feature_agentBuilder.all","feature_workflowsManagement.all","feature_actions.read"],
        "resources": ["space:default"]
      }]
    }
  }
}
```

Put the **`encoded`** value from the response into `KIBANA_API_KEY`. (Verify the feature privilege names on your stack version.)

### 3) Fill in `.env`
Copy `.env.example` to a new `.env` and fill it in using the table below. The bot names any missing or malformed required value at startup.

| Variable | Description |
|---|---|
| `SLACK_BOT_TOKEN` | Bot User OAuth Token (`xoxb-…`) |
| `SLACK_APP_TOKEN` | App-Level Token with `connections:write` (`xapp-…`) |
| `KIBANA_URL` | Kibana base URL (no trailing slash) |
| `KIBANA_API_KEY` | The API Key's base64 `encoded` value |
| `KIBANA_SPACE` | Kibana Space (default `default`) |
| `DEFAULT_AGENT_ID` | Default Agent id to chat with on mention |
| `KIBANA_CA_CERT` | CA file (PEM) path when a private CA issued the Kibana certificate |
| `WORKFLOW_TAG` | One required tag on enabled workflows. Empty allows any tag. |
| `WORKFLOW_SLACK_USERS` | Comma-separated member IDs. Empty allows any user in the picker. |
| `DEBUG_SSE` / `DEBUG_WF` | (optional) debug output |

---

## Usage

| What you want | In Slack |
|---|---|
| Ask the Agent | `@elastic-agent analyze the 5xx error trend over the last hour` |
| Follow up | reply **in the same thread** in natural language (no re-mention) |
| Run a workflow | `@elastic-agent workflow` → pick from dropdown → enter variables → run |

- Send Scenario 1 follow-ups **after the first answer completes** (the thread↔conversation mapping is
  saved when the turn finishes).
- Even without inputs, submit the confirmation dialog to run the workflow. Cancel closes it without a run request.

---

## Development / debugging

This project is for demos/development, so it exposes debug switches to let you **see exactly what's
happening** inside.

```bash
./run.sh --debug        # turns on both below
./run.sh --debug-sse    # print Agent Builder SSE events to the console
./run.sh --debug-wf     # print workflow execution/log JSON to the console
```

- **`DEBUG_SSE`** — prints every SSE event received during an Agent conversation
  (`reasoning`/`tool_call`/`message_chunk` …) with its type. Handy when SSE event names change across
  stack versions.
- **`DEBUG_WF`** — prints the raw execution object and log JSON. Useful when console output isn't
  showing up or the execution detail structure differs from expectations — you can confirm the real
  keys and adjust the code.

You can also set `DEBUG_SSE=1` / `DEBUG_WF=1` directly in `.env`.

Other options:

```bash
./run.sh --no-install   # skip dependency install for a fast restart
./run.sh --recreate     # delete and recreate .venv
./run.sh --help         # help
```

---

## Project structure

```
.
├── app.py            # Slack Bolt bot: event/mention/modal handlers, progress rendering, result display
├── elastic.py        # Thin async client for Kibana (Agent Builder / Workflows) calls
├── workflow_picker.py # Search cache and user, tag and enabled checks
├── workflow_form.py  # Input spec to Slack modal, submitted values back to their types
├── settings.py       # Startup checks for .env, TLS and the Kibana connection
├── workflow_result.py # Execution polling and result summaries
├── requirements.txt  # Python dependencies
├── run.sh            # venv setup + install + run (with dev debug flags)
├── .env.example      # Environment variable template (→ copy to .env)
├── .gitignore
├── README.md         # English (this file)
└── README.ko.md      # Korean
```

- **`app.py`** — all Slack-side interaction: spinner/progress stages, multi-turn (thread↔conversation
  mapping), workflow list · modal · result rendering, and console-log extraction.
- **`elastic.py`** — only Kibana plugin API calls (write/run paths). Defensive response parsing,
  normalization of the 3 input formats, type coercion, execution/log lookups, etc.

---

## Why this design

**Q. Can't Slack talk to Elasticsearch directly?**
Not for interactive scenarios. Slack's Events/Slash/Interactivity require (1) request signature
verification, (2) an **ACK within 3 seconds**, (3) Block Kit JSON responses, and (4) modal
(`views.open`) triggers. Kibana/Elasticsearch can't handle this protocol natively. So a **thin
intermediary process is required**, and **the simplest form is this single Bolt bot** (no separate
DB/queue/public URL).

**Q. Why Socket Mode?**
Because it receives Slack events over an **outbound WebSocket** with no public endpoint. That's ideal
for a POV/local demo (works behind a firewall, even on a laptop). It is not recommended at production
scale, though — see the transition guide below.

**Q. Why go through the Kibana API for the write paths?**
Agent conversations and workflow runs are **Kibana server plugins**, not raw Elasticsearch. So those
paths must go through the Kibana API (auth is unified via a single Kibana API Key).

---

## POV → Production guide

This demo is a **local, proof-of-value setup**. Here's what to change for org-wide / production use.

| Area | Now (POV) | Recommended (Production) | Why |
|---|---|---|---|
| **Slack connection** | Socket Mode (WebSocket) | **HTTP (Events API + Request URL)** | WebSocket is stateful and hard to scale horizontally. HTTP scales statelessly when you use a public endpoint + signature verification + **an async worker after the 3s ACK**. |
| **State** | in-memory `THREAD_CONV` dict | **a persistent store — e.g. a small Elasticsearch index (reuse the existing connection) or Redis** | Only the **Slack thread_ts ↔ conversation_id mapping** must survive restarts / span instances so multi-turn doesn't break. (The conversation *content* is already durable in Elasticsearch — see note below.) |
| **Auth / authorization** | one shared API Key | **per-user Elastic identity mapping** (Slack user → per-user API Key) | An Agent's tools run as the "current user," so per-user keys enable **RBAC and Space isolation**. A shared key gives everyone the same privileges. |
| **Cost / quota** | No app quota | Track usage and set per-user budgets | Check inference and workflow charges for the deployment and contract. |
| **Deployment** | laptop / single process | **stateless replicas behind an LB**, containerized, **Enterprise Grid org-level install** | Availability and scalability; the bot shouldn't be tied to one machine. |
| **Secrets** | `.env` file | **Secrets Manager / Vault** | Inject tokens/API keys from a secret store rather than code/disk. |
| **Reliability** | bounded polling | **retries · timeouts · idempotency · DLQ** | Tolerate Slack event re-deliveries, Task Manager latency, and network errors. |
| **Observability** | console logs (`DEBUG_*`) | **instrument the bot with Elastic APM / EDOT** | Send the bot's latency/errors/traces to Elastic (dogfooding) for operational visibility. |

> **A note on state — isn't Elasticsearch already doing this?** Partly, yes. There are two different
> kinds of state:
> 1. **Conversation content (chat history)** — already persisted in Elasticsearch by Agent Builder and
>    retrievable via `GET /api/agent_builder/conversations/{id}`. Durability here is solved; the bot
>    doesn't need to store it.
> 2. **The Slack `thread_ts` ↔ `conversation_id` mapping** — the *only* thing the bot keeps in memory.
>    Elastic doesn't store this glue (it doesn't know which Slack thread a conversation belongs to). If
>    the bot restarts, the mapping is lost and follow-ups in an existing thread can't find which
>    conversation to continue — even though the conversation itself is safe in Elastic.
>
> Since the bot already talks to Elastic, the most natural home for that mapping is a **small
> Elasticsearch index** (e.g. `slack-thread-map`, docs `{thread_ts, conversation_id}`) — no extra
> infrastructure. Redis is just an alternative when you want sub-millisecond lookups or TTL eviction.
> You can also avoid an external store entirely by attaching the `conversation_id` to the thread's bot
> message via **Slack message metadata** and reading it back.

### Transition checklist
- [ ] Switch Socket Mode → HTTP; move work to an **async queue/worker** after the 3s ACK
- [ ] Persist the `thread_ts → conversation_id` mapping (a small **Elasticsearch index** reuses the
      existing connection; Redis with TTL is an alternative)
- [ ] Map Slack users ↔ Elastic identity/Space; strategy for issuing/rotating **per-user API Keys**
- [ ] Token-usage/cost monitoring + per-user/channel rate limits
- [ ] Containerize + stateless replicas behind an LB, with health checks
- [ ] Inject secrets from Vault/Secrets Manager (drop `.env`)
- [ ] Retries/timeouts/idempotency, and alerting (page on-call on failure)
- [ ] Bot tracing (Elastic APM/EDOT), audit logs

> Note: Agent Builder also exposes an **MCP server (`/api/agent_builder/mcp`)** and A2A. An alternative
> architecture is to attach the bot as an MCP client.

---

## Verify against your stack version

[Agent Builder SSE](https://www.elastic.co/docs/api/kibana/operation/operation-post-agent-builder-converse-async) · [Workflow logs](https://www.elastic.co/docs/api/kibana/operation/operation-get-workflows-executions-executionid-logs)

Target Kibana 9.4+ for the public execution logs API. Read up to 50 pages of 100 entries newest first within 30 seconds. Slack shows the latest 30 messages in chronological order and retains the end of long results. Failures and truncation are flagged. Verify space and API key privileges on your deployment.

Poll after delays of 1, 2, 3 and then 5 seconds within a 40-second budget. Update Slack on state changes. On input wait or local timeout, continue in Kibana. The bot does not cancel the run or resume watching automatically.

Skip step details with `omitStepExecutions=true`, then request `includeOutput=true` on completion. Fall back to a plain GET if older deployments reject the options. Configure workflows to return only summaries appropriate for the Slack audience. [Execution API](https://www.elastic.co/docs/api/kibana/operation/operation-get-workflows-executions-executionid)

[Workflow API](https://www.elastic.co/docs/api/kibana/operation/operation-get-workflows) · [Slack external select](https://docs.slack.dev/tools/bolt-python/concepts/select-menu-options/)

`python -m unittest discover -v`

| Purpose | Path used by the code | Confidence | Notes |
|---|---|---|---|
| Agent chat (streaming) | `POST /api/agent_builder/converse/async` | High | SSE event names may vary in 9.x (check with `DEBUG_SSE`) |
| Agent list / conversation | `GET /api/agent_builder/agents`, `/conversations/{id}` | High | |
| Run workflow | `POST /api/workflows/workflow/{id}/run` `{inputs:{}}` | High | |
| Workflow list | `GET /api/workflows` | Medium | response wrapping key parsed defensively |
| Workflow definition (inputs) | `GET /api/workflows/workflow/{id}` | Medium | normalizes all 3 formats: list / JSON Schema / dict-of-specs |
| Execution status | `GET /api/workflows/executions/{id}` (+candidates) | Medium | may return definition+metadata without runtime step outputs |
| Execution logs (console) | `GET /api/workflows/executions/{id}/logs` | Medium | filters engine lifecycle logs and extracts console messages |
| Kibana deep links | `/app/agent_builder/...`, `/app/workflows/...` | Medium | the app path may be `/app/onechat` — verify in your Kibana URL |

---

## Troubleshooting

- **`SSL: CERTIFICATE_VERIFY_FAILED`**
  → The bot always trusts the `certifi` bundle, so public certificates work as is. If Kibana uses a private CA,
  set `KIBANA_CA_CERT` to the CA file path. If a corporate proxy inspects TLS, point `SSL_CERT_FILE` at the proxy CA.
- **Mentions work, but thread replies get no response**
  → Check that the bot is a **member of the channel**, that the manifest includes
  `message.channels`/`message.groups`, and that you **reinstalled** the app.
- **Empty workflow result**
  Inspect the existing Kibana execution and output first. Avoid rerunning for diagnostics because external actions may already have completed.
- **The Agent answer is empty**
  → Errors reported by Kibana, such as a missing model connector, appear in the thread. Otherwise use `DEBUG_SSE` to see which events arrive. SSE event names may have changed on your stack version.
- **Kibana link 404s**
  → Verify the deep-link app path (`/app/agent_builder` vs `/app/onechat`, `/app/workflows`) in your
  Kibana and adjust the URL builders in `elastic.py`.

---

## Learn more (official Elastic docs)

- **Elastic Agent Builder** — overview & get started: <https://www.elastic.co/docs/explore-analyze/ai-features/elastic-agent-builder>
- **Elastic Workflows** — overview: <https://www.elastic.co/docs/explore-analyze/workflows>
- **What's new in Elastic 9.4** (Workflows GA, Agent Builder updates): <https://www.elastic.co/blog/whats-new-elastic-9-4-0>
- Product pages: [Agent Builder](https://www.elastic.co/elasticsearch/agent-builder) · [Workflows](https://www.elastic.co/elasticsearch/workflows)
- Background: [Agent Builder & context engineering](https://www.elastic.co/search-labs/blog/elastic-ai-agent-builder-context-engineering-introduction) · [Building automation with Workflows](https://www.elastic.co/search-labs/blog/elastic-workflows-automation)

---

## Disclaimer

A demo / POV example built by an Elastic Solutions Architect to showcase **Elastic Agent Builder** and
**Elastic Workflows** in a ChatOps setting. Both features are GA (Agent Builder since 9.3, Workflows in
9.4), but this bot uses some APIs that are version-specific or not yet in the public reference, so paths
and response shapes may differ on your stack — review the
[verification table](#verify-against-your-stack-version) and the
[transition guide](#pov--production-guide) before production use. This repository is a community sample,
not an official Elastic product.
