**English** · [한국어](README.ko.md)

# Elastic x Slack bot

Chat with Elastic Agent Builder and run Elastic Workflows from a Slack thread.

- Mention the bot with a question and the agent answers in the thread. Reply in the same thread to keep the conversation going.
- Mention the bot with `workflow`, pick one from the list and fill in its inputs. The result is posted in the same thread.
- Every answer has a button that opens the same conversation or run in Kibana.

It is one Python process that only makes outbound connections, so you can run it from a laptop without a public address. This is a sample for demos and proofs of value. [Before production](#before-production) lists what to change for wider use.

**The bot's Slack messages and buttons are in Korean.** This guide quotes the labels as they appear, with a translation. The strings are in `app.py` and `workflow_form.py` if you want to change them.

[Engineering Notes](https://munsik.github.io/engineering-notes/en/) · [Running agents and workflows in production](https://munsik.github.io/engineering-notes/en/search/09-agents-in-production/) · [More tools](https://munsik.github.io/engineering-notes/en/tools/#slack)

## How it works

```mermaid
flowchart LR
    U["User"] -->|"mention, reply, button"| S["Slack"]
    S <-->|"Socket Mode"| B["Bot (app.py)"]
    B -->|"HTTPS, API key"| K["Kibana"]
    K --> A["Agent Builder"]
    K --> W["Workflows"]
    A --> E[("Elasticsearch")]
    W --> E
```

Slack expects a response within three seconds and uses its own message format, which Kibana does not support, so the bot sits in between. It receives events over [Socket Mode](https://docs.slack.dev/apis/events-api/using-socket-mode/), an outbound WebSocket, and calls the Kibana APIs for [Agent Builder](https://www.elastic.co/docs/explore-analyze/ai-features/elastic-agent-builder) and [Workflows](https://www.elastic.co/docs/explore-analyze/workflows).

## Set up

You need Python 3.10 or later, permission to install a Slack app, and Kibana 9.4 or later with Agent Builder and Workflows.

### 1. Create the Slack app

At [api.slack.com/apps](https://api.slack.com/apps), choose **Create New App > From an app manifest** and paste this.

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

Then get two tokens.

- **Basic Information > App-Level Tokens**: create a token with the `connections:write` scope. This is `SLACK_APP_TOKEN` (`xapp-...`).
- **Install to Workspace**, then copy the **Bot User OAuth Token**. This is `SLACK_BOT_TOKEN` (`xoxb-...`).

If you change the manifest later, reinstall the app.

### 2. Create a Kibana API key

Run this in Kibana **Dev Tools**. Change the index patterns and the space to the ones the agent and workflows need, and set an expiration.

```json
POST /_security/api_key
{
  "name": "slack-demo",
  "expiration": "30d",
  "role_descriptors": {
    "slack": {
      "cluster": ["monitor_inference"],
      "indices": [{ "names": ["logs-*","metrics-*"], "privileges": ["read","view_index_metadata"] }],
      "applications": [{
        "application": "kibana-.kibana",
        "privileges": ["feature_agentBuilder.read", "feature_workflowsManagement.read",
                       "feature_workflowsManagement.workflow_execute", "feature_actions.read"],
        "resources": ["space:default"]
      }]
    }
  }
}
```

Copy the `encoded` value from the response. It becomes `KIBANA_API_KEY`. For what each privilege allows, see [Agent Builder permissions](https://www.elastic.co/docs/explore-analyze/ai-features/agent-builder/permissions). If a workflow or an agent tool needs more, add it to the key.

### 3. Fill in `.env` and start

```bash
git clone https://github.com/Munsik/elastic-slack-automation.git
cd elastic-slack-automation
cp .env.example .env
```

| Variable | Value |
|---|---|
| `SLACK_BOT_TOKEN` | Bot User OAuth Token |
| `SLACK_APP_TOKEN` | App-Level Token |
| `KIBANA_URL` | Kibana address, without a trailing slash |
| `KIBANA_API_KEY` | The `encoded` value of the API key |
| `KIBANA_SPACE` | Kibana space. Default: `default` |
| `DEFAULT_AGENT_ID` | The agent that answers mentions. Default: `elastic-ai-agent` |
| `KIBANA_CA_CERT` | Path to a CA file (PEM), if a private CA issued the Kibana certificate |
| `WORKFLOW_TAG` | Show only workflows with this tag. Empty shows all enabled workflows |
| `WORKFLOW_SLACK_USERS` | Slack member IDs allowed to run workflows, separated by commas. Empty allows everyone |

```bash
./run.sh
```

`run.sh` creates `.venv`, installs the packages and starts the bot. At startup the bot checks `.env` and the Kibana connection and tells you what to fix. After changing `.env`, restart it.

## Try it

Use a private test channel and a workflow that only returns a fixed string, such as `demo-ok`. Tag it `slack-demo` and set these two values before you start the bot.

```dotenv
WORKFLOW_TAG=slack-demo
WORKFLOW_SLACK_USERS=U0123456789
```

1. Invite the bot with `/invite @elastic-agent`.
2. Ask `@elastic-agent show the 5xx error trend for the last hour`. The bot shows its progress, then the answer.
3. When the answer is complete, reply in the same thread without a mention. The conversation continues.
4. Send `@elastic-agent workflow`, search by name and pick the workflow. A dialog opens with its inputs. Press **취소** (Cancel) and check that Kibana has no new run.
5. Pick it again and press **실행** (Run). `demo-ok` appears in the thread, and Kibana shows one run.

| Button | Opens |
|---|---|
| **🔗 Kibana 대화에서 열기** | The conversation in Kibana |
| **🔗 Kibana 실행 보기** | The workflow run in Kibana |
| **💬 Agent 대화 히스토리** | The agent conversation, when the workflow has an `ai.agent` step |

## Good to know

- **Access:** everyone in the channel uses the same Kibana API key. `WORKFLOW_TAG` and `WORKFLOW_SLACK_USERS` limit which workflows can be run and by whom. They do not limit questions to the agent or the tools it can use, so connect read-only tools to a shared agent.
- **Workflow list:** each search returns up to 100 enabled workflows and is cached for 15 seconds. The bot checks the workflow, the tag and the user again when you select and when you submit.
- **Long runs:** the bot follows a run for up to 40 seconds. After that, or when a workflow waits for input, continue in Kibana. The run itself is not cancelled.
- **Results:** the bot posts the workflow output. If there is none, it shows the last 30 log messages. Anyone in the channel can read them, so return a summary rather than raw data.
- **Restarts:** the link between a Slack thread and its conversation is kept in memory. After a restart, mention the bot again to start a new conversation. The earlier one is still in Kibana.

## Troubleshooting

| Problem | What to check |
|---|---|
| Mentions work but thread replies do not | The bot must be a member of the channel. The manifest needs `message.channels` and `message.groups`. Reinstall the app after a change |
| No workflows in the list | The workflow is enabled and has the right tag, your member ID is allowed, and the key covers the space |
| You are not sure whether a workflow ran | Look for the run in Kibana before you submit again. It may still be running or already have changed something |
| The result is empty | Check the output and logs in Kibana. A workflow that only writes to an index has nothing to show |
| The agent's answer is empty | Errors from Kibana, such as a missing model connector, appear in the thread. Otherwise run with `--debug-sse` |
| `CERTIFICATE_VERIFY_FAILED` | Set `KIBANA_CA_CERT` for a private CA. If a proxy inspects TLS, set `SSL_CERT_FILE` to the proxy's CA |
| A Kibana button opens a 404 page | Compare the address with the one in your Kibana and change the URL functions in `elastic.py` |

## Development

```bash
./run.sh --debug-sse    # print Agent Builder events
./run.sh --debug-wf     # print workflow runs and logs as JSON
./run.sh --debug        # both
./run.sh --no-install   # skip the package install
./run.sh --recreate     # rebuild .venv
```

Debug output can include questions, answers and workflow data, so use it with test data only.

```bash
source .venv/bin/activate
python -B -m unittest discover
```

The tests use mock responses and need no Slack or Kibana. CI runs them on Python 3.10 to 3.14.

| File | Role |
|---|---|
| `app.py` | Slack events, progress messages and results |
| `elastic.py` | Kibana API client |
| `workflow_picker.py` | Workflow search, tag and user checks |
| `workflow_form.py` | Turns workflow inputs into a Slack dialog and back |
| `workflow_result.py` | Follows a run and summarizes the result |
| `settings.py` | Startup checks |
| `test_*.py` | Unit tests |

| Kibana API | Used for |
|---|---|
| [`POST /api/agent_builder/converse/async`](https://www.elastic.co/docs/api/kibana/operation/operation-post-agent-builder-converse-async) | Streaming answers |
| [`GET /api/workflows`](https://www.elastic.co/docs/api/kibana/operation/operation-get-workflows) | Workflow list |
| `GET /api/workflows/workflow/{id}` | Workflow inputs |
| `POST /api/workflows/workflow/{id}/run` | Starting a run |
| [`GET /api/workflows/executions/{id}`](https://www.elastic.co/docs/api/kibana/operation/operation-get-workflows-executions-executionid) | Status and output |
| [`GET /api/workflows/executions/{id}/logs`](https://www.elastic.co/docs/api/kibana/operation/operation-get-workflows-executions-executionid-logs) | Logs, when there is no output |

## Before production

| Area | In this sample | For production |
|---|---|---|
| Slack connection | Socket Mode, one process | HTTP Events API with request signing. Acknowledge within three seconds and do the work in a queue |
| Thread and conversation mapping | In memory | A small Elasticsearch index with `thread_ts` and `conversation_id`, or Redis |
| Permissions | One shared API key | An API key per user, so that Kibana roles and spaces apply |
| Cost | No limit | Track model and workflow usage, and set limits per user or channel |
| Secrets | `.env` file | A secrets manager |
| Failures | Polling with a time limit | Retries, timeouts and a key that prevents duplicate runs |
| Monitoring | Console output | Traces and metrics with EDOT, plus alerts |

This is a personal project, not an official Elastic product. [MIT License](LICENSE)
