"""워크플로우 입력 스펙을 Slack modal로 만들고, 제출한 값을 원래 타입으로 되돌린다."""
from __future__ import annotations

import json
from typing import Any, Optional

from elastic import ElasticClient

MAX_OPTIONS = 100  # Slack static_select 제한


def _plain(text: Any, limit: int) -> dict[str, str]:
    return {"type": "plain_text", "text": str(text)[:limit] or " "}


def _label(value: Any) -> dict[str, str]:
    return _plain(json.dumps(value) if isinstance(value, bool) else value, 75)


def _is_select(spec: dict[str, Any]) -> bool:
    return spec.get("type") == "boolean" or (
        spec.get("type") == "choice" and len(spec["options"]) <= MAX_OPTIONS)


def _values(spec: dict[str, Any]) -> list[Any]:
    return [True, False] if spec.get("type") == "boolean" else spec["options"]


def _element(spec: dict[str, Any]) -> dict[str, Any]:
    default = spec.get("default")
    if _is_select(spec):
        # 값 대신 순서를 보내 숫자 enum의 타입과 긴 값을 그대로 유지한다
        options = [{"text": _label(v), "value": str(i)} for i, v in enumerate(_values(spec))]
        element = {"type": "static_select", "action_id": "v", "options": options}
        for option, value in zip(options, _values(spec)):
            if value == default and default is not None:
                element["initial_option"] = option
                break
        return element
    element = {"type": "plain_text_input", "action_id": "v"}
    if default is not None:
        if spec.get("type") == "array" and isinstance(default, list):
            default = ", ".join(map(str, default))
        elif isinstance(default, (dict, list)):
            default = json.dumps(default, ensure_ascii=False)
        element["initial_value"] = str(default)
    return element


def input_block(spec: dict[str, Any]) -> dict[str, Any]:
    required = bool(spec.get("required"))
    block = {
        "type": "input",
        "block_id": f"in_{spec['name']}",
        "label": _plain(spec["name"] + ("" if required else " (선택)"), 75),
        "element": _element(spec),
        "optional": not required,
    }
    if spec.get("description"):
        block["hint"] = _plain(spec["description"], 150)
    return block


def read_value(spec: dict[str, Any], state: dict[str, Any]) -> Optional[Any]:
    """modal state 한 칸을 워크플로우에 보낼 값으로 바꾼다. 비어 있으면 None."""
    if state.get("type") != "plain_text_input":
        selected = state.get("selected_option")
        if not selected:
            return None
        values, index = _values(spec), int(selected["value"])
        if index >= len(values) or _label(values[index])["text"] != selected["text"]["text"]:
            raise ValueError("입력 창을 연 뒤에 선택지가 바뀌었습니다")
        return values[index]
    text = (state.get("value") or "").strip()
    if not text:
        return None
    if spec.get("type") == "choice":
        return next((v for v in spec["options"] if str(v) == text), text)
    if spec.get("type") == "array":
        items = ElasticClient.coerce_input(text, "array")
        return [ElasticClient.coerce_input(i, spec.get("items") or "string") for i in items]
    return ElasticClient.coerce_input(text, spec.get("type", "string"))
