[English](README.md) · **한국어**

# Elastic x Slack 봇

Slack 스레드에서 Elastic Agent Builder와 대화하고 Elastic Workflows를 실행하는 봇입니다.

- 봇을 멘션해 질문하면 Agent가 스레드에 답합니다. 같은 스레드에 답글을 달면 대화가 이어집니다.
- 봇을 멘션하고 `workflow`라고 쓰면 워크플로우 목록이 나옵니다. 하나를 골라 입력값을 채우면 결과가 같은 스레드에 올라옵니다.
- 답변마다 Kibana에서 같은 대화나 실행 화면을 여는 버튼이 있습니다.

Python 프로세스 하나로 동작하고 밖으로 나가는 연결만 씁니다. 공인 주소 없이 노트북에서도 실행할 수 있습니다. 데모와 PoC용 예제입니다. 여러 팀이 함께 쓰려면 [운영에 적용하기 전에](#운영에-적용하기-전에)를 참고하세요.

[Engineering Notes](https://munsik.github.io/engineering-notes/) · [Agent Builder와 Workflows 운영](https://munsik.github.io/engineering-notes/search/09-agents-in-production/) · [다른 도구](https://munsik.github.io/engineering-notes/tools/#slack)

## 동작 방식

```mermaid
flowchart LR
    U["사용자"] -->|"멘션, 답글, 버튼"| S["Slack"]
    S <-->|"Socket Mode"| B["봇 (app.py)"]
    B -->|"HTTPS, API key"| K["Kibana"]
    K --> A["Agent Builder"]
    K --> W["Workflows"]
    A --> E[("Elasticsearch")]
    W --> E
```

Slack은 3초 안에 응답을 받아야 하고 메시지 형식도 따로 정해져 있습니다. Kibana는 이 형식을 처리하지 못하므로 봇이 중간에서 연결합니다. Slack 이벤트는 밖으로 나가는 WebSocket인 [Socket Mode](https://docs.slack.dev/apis/events-api/using-socket-mode/)로 받고, Kibana의 [Agent Builder](https://www.elastic.co/docs/explore-analyze/ai-features/elastic-agent-builder)와 [Workflows](https://www.elastic.co/docs/explore-analyze/workflows) API를 호출합니다.

## 설치

Python 3.10 이상, Slack 앱 설치 권한, Agent Builder와 Workflows를 쓸 수 있는 Kibana 9.4 이상이 필요합니다.

### 1. Slack 앱 만들기

[api.slack.com/apps](https://api.slack.com/apps)에서 **Create New App > From an app manifest**를 선택하고 아래 내용을 붙여 넣습니다.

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

그다음 토큰 두 개를 받습니다.

- **Basic Information > App-Level Tokens**에서 `connections:write` scope로 토큰을 만듭니다. 이 값이 `SLACK_APP_TOKEN`(`xapp-...`)입니다.
- **Install to Workspace**로 앱을 설치하고 **Bot User OAuth Token**을 복사합니다. 이 값이 `SLACK_BOT_TOKEN`(`xoxb-...`)입니다.

나중에 manifest를 바꾸면 앱을 다시 설치하세요.

### 2. Kibana API key 만들기

Kibana **Dev Tools**에서 실행합니다. 인덱스 패턴과 space는 Agent와 워크플로우에 필요한 것으로 바꾸고 만료일도 정하세요.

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

응답의 `encoded` 값이 `KIBANA_API_KEY`입니다. 권한별로 할 수 있는 일은 [Agent Builder 권한 문서](https://www.elastic.co/docs/explore-analyze/ai-features/agent-builder/permissions)에 있습니다. 워크플로우나 Agent의 tool에 권한이 더 필요하면 추가하세요.

### 3. `.env` 채우고 시작하기

```bash
git clone https://github.com/Munsik/elastic-slack-automation.git
cd elastic-slack-automation
cp .env.example .env
```

| 변수 | 값 |
|---|---|
| `SLACK_BOT_TOKEN` | Bot User OAuth Token |
| `SLACK_APP_TOKEN` | App-Level Token |
| `KIBANA_URL` | Kibana 주소. 끝에 `/`는 넣지 않습니다 |
| `KIBANA_API_KEY` | API key의 `encoded` 값 |
| `KIBANA_SPACE` | Kibana space. 기본값은 `default` |
| `DEFAULT_AGENT_ID` | 멘션에 답할 Agent. 기본값은 `elastic-ai-agent` |
| `KIBANA_CA_CERT` | Kibana 인증서를 사내 CA로 발급했을 때 CA 파일(PEM) 경로 |
| `WORKFLOW_TAG` | 이 태그가 붙은 워크플로우만 표시합니다. 비우면 활성 워크플로우를 모두 표시합니다 |
| `WORKFLOW_SLACK_USERS` | 워크플로우를 실행할 수 있는 Slack 멤버 ID. 쉼표로 구분하고, 비우면 모두 실행할 수 있습니다 |

```bash
./run.sh
```

`run.sh`가 `.venv`를 만들고 패키지를 설치한 뒤 봇을 시작합니다. 봇은 시작할 때 `.env`와 Kibana 연결을 확인하고 고칠 곳을 알려 줍니다. `.env`를 바꾸면 다시 시작하세요.

## 사용해 보기

비공개 테스트 채널과 `demo-ok` 같은 고정 문자열만 돌려주는 워크플로우를 하나 준비하세요. 워크플로우에 `slack-demo` 태그를 붙이고, 봇을 시작하기 전에 아래 두 값을 넣습니다.

```dotenv
WORKFLOW_TAG=slack-demo
WORKFLOW_SLACK_USERS=U0123456789
```

1. `/invite @elastic-agent`로 봇을 채널에 초대합니다.
2. `@elastic-agent 지난 1시간 5xx 에러 추이 보여줘`라고 물어봅니다. 진행 상황이 먼저 나오고 이어서 답이 올라옵니다.
3. 답이 끝나면 같은 스레드에 멘션 없이 답글을 답니다. 대화가 이어집니다.
4. `@elastic-agent workflow`를 보내고 이름으로 검색해 워크플로우를 고릅니다. 입력 창이 열리면 **취소**를 누르고 Kibana에 새 실행이 없는지 확인합니다.
5. 다시 골라서 **실행**을 누릅니다. 스레드에 `demo-ok`가 나오고 Kibana에는 실행이 한 건 생깁니다.

| 버튼 | 열리는 화면 |
|---|---|
| **🔗 Kibana 대화에서 열기** | Kibana의 같은 대화 |
| **🔗 Kibana 실행 보기** | Kibana의 워크플로우 실행 화면 |
| **💬 Agent 대화 히스토리** | 워크플로우에 `ai.agent` step이 있을 때 그 Agent의 대화 |

## 알아 두기

- **권한:** 채널의 모든 사용자가 같은 Kibana API key를 씁니다. `WORKFLOW_TAG`와 `WORKFLOW_SLACK_USERS`는 실행할 수 있는 워크플로우와 사람을 제한합니다. Agent에게 하는 질문이나 Agent가 쓰는 tool은 제한하지 않으므로, 함께 쓰는 Agent에는 조회용 tool만 연결하세요.
- **워크플로우 목록:** 검색할 때마다 활성 워크플로우를 100개까지 보여 주고 15초 동안 캐시합니다. 고를 때와 실행할 때 활성 상태, 태그, 사용자를 다시 확인합니다.
- **오래 걸리는 실행:** 봇은 실행 상태를 40초까지 확인합니다. 그 뒤나 입력을 기다리는 워크플로우는 Kibana에서 이어서 확인하세요. 실행이 취소되지는 않습니다.
- **결과:** 워크플로우의 output을 올립니다. output이 없으면 최근 로그 메시지 30개를 보여 줍니다. 채널에 있는 사람은 모두 볼 수 있으니 원본 데이터 대신 요약을 돌려주게 만드세요.
- **재시작:** Slack 스레드와 대화의 연결 정보는 메모리에만 있습니다. 봇을 다시 시작했다면 새로 멘션해 새 대화를 시작하세요. 이전 대화는 Kibana에 남아 있습니다.

## 문제 해결

| 증상 | 확인할 것 |
|---|---|
| 멘션에는 답하는데 스레드 답글에는 반응이 없음 | 봇이 채널 멤버여야 하고 manifest에 `message.channels`와 `message.groups`가 있어야 합니다. manifest를 바꿨다면 앱을 다시 설치하세요 |
| 워크플로우 목록이 비어 있음 | 워크플로우가 활성 상태이고 태그가 맞는지, 내 멤버 ID가 허용됐는지, API key가 해당 space를 포함하는지 확인하세요 |
| 워크플로우가 실행됐는지 모르겠음 | 다시 제출하기 전에 Kibana에서 실행 기록을 찾아보세요. 아직 실행 중이거나 이미 처리됐을 수 있습니다 |
| 결과가 비어 있음 | Kibana에서 output과 로그를 확인하세요. 인덱스에 쓰기만 하는 워크플로우는 보여 줄 결과가 없습니다 |
| Agent 답변이 비어 있음 | 모델 connector가 없는 것처럼 Kibana가 돌려준 오류는 스레드에 나옵니다. 오류가 없으면 `--debug-sse`로 실행해 보세요 |
| `CERTIFICATE_VERIFY_FAILED` | 사내 CA를 쓰면 `KIBANA_CA_CERT`를 지정하세요. 프록시가 TLS를 검사하면 `SSL_CERT_FILE`에 프록시 CA를 지정하세요 |
| Kibana 버튼을 누르면 404가 나옴 | 실제 Kibana 주소와 비교해 `elastic.py`의 URL 함수를 고치세요 |

## 개발

```bash
./run.sh --debug-sse    # Agent Builder 이벤트 출력
./run.sh --debug-wf     # 워크플로우 실행과 로그를 JSON으로 출력
./run.sh --debug        # 둘 다 출력
./run.sh --no-install   # 패키지 설치 건너뛰기
./run.sh --recreate     # .venv 새로 만들기
```

디버그 출력에는 질문과 답변, 워크플로우 데이터가 들어갈 수 있으니 테스트 데이터로만 쓰세요.

```bash
source .venv/bin/activate
python -B -m unittest discover
```

테스트는 모의 응답을 쓰므로 Slack이나 Kibana가 없어도 됩니다. CI에서는 Python 3.10부터 3.14까지 실행합니다.

| 파일 | 역할 |
|---|---|
| `app.py` | Slack 이벤트, 진행 상황, 결과 메시지 |
| `elastic.py` | Kibana API 호출 |
| `workflow_picker.py` | 워크플로우 검색, 태그와 사용자 확인 |
| `workflow_form.py` | 워크플로우 입력을 Slack 입력 창으로 변환 |
| `workflow_result.py` | 실행 상태 확인과 결과 요약 |
| `settings.py` | 시작할 때 하는 점검 |
| `test_*.py` | 단위 테스트 |

| Kibana API | 용도 |
|---|---|
| [`POST /api/agent_builder/converse/async`](https://www.elastic.co/docs/api/kibana/operation/operation-post-agent-builder-converse-async) | 답변 스트리밍 |
| [`GET /api/workflows`](https://www.elastic.co/docs/api/kibana/operation/operation-get-workflows) | 워크플로우 목록 |
| `GET /api/workflows/workflow/{id}` | 워크플로우 입력값 |
| `POST /api/workflows/workflow/{id}/run` | 실행 |
| [`GET /api/workflows/executions/{id}`](https://www.elastic.co/docs/api/kibana/operation/operation-get-workflows-executions-executionid) | 상태와 output |
| [`GET /api/workflows/executions/{id}/logs`](https://www.elastic.co/docs/api/kibana/operation/operation-get-workflows-executions-executionid-logs) | output이 없을 때 로그 |

## 운영에 적용하기 전에

| 영역 | 이 예제 | 운영 환경 |
|---|---|---|
| Slack 연결 | Socket Mode, 프로세스 하나 | HTTP Events API와 요청 서명 검증. 3초 안에 응답하고 작업은 큐에서 처리 |
| 스레드와 대화 연결 정보 | 메모리 | `thread_ts`와 `conversation_id`를 담은 작은 Elasticsearch 인덱스 또는 Redis |
| 권한 | API key 하나를 함께 사용 | 사용자별 API key. Kibana role과 space가 그대로 적용됩니다 |
| 비용 | 제한 없음 | 모델과 워크플로우 사용량을 확인하고 사용자나 채널별로 한도 설정 |
| 비밀 정보 | `.env` 파일 | Secrets Manager나 Vault |
| 장애 처리 | 제한 시간 안에서 상태 확인 | 재시도, timeout, 중복 실행을 막는 키 |
| 모니터링 | 콘솔 출력 | EDOT로 trace와 metric 수집, 알림 설정 |

개인 프로젝트이며 Elastic 공식 제품은 아닙니다. [MIT License](LICENSE)
