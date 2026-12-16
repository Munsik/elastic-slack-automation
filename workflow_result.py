"""Slack display policy for workflow output."""
import re
from typing import Any

import httpx


def lookup_error(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        reason = {401: "인증 실패", 403: "조회 권한 부족",
                  404: "실행 ID 또는 API 경로 확인 필요"}.get(code, "API 오류")
        return f"{reason} (HTTP {code})"
    if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        return "조회 시간 초과"
    return "네트워크 또는 응답 형식 확인 필요"


def limit_output(text: str, limit: int = 11900) -> str:
    notice = "… 앞부분 생략 · 전체 결과는 Kibana에서 확인하세요.\n"
    return text if len(text) <= limit else notice + text[-(limit - len(notice)):]


_LOG_LIST_KEYS = ("logs", "items", "results", "hits", "data")
# 엔진 lifecycle/디버그 로그(=console 출력이 아님)를 걸러내기 위한 신호
_ENGINE_ACTIONS = {
    "workflow-complete", "workflow-start", "workflow-failed", "workflow-cancelled",
    "step-start", "step-complete", "step-failed", "debug", "scheduled", "scheduling",
}
_ENGINE_NOISE = re.compile(
    r"(workflow execution (completed|started|failed|finished|cancelled)"
    r"|task transaction|task manager|starting (workflow|step)"
    r"|step .*(started|completed|finished|failed)|executing step|scheduling)",
    re.I,
)


def _summarize_execution(execution: Any, logs: Any = None) -> str:
    """실행 로그에서 console step 의 '렌더된' 메시지만 시간순으로 뽑아 보여준다.
    엔진 lifecycle/디버그 로그는 제외한다. (execution 객체엔 런타임 step 출력이 없고
    workflowDefinition 템플릿만 있으므로 거기서는 본문을 만들지 않는다.)"""
    arr: Any = logs
    if isinstance(logs, dict):
        for k in _LOG_LIST_KEYS:
            if isinstance(logs.get(k), list):
                arr = logs[k]
                break
    if not isinstance(arr, list):
        return ""

    rows: list[tuple[str, str, Any]] = []
    for it in arr:
        if isinstance(it, str):
            if it.strip():
                rows.append(("", it.strip(), None))
            continue
        if not isinstance(it, dict):
            continue
        msg = it.get("message")
        if not isinstance(msg, str) or not msg.strip():
            continue
        if it.get("level") == "debug":
            continue
        ad = it.get("additionalData") or {}
        ev = ad.get("event") or {} if isinstance(ad, dict) else {}
        action = ev.get("action") if isinstance(ev, dict) else None
        step_ref = None
        if isinstance(ad, dict):
            step_ref = (ad.get("stepName") or ad.get("stepId")
                        or ad.get("step") or ad.get("stepType"))
        # step 참조가 없는 엔진 로그는 제외
        if not step_ref and (action in _ENGINE_ACTIONS or _ENGINE_NOISE.search(msg)):
            continue
        step_ref = step_ref or it.get("stepName") or it.get("stepId")
        rows.append((it.get("timestamp") or "", msg.strip(), step_ref))

    rows.sort(key=lambda r: r[0])  # 오래된 → 최신 (실행 순서)

    out: list[str] = []
    seen: set[tuple] = set()
    for _, msg, ref in reversed(rows):
        key = (str(ref), msg)
        if key in seen:
            continue
        seen.add(key)
        out.append(f"*{ref}*\n{msg}" if ref else msg)
    out.reverse()
    prefix = "이전 메시지 생략 · 최근 30개 표시\n" if len(out) > 30 else ""
    return prefix + "\n\n".join(out[-30:]).strip()
