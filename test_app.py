"""Slack과 Kibana를 가짜로 두고 메시지 처리 흐름을 확인한다."""
import json
import logging
import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx

with patch.dict(os.environ, {"SLACK_BOT_TOKEN": "xoxb-1", "SLACK_APP_TOKEN": "xapp-1",
                             "KIBANA_URL": "https://kibana.test", "KIBANA_API_KEY": "a2V5"}):
    import app

WORKFLOW = {"id": "w", "enabled": True, "definition": {"inputs": {
    "properties": {"size": {"type": "integer", "enum": [1, 5]}}}}}


class AppTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.slack = AsyncMock()
        self.slack.chat_postMessage.return_value = {"ts": "1"}
        self.log = logging.getLogger("test")
        self.log.disabled = True

    def kibana(self, handler):
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        self.addAsyncCleanup(client.aclose)
        return patch.object(app.es, "_client", client)

    async def ask(self, handler):
        with self.kibana(handler):
            await app.run_agent_turn(self.slack, "C", "1", "안녕", self.log)
        return self.slack.chat_update.await_args.kwargs["text"]

    async def test_agent_error_event(self):
        frame = ('event: conversation_id_set\ndata: {"data":{"conversation_id":"c"}}\n\n'
                 'event: error\ndata: {"error":{"code":"internalError","message":"No connector available"}}\n\n')
        self.assertIn("No connector available", await self.ask(lambda r: httpx.Response(200, text=frame)))

    async def test_http_error_hides_url(self):
        text = await self.ask(lambda r: httpx.Response(403))
        self.assertIn("403", text)
        self.assertNotIn("kibana.test", text)

    async def test_modal_sends_typed_input_and_reports_reason(self):
        sent = []

        def handler(request):
            if request.url.path.endswith("/run"):
                sent.append(json.loads(request.content))
                return httpx.Response(200, json={"workflowExecutionId": "e"})
            if "/executions/" in request.url.path:
                return httpx.Response(200, json={"status": "failed", "error": {"message": "size: Invalid input"}})
            return httpx.Response(200, json=WORKFLOW)

        option = {"text": {"type": "plain_text", "text": "5"}, "value": "1"}
        view = {"private_metadata": "C|1|w",
                "state": {"values": {"in_size": {"v": {"type": "static_select", "selected_option": option}}}}}
        with self.kibana(handler), patch("workflow_result.asyncio.sleep", AsyncMock()):
            await app.on_modal_submit(AsyncMock(), {"user": {"id": "U"}}, self.slack, view, self.log)
        self.assertEqual(sent, [{"inputs": {"size": 5}}])
        self.assertIn("size: Invalid input", self.slack.chat_update.await_args.kwargs["text"])

    async def test_modal_open_failure_is_reported(self):
        self.slack.views_open.side_effect = RuntimeError("expired trigger")
        body = {"actions": [{"selected_option": {"value": "w"}}], "channel": {"id": "C"},
                "message": {"ts": "1"}, "trigger_id": "t", "user": {"id": "U"}}
        with self.kibana(lambda r: httpx.Response(200, json=WORKFLOW)):
            await app.on_select_workflow(AsyncMock(), body, self.slack, self.log)
        self.assertIn("다시 선택", self.slack.chat_postMessage.await_args.kwargs["text"])
