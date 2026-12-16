import unittest
from unittest.mock import AsyncMock

import httpx

from elastic import ElasticClient
from workflow_picker import WorkflowPicker


class PickerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.api = ElasticClient("https://example.test", "mock", "demo")
        self.addAsyncCleanup(self.api.aclose)

    async def test_round_response(self):
        frame = 'event: round_complete\ndata: {"data":{"round":{"response":{"message":"정상 응답"}}}}\n\n'
        self.api._client = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: httpx.Response(200, text=frame)))
        results = [event async for event in self.api.converse_stream("test", agent_id="a")]
        self.assertEqual(results[0]["type"], "round_complete")
        self.assertEqual(self.api.final_text(results[0]["data"]), "정상 응답")
        self.assertEqual(self.api.final_text({"message_content": "done"}), "done")
        self.assertEqual(self.api.final_text({"round": None}), "")

    async def test_server_side_search(self):
        def handler(req):
            self.assertEqual(req.url.path, "/s/demo/api/workflows")
            self.assertEqual(req.url.params["query"], "워크플로우 110")
            self.assertEqual(req.url.params["tags"], "slack")
            self.assertEqual(req.url.params["enabled"], "true")
            return httpx.Response(200, json={"results": [
                {"id": "off", "enabled": False, "tags": ["slack"]},
                {"id": "private", "enabled": True, "tags": ["other"]},
                {"id": "110", "enabled": True, "tags": ["slack"]},
            ]})
        self.api._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        picker = WorkflowPicker(self.api, "slack")
        result = await picker.choices("U1", "워크플로우 110")
        self.assertEqual([o["value"] for o in result], ["110"])

    async def test_cache_scope_and_expiry(self):
        api = AsyncMock()
        api.list_workflows.return_value = [{"id": str(i), "enabled": True} for i in range(110)]
        now = 0
        picker = WorkflowPicker(api, users="U1, U2", clock=lambda: now)
        self.assertEqual(len(await picker.choices("U1", "")), 100)
        await picker.choices("U2", "")
        self.assertEqual(await picker.choices("U3", ""), [])
        self.assertEqual(api.list_workflows.await_count, 1)
        now = 16
        await picker.choices("U1", "")
        self.assertEqual(api.list_workflows.await_count, 2)

    async def test_recheck_rejects_changes(self):
        api = AsyncMock()
        picker = WorkflowPicker(api, "ops", "U1")
        with self.assertRaises(PermissionError):
            await picker.checked("U2", "a")
        api.get_workflow.assert_not_awaited()
        api.get_workflow.return_value = {"definition": {"enabled": True, "tags": ["ops"]}}
        await picker.checked("U1", "a")
        for response in [{"enabled": False}, {"enabled": True, "tags": []}, {}]:
            api.get_workflow.return_value = response
            with self.assertRaises(PermissionError):
                await picker.checked("U1", "a")
