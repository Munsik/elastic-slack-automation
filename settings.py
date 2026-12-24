"""시작 전에 .env를 확인하고, Slack과 Kibana 연결에 쓸 TLS 설정을 만든다."""
from __future__ import annotations

import os
import ssl
from typing import Any, Mapping

import certifi

from workflow_result import lookup_error

REQUIRED = {
    "SLACK_BOT_TOKEN": "Slack 앱 > OAuth & Permissions의 Bot User OAuth Token (xoxb-...)",
    "SLACK_APP_TOKEN": "Slack 앱 > Basic Information의 App-Level Token (xapp-...)",
    "KIBANA_URL": "Kibana 주소 (https://...)",
    "KIBANA_API_KEY": "Kibana API key의 encoded 값",
}
PREFIX = {"SLACK_BOT_TOKEN": ("xoxb-",), "SLACK_APP_TOKEN": ("xapp-",), "KIBANA_URL": ("https://", "http://")}
# 예전 .env.example에서 그대로 복사된 값
PLACEHOLDERS = {"xoxb-your-bot-token", "xapp-your-app-token",
                "https://your-kibana.example.com", "base64-encoded-api-key"}


def problems(env: Mapping[str, str]) -> list[str]:
    """채우지 않았거나 형식이 다른 필수 설정을 사람이 읽을 문장으로 돌려준다."""
    found = []
    for name, hint in REQUIRED.items():
        value = env.get(name, "").strip()
        if not value or value in PLACEHOLDERS:
            found.append(f"{name}: 값이 비어 있습니다. {hint}")
        elif name in PREFIX and not value.startswith(PREFIX[name]):
            found.append(f"{name}: {' 또는 '.join(PREFIX[name])}로 시작해야 합니다. {hint}")
    ca = env.get("KIBANA_CA_CERT", "").strip()
    if ca and not os.path.isfile(ca):
        found.append(f"KIBANA_CA_CERT: 파일이 없습니다. {ca}")
    return found


def tls_context(env: Mapping[str, str]) -> ssl.SSLContext:
    """certifi를 기본으로 신뢰하고 사내 CA가 있으면 더한다.

    python.org의 macOS 빌드는 기본 CA 목록이 비어 있을 수 있어 certifi를 항상 넣는다.
    """
    context = ssl.create_default_context(cafile=certifi.where())
    for name in ("SSL_CERT_FILE", "KIBANA_CA_CERT"):
        path = env.get(name, "").strip()
        if path and os.path.isfile(path):
            context.load_verify_locations(cafile=path)
    return context


async def check_kibana(api: Any, agent_id: str) -> str:
    """Kibana 연결, 인증, agent를 한 번에 확인하고 결과를 한 줄로 돌려준다."""
    try:
        agents = {a.get("id") for a in await api.list_agents()}
    except Exception as exc:  # noqa: BLE001
        return f"⚠️  Kibana 확인 실패: {lookup_error(exc)}. KIBANA_URL, KIBANA_API_KEY, KIBANA_SPACE를 확인하세요."
    if agent_id not in agents:
        return f"⚠️  DEFAULT_AGENT_ID '{agent_id}'가 없습니다. 사용 가능한 agent: {', '.join(sorted(filter(None, agents))) or '없음'}"
    return f"✅ Kibana 연결 확인, agent: {agent_id}"
