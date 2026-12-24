[English](README.md) · **한국어**

# Elastic x Slack 봇: Slack 스레드에서 Agent Builder 대화와 Workflows 실행

Slack에서 봇을 멘션해 Agent Builder에 질문하세요. 같은 스레드에서 이어서 묻거나 워크플로를 실행할 수 있습니다. 처음에는 테스트 채널에서 실행 결과와 영향을 확인한 워크플로를 사용하세요.

[Engineering Notes](https://munsik.github.io/engineering-notes/) · [Agent Builder와 Workflows 운영](https://munsik.github.io/engineering-notes/search/09-agents-in-production/) · [도구](https://munsik.github.io/engineering-notes/tools/#slack)

## 해결하려는 문제

Elastic Agent Builder와 Elastic Workflows는 Kibana 안에 있습니다. 팀은 Slack에서 일합니다.
질문할 때마다 Kibana로 이동하면 팀원들이 답변을 함께 보거나 논의를 이어가기 어렵습니다.

## 하는 일

- 봇을 멘션해서 질문하면 에이전트가 스레드에 답합니다. 도구 호출과 답변 작성이 어디까지 진행됐는지도 표시됩니다. 같은 스레드에 답하면 대화가 이어집니다.
- `workflow`를 입력한 뒤 목록에서 실행할 워크플로를 고릅니다. 입력 양식을 채우면 같은 스레드에 결과가 표시됩니다.
- 답마다 Kibana의 같은 대화나 실행 화면으로 가는 링크가 붙습니다.
- Python 프로세스 하나이고 밖으로 나가는 연결만 쓰므로 노트북에서 POV를 돌릴 수 있습니다. 실제 운영에서
  무엇이 바뀌는지는 [POV → Production 전환 가이드](#pov--production-전환-가이드)에 있습니다.

제품이 아니라 POV입니다. 호출하는 API 일부는 마이너 버전에 따라 바뀔 수 있으니
[스택 버전에 따라 확인할 것](#스택-버전에-따라-확인할-것)을 먼저 보세요.

---

## 목차
- [봇과 연결되는 구성 요소](#봇과-연결되는-구성-요소)
- [데모에서 확인할 기능](#데모에서-확인할-기능)
- [아키텍처 & 데이터 흐름](#아키텍처--데이터-흐름)
- [빠른 시작](#빠른-시작-quickstart)
- [상세 설정](#상세-설정)
- [사용법](#사용법)
- [개발/디버그](#개발디버그)
- [프로젝트 구조](#프로젝트-구조)
- [왜 이런 구조인가 (핵심 설계)](#왜-이런-구조인가-핵심-설계)
- [POV → Production 전환 가이드](#pov--production-전환-가이드)
- [스택 버전에 따라 확인할 것](#스택-버전에-따라-확인할-것)
- [문제 해결](#문제-해결)
- [더 알아보기 (공식 Elastic 문서)](#더-알아보기-공식-elastic-문서)
- [유의 사항](#유의-사항)

---

## 봇과 연결되는 구성 요소

Slack에서 보낸 요청은 다음 세 구성 요소를 거칩니다.

- **Elasticsearch** — 로그·메트릭·트레이스·보안 이벤트 같은 대용량 데이터를 저장·검색하는 엔진.
  운영(Observability)·보안(Security)·검색(Search) 데이터가 여기에 쌓입니다.
- **[Elastic Agent Builder](https://www.elastic.co/elasticsearch/agent-builder)** (GA) — Elasticsearch
  데이터 위에서 동작하는 **AI Agent**를 만드는 기능. 자연어 질문을 받으면 Agent가 **스스로 추론
  (reasoning)** 하고 **도구(built-in 또는 custom, 예: ES|QL 쿼리)** 를 호출해, 답이 *데이터에 근거
  (grounded)* 하도록 만듭니다. "지난 1시간 5xx 에러 추이 분석해줘" 같은 요청을 처리합니다. Kibana 채팅
  또는 API로 접근하며, **MCP / A2A** 서버로 외부 클라이언트(Claude Desktop, Cursor, LangChain 등)에도
  노출할 수 있습니다.
- **[Elastic Workflows](https://www.elastic.co/elasticsearch/workflows)** (9.4 GA) — Elastic 플랫폼에
  내장된 **네이티브 자동화 엔진**. **YAML**로 자동화를 선언(triggers → steps → actions)하면 *데이터가
  있는 그 자리에서* 실행됩니다 — 외부 자동화 도구나 middleware가 필요 없습니다. 버전 관리 가능한
  playbook이라 보면 됩니다. Agent Builder와 Workflows는 **양방향으로 결합**합니다: agent가 workflow를
  트리거하고, workflow가 agent를 호출(`ai.agent` step)합니다.

문제는, 이 좋은 기능들이 **Kibana 안에** 있다는 점입니다. 팀이 실제로 일하는 곳은 Slack인데,
질문 하나 하려고 매번 Kibana를 열고 화면을 옮겨다녀야 하죠. **이 봇은 그걸 없앱니다.** Slack에서
멘션 한 번으로 Agent에게 물어보고, 워크플로우를 골라 실행합니다 — 이른바 **ChatOps**입니다.

> 한 줄 요약: **"Elastic의 AI Agent와 자동화를, 팀이 이미 쓰는 Slack 안으로 가져온다."**

---

## 데모에서 확인할 기능

### 시나리오 1 — Agent Builder와 자연어 대화 (멀티턴)
- 채널에서 `@elastic-agent <질문>` → Agent가 답합니다.
- 답이 나오는 동안 **실시간 진행감**: 스피너 + "추론 중 → 도구 실행 → 답변 작성 중" 단계가 보입니다
  (Agent가 무엇을 하고 있는지 투명하게 노출).
- **멀티턴**: 답변이 달린 **스레드에 그냥 이어서 질문**하면(재멘션 불필요) 같은 대화 맥락(chat history)을
  유지한 채 계속 대화합니다.
- 답변 끝에 **🔗 Kibana 대화에서 열기** 버튼 — Kibana의 동일한 대화로 바로 점프.

### 시나리오 2 — Workflow 선택 → 변수 입력 → 실행 → 결과
- `@elastic-agent workflow`나 "워크플로우 목록 보여줘"로 선택 창을 열고 활성 워크플로우를 이름으로 검색하세요. 검색어당 최대 100건을 15초 동안 캐시합니다. 목록이 비어 있으면 검색어를 바꾸거나 연결 상태를 확인하세요.
- 선택 설정으로 `WORKFLOW_TAG=slack`을 지정하면 해당 태그로 제한합니다. `WORKFLOW_SLACK_USERS=U123,U456`은 Slack 사용자 ID 허용 목록입니다. 비워 두면 별도 사용자 제한이 없습니다. 선택과 제출 시 활성 상태와 허용 조건을 다시 확인합니다. 실행은 기존 Kibana API 키 권한을 사용합니다.
- Agent 응답은 `round_complete`의 `round.response.message`도 처리합니다. 대화 ID는 채널과 스레드별로 관리합니다.
- 선택하면 그 워크플로우가 요구하는 **입력 변수 modal**이 뜹니다(필수/선택, 타입, 기본값, 드롭다운 자동 구성).
- 실행이 완료되면 스레드에 결과를 표시합니다. 결과가 없을 때만 실행 로그에서 메시지를 추출합니다.
- **🔗 Kibana 실행 보기** 버튼으로 전체 실행 상세로 이동.

---

## 아키텍처 & 데이터 흐름

```mermaid
flowchart LR
    U["👤 사용자"] -->|"@멘션 / 스레드 답글 / 버튼·modal"| S["Slack"]
    S <-->|"Socket Mode (아웃바운드 WebSocket)"| B["Bolt 봇 (단일 프로세스)<br/>app.py + elastic.py<br/>workflow_picker.py + workflow_result.py"]
    B -->|"HTTPS · Authorization: ApiKey"| K["Kibana"]
    subgraph EL["Elastic"]
      K -->|"Agent Builder converse (SSE)"| A["AI Agent + Tools"]
      K -->|"Workflows run / logs"| W["Workflow Engine"]
      A --> E[("Elasticsearch")]
      W --> E
    end
```

핵심: 봇은 **밖으로 나가는 연결만** 만듭니다(Slack으로 WebSocket, Kibana로 HTTPS). 그래서
**공인 IP·리버스 프록시·TLS 인증서·인바운드 포트가 전혀 필요 없습니다.** 노트북에서도 그대로 돕니다.

### 시나리오 1 데이터 흐름

```mermaid
sequenceDiagram
    participant U as 사용자 (Slack)
    participant B as Bolt 봇
    participant K as Kibana · Agent Builder
    U->>B: @elastic-agent 질문
    B->>U: "생각하는 중…" (placeholder)
    B->>K: POST /api/agent_builder/converse/async (SSE)
    loop 스트리밍
      K-->>B: reasoning / tool_call / message_chunk
      B->>U: chat.update (진행 단계 + 부분 답변)
    end
    K-->>B: message_complete + conversation_id
    B->>U: 최종 답변 + 🔗 Kibana 링크
    Note over B: thread_ts → conversation_id 매핑 저장
    U->>B: (같은 스레드) 추가 질문
    B->>K: POST /converse/async (conversation_id 포함)
    K-->>B: 이어지는 답변 (맥락 유지)
    B->>U: 답변
```

### 시나리오 2 데이터 흐름

```mermaid
sequenceDiagram
    participant U as 사용자 (Slack)
    participant B as Bolt 봇
    participant K as Kibana · Workflows
    U->>B: @elastic-agent workflow
    B->>U: external_select
    U->>B: 검색어 입력
    B->>K: GET /api/workflows?enabled=true&query=...
    K-->>B: 활성 워크플로우
    B->>U: 검색 결과
    U->>B: 워크플로우 선택
    B->>K: GET /api/workflows/workflow/{id} (inputs 스펙)
    B->>U: 입력 또는 실행 확인 창
    U->>B: 실행 버튼으로 제출
    B->>K: 사용자 허용 확인 후 활성 상태와 태그 재조회
    B->>K: POST /api/workflows/workflow/{id}/run {inputs}
    K-->>B: executionId
    loop 상태 폴링 (~40s)
      B->>K: GET /api/workflows/executions/{id}
    end
    B->>K: GET execution with includeOutput=true
    opt Completed without output
      B->>K: GET /api/workflows/executions/{id}/logs
    end
    B->>U: 결과 및 Kibana 실행 링크
```

---

## 빠른 시작 (Quickstart)

**전제**: Python 3.10+, Slack 워크스페이스(앱 설치 권한), Kibana(Agent Builder·Workflows 사용 가능)와 API Key.

```bash
git clone https://github.com/Munsik/elastic-slack-automation.git
cd elastic-slack-automation
test -e .env || cp .env.example .env
```

편집기로 `.env`를 열어 아래 설정표의 필수 값과 테스트용 `WORKFLOW_TAG`, `WORKFLOW_SLACK_USERS`를 채우세요. 키와 토큰을 커밋하지 마세요. 설정을 마친 후에만 시작합니다.

```bash
./run.sh
```

`run.sh`가 `.venv` 생성 → `requirements.txt` 설치 → `python app.py` 까지 알아서 처리합니다.
수동으로 하려면:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

봇이 뜨면 Slack 채널에 봇을 초대(`/invite @elastic-agent`)한 뒤 멘션해 보세요.

---

### 첫 5분 점검

Slack 앱과 테스트용 Kibana Space가 준비된 경우의 순서입니다. 처음 설치한다면 아래 상세 설정에서 앱과 키를 먼저 만드세요.

1. 봇을 비공개 테스트 채널에 초대하세요. 외부 알림, 문서 수정, 티켓 생성이 없는 테스트 워크플로우 하나를 준비합니다. 고정 문자열 `demo-ok`만 출력하고 `slack-demo` 태그를 붙여 활성화하세요. 에이전트에는 조회용 도구만 연결하세요.
2. `.env`에서 아래 두 값을 채우세요. 예시 ID를 실제 테스트 담당자의 Slack 멤버 ID로 교체한 뒤 봇을 시작합니다. 설정을 변경했다면 프로세스를 다시 시작하세요.

```dotenv
WORKFLOW_TAG=slack-demo
WORKFLOW_SLACK_USERS=U0123456789
```

3. `@elastic-agent workflow`로 이름을 검색합니다. 목록에서 선택한 뒤 **취소**하고 Kibana에 해당 실행이 생성되지 않았는지 확인하세요. 입력이 없어도 확인 창이 열립니다.
4. 다시 선택하고 **실행**을 한 번 누릅니다. 스레드의 `demo-ok`와 Kibana의 실행 한 건을 대조하세요. 허용 목록 밖의 테스트 계정은 검색 결과가 없어야 합니다. 태그가 다른 워크플로우가 보이거나 실행 건수가 맞지 않으면 공유를 중단합니다.
5. 질문과 후속 질문은 같은 스레드에서 한 번씩 보내세요. 첫 답변이 끝난 뒤에 후속 질문을 보내고 같은 Kibana 대화가 열리는지 확인합니다.

**권한 경계** 두 변수는 봇의 워크플로우 선택·제출에 적용됩니다. Agent 대화, Agent에 연결한 도구, Slack 채널의 메시지 열람 권한은 개별적으로 관리하세요. 봇은 설정한 Kibana 키를 공유합니다. Slack 멤버 ID가 Elastic 사용자 권한으로 자동 변환되지 않습니다. [API 키 관리](https://www.elastic.co/docs/deploy-manage/api-keys)와 [Workflows](https://www.elastic.co/docs/explore-analyze/workflows)를 참고하세요.

### 실패했을 때 먼저 확인할 것

| 상황 | 확인과 중단 기준 |
|---|---|
| 검색 결과가 없음 | 멤버 ID, 태그, 활성 상태, Space, 키 권한을 확인합니다. 같은 검색어는 15초간 캐시됩니다. 제한을 풀어 해결하지 마세요. |
| 제출했지만 결과가 불명확함 | 채널, 제출 시각, 실행 ID를 기준으로 Kibana에서 먼저 확인합니다. Slack의 상태 추적 종료는 실행 취소를 의미하지 않습니다. 외부 작업이 처리됐는지 알 수 없으면 재제출하지 마세요. |
| 상태는 완료인데 결과가 없음 | Kibana의 최종 출력과 실행 로그를 확인합니다. 인덱스에만 기록하는 작업은 Slack에 보일 출력이 없을 수 있습니다. |
| 입력 대기 | Kibana에서 담당자가 이어서 처리합니다. 봇은 대기를 해제하거나 추적을 자동 재개하지 않습니다. |

### 공유 전 검증

의존성을 설치한 가상환경에서 저장소 루트 기준으로 실행합니다. 모의 응답으로 목록 필터와 결과 처리를 확인합니다. 실제 Slack 권한과 워크플로우의 부작용은 위 테스트 채널에서 별도로 확인하세요.

```bash
python -B -m unittest discover
```

운영 전에는 작업별 승인 책임자, 중복 방지 키, 재처리 절차, 키 만료·회수 담당자를 정하세요. Slack에는 요약만 남기고 입력값, 원문 로그, 토큰은 게시하지 마세요. `DEBUG_SSE`와 `DEBUG_WF`는 기본적으로 끄고 합성 데이터가 있는 격리 환경에서만 켭니다.

## 상세 설정

### 1) Slack 앱 만들기 (manifest 붙여넣기)
[api.slack.com/apps](https://api.slack.com/apps) → **Create New App** → **From an app manifest** → 아래 YAML:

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

그다음:
- **Basic Information → App-Level Tokens**: `connections:write` scope로 토큰 발급 → `SLACK_APP_TOKEN` (`xapp-…`)
- **Install to Workspace** 후 **Bot User OAuth Token** → `SLACK_BOT_TOKEN` (`xoxb-…`)

> ⚠️ 멀티턴(스레드 답글)을 받으려면 봇이 **그 채널의 멤버**여야 하고, manifest의
> `message.channels`/`message.groups` 이벤트 + `channels:history`/`groups:history` scope가 필요합니다.
> manifest를 바꿨다면 **앱을 재설치(reinstall)** 하세요.

### 2) Kibana API Key 발급
테스트 전용 계정으로 필요한 Space와 기능, 데이터 범위만 허용하세요. 아래 예시에서 사용하지 않는 권한은 빼고 만료일을 설정한 뒤 접근 범위를 검증하세요.

Kibana **Dev Tools** 또는 Stack Management → API keys. Agent Builder + Workflows 권한이 필요합니다(예시):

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

응답의 **`encoded`** 값을 `KIBANA_API_KEY`에 넣습니다. (feature 권한명은 스택 버전에서 확인하세요.)

### 3) `.env` 채우기
`.env.example`을 새 `.env`로 복사하고 아래 표를 참고해 채웁니다. 빠졌거나 형식이 다른 필수 값은 봇을 시작할 때 알려 줍니다.

| 변수 | 설명 |
|---|---|
| `SLACK_BOT_TOKEN` | Bot User OAuth Token (`xoxb-…`) |
| `SLACK_APP_TOKEN` | App-Level Token, `connections:write` (`xapp-…`) |
| `KIBANA_URL` | Kibana 베이스 URL (끝 슬래시 없이) |
| `KIBANA_API_KEY` | API Key의 base64 `encoded` 값 |
| `KIBANA_SPACE` | Kibana Space (기본 `default`) |
| `DEFAULT_AGENT_ID` | 멘션 시 대화할 기본 Agent id |
| `KIBANA_CA_CERT` | Kibana 인증서를 사내 CA로 발급했을 때 CA 파일(PEM) 경로 |
| `WORKFLOW_TAG` | 활성 워크플로우에 필요한 태그 하나. 빈 값은 태그 제한 없음 |
| `WORKFLOW_SLACK_USERS` | 쉼표로 구분한 Slack 멤버 ID. 빈 값은 사용자 제한 없음 |
| `DEBUG_SSE` / `DEBUG_WF` | (선택) 디버그 출력 |

---

## 사용법

| 하고 싶은 것 | Slack에서 |
|---|---|
| Agent에게 질문 | `@elastic-agent 지난 1시간 5xx 에러 추이 분석해줘` |
| 이어서 추가 질문 | **같은 스레드에** 그냥 자연어로 답글 (재멘션 불필요) |
| 워크플로우 실행 | `@elastic-agent workflow` → 드롭다운 선택 → 변수 입력 → 실행 |

- 시나리오 1의 후속 질문은 **첫 답변이 끝난 뒤** 보내세요. (스레드↔대화 매핑이 턴 완료 시 저장됩니다.)
- 입력이 없는 경우에도 확인 창에서 **실행**을 눌러야 제출됩니다. **취소**하면 실행 요청을 보내지 않습니다.

---

## 개발/디버그

이 프로젝트는 데모/개발용이라, 내부에서 무슨 일이 일어나는지 **그대로 들여다볼 수 있게** 디버그 스위치를 둡니다.

```bash
./run.sh --debug        # 아래 둘 다 켬
./run.sh --debug-sse    # Agent Builder SSE 이벤트를 콘솔에 출력
./run.sh --debug-wf     # 워크플로우 실행/로그 JSON 을 콘솔에 출력
```

- **`DEBUG_SSE`** — Agent 대화 중 수신하는 모든 SSE 이벤트(`reasoning`/`tool_call`/`message_chunk` …)를
  타입과 함께 출력합니다. SSE 이벤트 이름이 스택 버전에 따라 바뀌었을 때 원인 파악에 유용합니다.
- **`DEBUG_WF`** — 워크플로우 실행 객체와 로그 JSON 원본을 출력합니다. console 출력이 안 보이거나
  실행 상세 구조가 예상과 다를 때, 실제 키 이름을 확인해 코드를 맞출 수 있습니다.

`.env`에 `DEBUG_SSE=1` / `DEBUG_WF=1`을 직접 넣어도 됩니다.

기타 옵션:

```bash
./run.sh --no-install   # 의존성 설치 건너뛰고 빠르게 재실행
./run.sh --recreate     # .venv 를 지우고 새로 생성
./run.sh --help         # 도움말
```

---

## 프로젝트 구조

```
.
├── app.py            # Slack Bolt 봇: 이벤트/멘션/modal 핸들러, 진행감 렌더링, 결과 표시
├── elastic.py        # Kibana(Agent Builder/Workflows) 호출 담당 얇은 async 클라이언트
├── workflow_picker.py # 검색 캐시와 사용자·태그·활성 상태 확인
├── workflow_form.py  # 입력 스펙 → Slack modal, 제출값 → 원래 타입
├── settings.py       # 시작 전 .env, TLS, Kibana 연결 확인
├── workflow_result.py # 실행 상태 추적과 결과 요약
├── requirements.txt  # Python 의존성
├── run.sh            # venv 구성 + 설치 + 실행 (개발용 디버그 플래그 포함)
├── .env.example      # 환경변수 템플릿 (→ .env 로 복사)
├── .gitignore
├── README.md         # English
└── README.ko.md      # 한국어
```

- **`app.py`** — Slack 쪽 모든 상호작용. 스피너/진행 단계, 멀티턴(스레드↔대화 매핑), 워크플로우
  목록·modal·결과 렌더링, console 로그 추출.
- **`elastic.py`** — Kibana plugin API 호출만 담당(쓰기/실행 경로). 응답 형태를 방어적으로 파싱하고,
  inputs 3가지 형식 정규화, 타입 변환, 실행/로그 조회 등을 제공.

---

## 왜 이런 구조인가 (핵심 설계)

**Q. Slack ↔ Elasticsearch 직결은 안 되나?**
인터랙티브 시나리오에서는 안 됩니다. Slack의 Events/Slash/Interactivity는 (1) 요청 서명 검증,
(2) **3초 내 ACK**, (3) Block Kit JSON 응답, (4) modal(`views.open`) 트리거를 요구합니다.
Kibana/Elasticsearch는 이 프로토콜을 네이티브로 처리하지 못합니다. 그래서 **얇은 중개 프로세스**가
반드시 필요하고, **가장 단순한 형태가 바로 이 단일 Bolt 봇**입니다(별도 DB/queue/공인 URL 불필요).

**Q. 왜 Socket Mode인가?**
공인 엔드포인트 없이 **아웃바운드 WebSocket**만으로 Slack 이벤트를 받기 때문입니다. POV/로컬 데모에
이상적입니다(방화벽 뒤, 노트북에서도 동작). 단, 운영 규모에는 권장되지 않습니다 → 아래 전환 가이드 참고.

**Q. 쓰기 경로는 왜 Kibana API인가?**
Agent 대화·워크플로우 실행은 raw Elasticsearch가 아니라 **Kibana 서버 플러그인**입니다. 그래서
이 경로들은 반드시 Kibana API를 통합니다(인증은 Kibana API Key 하나로 통일).

---

## POV → Production 전환 가이드

이 데모는 **POV(Proof of Value) 목적의 로컬 실행**입니다. 전사/운영 적용 시 바꿔야 할 부분을 정리합니다.

| 영역 | 현재 (POV) | Production 권장 | 이유 |
|---|---|---|---|
| **Slack 연결** | Socket Mode (WebSocket) | **HTTP (Events API + Request URL)** | WebSocket은 stateful해 수평 확장이 어렵습니다. HTTP는 공인 endpoint + 서명 검증 + **3초 ACK 후 비동기 워커**로 처리하면 무상태 스케일이 쉽습니다. |
| **상태 저장** | 인메모리 `THREAD_CONV` dict | **영속 저장소 — 예: 작은 Elasticsearch 인덱스(기존 연결 재사용) 또는 Redis** | 봇 재시작/다중 인스턴스에서도 **Slack thread_ts ↔ conversation_id 매핑**이 유지되어야 멀티턴이 끊기지 않습니다. (대화 *내용* 자체는 이미 Elasticsearch에 영속화됩니다 — 아래 노트 참고.) |
| **인증/권한** | 공유 API Key 1개 | **사용자별 Elastic 신원 매핑** (Slack user → per-user API Key) | Agent의 tool은 "현재 사용자"로 실행되므로, 사용자별 키로 **RBAC·Space 격리**가 가능합니다. 공유 키는 모두가 같은 권한을 갖게 됩니다. |
| **비용/쿼터** | 별도 제한 없음 | 사용자별 호출량과 토큰 예산 설정 | 배포 유형과 계약 조건에 따라 추론 및 Workflow 실행 비용을 확인하세요. |
| **배포** | 노트북/단일 프로세스 | **무상태 복제본 + LB**, 컨테이너화, **Enterprise Grid org-level 설치** | 가용성·확장성. 봇이 특정 머신에 묶이지 않게 합니다. |
| **시크릿 관리** | `.env` 파일 | **Secrets Manager / Vault** | 토큰·API Key를 코드/디스크가 아닌 비밀 저장소에서 주입합니다. |
| **신뢰성** | 제한 시간 내 상태 조회 | **재시도·타임아웃·idempotency·DLQ** | Slack 이벤트 재전송, Task Manager 지연, 네트워크 오류를 견디게 합니다. |
| **관측성** | 콘솔 로그(`DEBUG_*`) | **봇 자체를 Elastic APM/EDOT로 계측** | 봇의 지연·오류·트레이스를 Elastic으로 보내 dogfooding. 운영 가시성 확보. |

> **상태 저장 관련 — Elasticsearch가 이미 하고 있지 않나요?** 부분적으로 맞습니다. 상태는 두 종류입니다.
> 1. **대화 내용(chat history)** — 이미 Agent Builder가 Elasticsearch에 영속화하며,
>    `GET /api/agent_builder/conversations/{id}`로 되읽습니다. 내구성은 해결돼 있고, 봇이 따로 저장할 필요가 없습니다.
> 2. **Slack `thread_ts` ↔ `conversation_id` 매핑** — 봇이 인메모리로 들고 있는 *유일한* 상태입니다.
>    Elastic은 이 연결 정보(glue)를 모릅니다(어느 conversation이 어느 Slack 스레드에 묶였는지 알지 못함).
>    봇이 재시작되면 이 매핑이 사라져, 기존 스레드의 후속 질문이 어떤 conversation으로 이어야 할지 못 찾습니다
>    — 대화 자체는 Elastic에 멀쩡히 있는데도요.
>
> 봇이 이미 Elastic에 붙어 있으니, 이 매핑의 가장 자연스러운 자리는 **작은 Elasticsearch 인덱스**
> (예: `slack-thread-map`, 문서 `{thread_ts, conversation_id}`)입니다 — 추가 인프라가 없습니다.
> Redis는 sub-ms 조회나 TTL 자동 만료가 필요할 때의 대안일 뿐입니다. 또는 **외부 저장소 없이** Slack
> 메시지 metadata에 `conversation_id`를 실어 스레드의 봇 메시지에서 되읽는 방법도 있습니다.

### 전환 체크리스트
- [ ] Socket Mode → HTTP 전환, 3초 ACK 후 작업을 **비동기 큐/워커**로 이관
- [ ] `thread_ts → conversation_id` 매핑 영속화 (기존 연결을 재사용하는 **작은 Elasticsearch 인덱스** 권장, TTL 있는 Redis는 대안)
- [ ] Slack 사용자 ↔ Elastic 신원/Space 매핑, **사용자별 API Key** 발급·교체 전략
- [ ] 토큰 사용량/비용 모니터링 + 사용자·채널 단위 rate limit
- [ ] 컨테이너 + 무상태 복제본 + LB, 헬스체크
- [ ] 시크릿을 Vault/Secrets Manager에서 주입(`.env` 제거)
- [ ] 재시도/타임아웃/idempotency, 알림(실패 시 on-call)
- [ ] 봇 트레이싱(Elastic APM/EDOT), 감사 로그

> 참고: Agent Builder는 **MCP 서버(`/api/agent_builder/mcp`)** 와 A2A도 노출합니다. 봇을 MCP
> 클라이언트로 붙이는 변형 아키텍처도 가능합니다.

---

## 스택 버전에 따라 확인할 것

[Agent Builder SSE](https://www.elastic.co/docs/api/kibana/operation/operation-post-agent-builder-converse-async) · [Workflow logs](https://www.elastic.co/docs/api/kibana/operation/operation-get-workflows-executions-executionid-logs)

Kibana 9.4 이상에서 공개 실행 로그 API를 사용합니다. 최신순으로 페이지당 100건씩 최대 5,000건을 30초 내에 조회합니다. Slack에는 최근 메시지 30개를 시간순으로 표시하고, 길면 끝부분을 보존합니다. 조회 실패와 생략은 별도로 표시합니다. 실제 배포 환경에서 Space와 API 키 권한을 확인하세요.

상태는 처음에는 1초, 2초, 3초 간격으로, 이후에는 5초 간격으로 최대 40초간 조회합니다. 상태가 바뀔 때만 진행 메시지를 수정합니다. 입력 대기 또는 시간 초과 시 Kibana에서 이어서 확인하세요. 봇은 실행을 취소하거나 자동으로 추적을 재개하지 않습니다.

단계 상세는 `omitStepExecutions=true`로 제외하고 완료 후 `includeOutput=true`로 결과를 요청합니다. 이전 버전에서 옵션을 거부하면 기본 조회로 돌아갑니다. Slack에 공개해도 되는 요약만 반환하도록 워크플로우를 구성하세요. [Execution API](https://www.elastic.co/docs/api/kibana/operation/operation-get-workflows-executions-executionid)

[Workflow API](https://www.elastic.co/docs/api/kibana/operation/operation-get-workflows) · [Slack external select](https://docs.slack.dev/tools/bolt-python/concepts/select-menu-options/)

`python -m unittest discover -v`

| 용도 | 코드가 쓰는 경로 | 확신도 | 비고 |
|---|---|---|---|
| Agent 대화(스트리밍) | `POST /api/agent_builder/converse/async` | 높음 | SSE event 이름은 9.x에서 변동 가능 (`DEBUG_SSE`로 확인) |
| Agent 목록/대화조회 | `GET /api/agent_builder/agents`, `/conversations/{id}` | 높음 | |
| 워크플로우 실행 | `POST /api/workflows/workflow/{id}/run` `{inputs:{}}` | 높음 | |
| 워크플로우 목록 | `GET /api/workflows` | 중간 | 응답 래핑 키를 방어적으로 파싱 |
| 워크플로우 정의(inputs) | `GET /api/workflows/workflow/{id}` | 중간 | list / JSON Schema / dict-of-specs 3형식 모두 정규화 |
| 실행 상태 | `GET /api/workflows/executions/{id}` (+후보) | 중간 | 런타임 step 출력은 없고 정의+메타만 줄 수 있음 |
| 실행 로그(console) | `GET /api/workflows/executions/{id}/logs` | 중간 | 엔진 lifecycle 로그를 걸러 console 메시지만 추출 |
| Kibana 딥링크 | `/app/agent_builder/...`, `/app/workflows/...` | 중간 | 앱 경로가 `/app/onechat`일 수 있음 — Kibana URL에서 확인 |

---

## 문제 해결

- **`SSL: CERTIFICATE_VERIFY_FAILED`**
  → 봇은 항상 `certifi` 번들을 함께 신뢰하므로 공인 인증서는 그대로 동작합니다. Kibana가 사내 CA를 쓰면
  `KIBANA_CA_CERT`에 CA 파일 경로를 넣으세요. 사내 프록시가 TLS를 검사한다면 `SSL_CERT_FILE`에 프록시 CA를 지정하세요.
- **멘션은 되는데 스레드 답글에 반응이 없음**
  → 봇이 그 채널의 **멤버**인지, manifest에 `message.channels`/`message.groups`가 있는지,
  앱을 **재설치**했는지 확인하세요.
- **워크플로우 결과가 비어 있음**
  Kibana에서 실행 상태와 출력부터 확인하세요. 외부 동작이 완료됐을 수 있으므로 결과 확인을 위해 재실행하지 마세요.
- **Agent 답변이 비어 있음**
  → 모델 connector가 없는 것처럼 Kibana가 알려 준 오류는 스레드에 그대로 나옵니다. 그 밖에는 `DEBUG_SSE`로 어떤 이벤트가 오는지 확인하세요. SSE 이벤트 이름이 스택 버전에서 달라졌을 수 있습니다.
- **Kibana 링크가 404**
  → 딥링크 앱 경로(`/app/agent_builder` vs `/app/onechat`, `/app/workflows`)를 본인 Kibana에서 확인해
  `elastic.py`의 URL 빌더를 맞추세요.

---

## 더 알아보기 (공식 Elastic 문서)

- **Elastic Agent Builder** — 개요 & 시작하기: <https://www.elastic.co/docs/explore-analyze/ai-features/elastic-agent-builder>
- **Elastic Workflows** — 개요: <https://www.elastic.co/docs/explore-analyze/workflows>
- **Elastic 9.4 신규 기능**(Workflows GA, Agent Builder 업데이트): <https://www.elastic.co/blog/whats-new-elastic-9-4-0>
- 제품 페이지: [Agent Builder](https://www.elastic.co/elasticsearch/agent-builder) · [Workflows](https://www.elastic.co/elasticsearch/workflows)
- 배경 글: [Agent Builder와 context engineering](https://www.elastic.co/search-labs/blog/elastic-ai-agent-builder-context-engineering-introduction) · [Building automation with Workflows](https://www.elastic.co/search-labs/blog/elastic-workflows-automation)

---

## 유의 사항

Elastic Solutions Architect가 **Elastic Agent Builder**와 **Elastic Workflows**를 ChatOps 맥락에서
보여주기 위해 만든 데모/POV 예제입니다. 두 기능 모두 GA(Agent Builder 9.3부터, Workflows 9.4)이지만,
이 봇은 버전 의존적이거나 아직 공식 레퍼런스에 없는 API를 일부 사용하므로 본인 스택에서는 경로/응답이
다를 수 있습니다 — 운영 적용 전 [확인 표](#스택-버전에-따라-확인할-것)와
[전환 가이드](#pov--production-전환-가이드)를 검토하세요. 이 저장소는 커뮤니티 샘플이며 공식 Elastic
제품이 아닙니다.
