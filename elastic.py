"""
elastic.py — Kibana(Agent Builder / Workflows) 호출을 담당하는 얇은 async 클라이언트.

설계 원칙
- 쓰기/실행 경로(converse, workflow run)는 반드시 Kibana plugin API를 통해야 한다.
  (이 엔드포인트들은 raw Elasticsearch가 아니라 Kibana 서버 플러그인이다.)
- 읽기 경로(목록/대화 히스토리 조회)는 Kibana API를 우선 사용하되,
  필요하면 .workflows-workflows / Agent Builder conversation 인덱스를 ES로 직접 조회하는
  fallback 도 가능하다(README 참고).
- 인증은 Kibana API Key 하나로 통일한다: Authorization: ApiKey <base64-id:key>

Workflows 실행 로그는 Kibana 9.4+ 공개 API를 사용한다.
"""

from __future__ import annotations

import json
import os
from typing import Any, AsyncIterator, Optional

import httpx
import yaml


class AgentError(Exception):
    """Agent Builder가 SSE error 이벤트로 알려 준 실패."""

    def __init__(self, data: dict[str, Any]):
        error = data.get("error")
        message = error.get("message") if isinstance(error, dict) else error
        super().__init__(str(message or "Agent 실행 오류. Kibana에서 대화를 확인하세요.")[:500])


class ElasticClient:
    def __init__(self, kibana_url: str, api_key: str, space: str = "default", verify: Any = True):
        self.kibana_url = kibana_url.rstrip("/")
        self.api_key = api_key
        self._verify = verify
        self._client: Optional[httpx.AsyncClient] = None
        self._compact = True
        # default space 는 prefix 가 필요 없다. 그 외 space 는 /s/<space> 를 붙인다.
        self.space_prefix = "" if space in ("", "default") else f"/s/{space}"
        self._headers = {
            "Authorization": f"ApiKey {api_key}",
            "kbn-xsrf": "true",
            "Content-Type": "application/json",
        }

    # ── URL helpers ────────────────────────────────────────────────────────
    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=30, verify=self._verify)
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _api(self, path: str) -> str:
        return f"{self.kibana_url}{self.space_prefix}{path}"

    def conversation_url(self, conversation_id: str) -> str:
        """Kibana Agent Builder 대화 화면 deep-link.
        앱 경로는 스택 버전에 따라 /app/agent_builder 또는 /app/onechat 일 수 있으니 확인할 것."""
        return f"{self.kibana_url}{self.space_prefix}/app/agent_builder/conversations/{conversation_id}"

    def workflow_url(self, workflow_id: str) -> str:
        return f"{self.kibana_url}{self.space_prefix}/app/workflows/{workflow_id}"

    def execution_url(self, workflow_id: str, execution_id: str) -> str:
        return f"{self.kibana_url}{self.space_prefix}/app/workflows/{workflow_id}/executions/{execution_id}"

    # ════════════════════════════════════════════════════════════════════════
    # SCENARIO 1 — Agent Builder
    # ════════════════════════════════════════════════════════════════════════
    @staticmethod
    def final_text(data: dict[str, Any]) -> str:
        current = data.get("round")
        response = current.get("response") if isinstance(current, dict) else None
        message = response.get("message") if isinstance(response, dict) else None
        for value in (message, data.get("message_content"), data.get("content"),
                      data.get("text"), data.get("message")):
            if isinstance(value, str) and value.strip():
                return value
        return ""

    async def converse_stream(
        self,
        user_input: str,
        agent_id: str = "elastic-ai-agent",
        conversation_id: Optional[str] = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """POST /api/agent_builder/converse/async — SSE 스트림을 dict 이벤트로 yield.

        각 이벤트는 {"type": <event_type>, "data": <payload dict>} 형태로 정규화한다.
        주요 type:
          conversation_id_set / conversation_created — conversation_id 확보
          reasoning      — 모델의 사고 단계 (history 표시용)
          tool_call      — 도구 호출 시작 (예: ES|QL 검색)
          tool_progress  — 도구 진행 상황
          tool_result    — 도구 결과
          message_chunk  — 답변 텍스트 부분
          message_complete / round_complete — 완료
          error          — 실행 실패. data.error.message에 원인
        """
        body: dict[str, Any] = {"input": user_input, "agent_id": agent_id}
        if conversation_id:
            body["conversation_id"] = conversation_id

        url = self._api("/api/agent_builder/converse/async")
        async with self.client.stream("POST", url, headers=self._headers, json=body, timeout=300) as resp:
            resp.raise_for_status()
            event_type: Optional[str] = None
            async for raw in resp.aiter_lines():
                line = raw.strip()
                if not line:
                    event_type = None  # 이벤트 경계
                    continue
                if line.startswith("event:"):
                    event_type = line[len("event:"):].strip()
                elif line.startswith("data:"):
                    payload = line[len("data:"):].strip()
                    try:
                        obj = json.loads(payload)
                    except json.JSONDecodeError:
                        obj = {"raw": payload}
                    etype = (event_type or (obj.get("type") if isinstance(obj, dict) else None)
                             or "unknown")
                    # onechat 이벤트는 보통 {"type": ..., "data": {...}} 로 한 단계 감싸진다.
                    inner = obj.get("data", obj) if isinstance(obj, dict) else {"raw": obj}
                    if isinstance(inner, dict) and isinstance(inner.get("data"), dict):
                        inner = inner["data"]
                    if isinstance(obj, dict) and not event_type:
                        etype = obj.get("event") or etype
                    if os.environ.get("DEBUG_SSE"):
                        import json as _j
                        print(f"[sse] {etype}: {_j.dumps(inner, ensure_ascii=False)[:300]}")
                    yield {"type": etype, "data": inner}

    async def list_agents(self) -> list[dict[str, Any]]:
        url = self._api("/api/agent_builder/agents")
        r = await self.client.get(url, headers=self._headers)
        r.raise_for_status()
        data = r.json()
        return data if isinstance(data, list) else data.get("results") or data.get("agents") or []

    async def get_conversation(self, conversation_id: str) -> dict[str, Any]:
        url = self._api(f"/api/agent_builder/conversations/{conversation_id}")
        r = await self.client.get(url, headers=self._headers)
        r.raise_for_status()
        return r.json()

    # ════════════════════════════════════════════════════════════════════════
    # SCENARIO 2 — Workflows
    # ════════════════════════════════════════════════════════════════════════
    async def list_workflows(self, query: str = "", tag: str = "") -> list[dict[str, Any]]:
        """워크플로우 목록. 경로/응답형태는 스택 버전에 따라 다를 수 있어 방어적으로 파싱."""
        url = self._api("/api/workflows")
        params = {"enabled": "true", "size": "100", "page": "1",
                  "sortField": "name", "sortOrder": "asc"}
        if query:
            params["query"] = query
        if tag:
            params["tags"] = tag
        r = await self.client.get(url, headers=self._headers, params=params)
        r.raise_for_status()
        data = r.json()
        if isinstance(data, list):
            return data
        # 흔한 래핑 키들
        for key in ("results", "workflows", "items", "data"):
            if isinstance(data.get(key), list):
                return data[key]
        return []

    async def get_workflow(self, workflow_id: str) -> dict[str, Any]:
        url = self._api(f"/api/workflows/workflow/{workflow_id}")
        r = await self.client.get(url, headers=self._headers)
        r.raise_for_status()
        return r.json()

    @staticmethod
    def extract_inputs(workflow: dict[str, Any]) -> list[dict[str, Any]]:
        """워크플로우 정의에서 inputs 스펙을 뽑아 정규화한다.
        지원하는 형식:
          (a) 리스트 형식: inputs: [ {name, type, required, default, ...}, ... ]
          (b) JSON Schema 형식: inputs: { type: object,
                properties: { <name>: {type, description, default, enum, ...} },
                required: [<name>, ...] }
          (c) dict-of-specs: inputs: { <name>: {type, required, ...} }
        위치는 최상위 inputs 또는 manual trigger 내부 inputs.
        반환: [{name, type, required, default, options, description}, ...]
        """
        definition = workflow.get("definition") or workflow.get("parsed") or {}
        if not definition and isinstance(workflow.get("yaml"), str):
            try:
                definition = yaml.safe_load(workflow["yaml"]) or {}
            except yaml.YAMLError:
                definition = {}
        if not definition and isinstance(workflow.get("yaml"), dict):
            definition = workflow["yaml"]

        # 1) 최상위 inputs → 없으면 2) manual trigger 안의 inputs
        inputs = definition.get("inputs")
        if not inputs:
            for trig in definition.get("triggers", []) or []:
                if isinstance(trig, dict) and trig.get("type") == "manual" and trig.get("inputs"):
                    inputs = trig["inputs"]
                    break
        return ElasticClient._normalize_inputs(inputs)

    @staticmethod
    def _normalize_inputs(inputs: Any) -> list[dict[str, Any]]:
        if not inputs:
            return []
        out: list[dict[str, Any]] = []

        def make(name: str, spec: Any, required: bool) -> dict[str, Any]:
            spec = spec if isinstance(spec, dict) else {}
            options = spec.get("options") or spec.get("enum")
            wtype = spec.get("type", "string")
            if options and wtype not in ("boolean",):
                wtype = "choice"
            return {
                "name": name,
                "type": wtype,
                "required": bool(spec.get("required", required)),
                "default": spec.get("default"),
                "options": options,
                "items": (spec.get("items") or {}).get("type"),
                "description": spec.get("description"),
            }

        # (a) 리스트 형식
        if isinstance(inputs, list):
            for item in inputs:
                if isinstance(item, dict) and item.get("name"):
                    out.append(make(item["name"], item, item.get("required", False)))
                elif isinstance(item, str):
                    out.append(make(item, {}, False))
            return out

        # (b)/(c) dict 형식
        if isinstance(inputs, dict):
            props = inputs.get("properties")
            if isinstance(props, dict):  # (b) JSON Schema
                required_set = set(inputs.get("required") or [])
                for name, prop in props.items():
                    out.append(make(name, prop, name in required_set))
            else:  # (c) dict-of-specs
                for name, prop in inputs.items():
                    if isinstance(prop, dict):
                        out.append(make(name, prop, prop.get("required", False)))
        return out

    @staticmethod
    def coerce_input(value: Any, wtype: str) -> Any:
        """Slack 입력(문자열/선택)을 워크플로우 타입에 맞게 변환."""
        if value is None:
            return None
        if wtype in ("number", "integer", "float"):
            try:
                return int(value) if str(value).strip().lstrip("-").isdigit() else float(value)
            except (ValueError, TypeError):
                return value
        if wtype == "boolean":
            if isinstance(value, bool):
                return value
            return str(value).strip().lower() in ("true", "1", "yes", "y")
        if wtype == "array":
            if isinstance(value, list):
                return value
            return [v.strip() for v in str(value).split(",") if v.strip()]
        if wtype == "object":
            try:
                return json.loads(value) if isinstance(value, str) else value
            except json.JSONDecodeError:
                return value
        return value

    @staticmethod
    def has_agent_step(workflow: dict[str, Any]) -> bool:
        """워크플로우 안에 ai.agent 스텝이 있는지(=대화 히스토리 링크 노출 후보)."""
        definition = workflow.get("definition") or {}
        if not definition and isinstance(workflow.get("yaml"), str):
            try:
                definition = yaml.safe_load(workflow["yaml"]) or {}
            except yaml.YAMLError:
                definition = {}
        for step in definition.get("steps", []) or []:
            if str(step.get("type", "")).startswith("ai.agent"):
                return True
        return False

    async def run_workflow(self, workflow_id: str, inputs: dict[str, Any]) -> dict[str, Any]:
        """POST /api/workflows/workflow/{id}/run  body: {inputs: {...}}
        보통 executionId 를 즉시 반환하고 실제 실행은 Task Manager 가 비동기로 수행한다."""
        url = self._api(f"/api/workflows/workflow/{workflow_id}/run")
        r = await self.client.post(url, headers=self._headers, timeout=60, json={"inputs": inputs})
        r.raise_for_status()
        return r.json()

    async def get_execution(self, execution_id: str, *, output: bool = False) -> dict[str, Any]:
        """Avoid embedded steps while polling. Older Kibana may reject query options."""
        url = self._api(f"/api/workflows/executions/{execution_id}")
        params = {"omitStepExecutions": True, "includeOutput": output}
        r = await self.client.get(url, headers=self._headers,
                                  params=params if self._compact else None)
        if r.status_code == 400 and self._compact:
            r = await self.client.get(url, headers=self._headers)
            if r.is_success:
                self._compact = False
        if r.status_code == 404:
            legacy = self._api(f"/api/workflows/workflowExecution/{execution_id}")
            r = await self.client.get(legacy, headers=self._headers)
        r.raise_for_status()
        return r.json()

    async def get_execution_logs(self, execution_id: str) -> dict[str, Any]:
        """Read newest pages first. Only return complete results or flag truncation."""
        url = self._api(f"/api/workflows/executions/{execution_id}/logs")
        rows: list[Any] = []
        for page in range(1, 51):
            r = await self.client.get(url, headers=self._headers, timeout=15, params={
                "page": page, "size": 100, "sortOrder": "desc",
            })
            r.raise_for_status()
            body = r.json()
            if isinstance(body, list):
                body = {"logs": body}
            if not isinstance(body, dict) or body.get("page", page) != page:
                raise ValueError("Unexpected log page")
            batch = next((body[k] for k in ("logs", "items", "results", "hits", "data")
                          if isinstance(body.get(k), list)), None)
            if batch is None:
                raise ValueError("Missing execution log entries")
            rows.extend(batch)
            total = body.get("total")
            if isinstance(total, int):
                if len(rows) >= total:
                    break
                if not batch:
                    raise ValueError("Incomplete execution logs")
            elif len(batch) < 100:
                break
        else:
            return {"logs": rows[::-1], "truncated": True}
        return {"logs": rows[::-1]}
