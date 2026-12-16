import unittest
from unittest.mock import AsyncMock, call, patch

import httpx

from elastic import ElasticClient
from workflow_result import _summarize_execution, limit_output, lookup_error, output_of, poll_execution


class WorkflowTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.api = ElasticClient("https://example.test", "fake", "lab")
        self.calls = []

    async def asyncTearDown(self):
        await self.api.aclose()

    def mock(self, handler):
        def route(request):
            self.calls.append(request)
            return handler(request)
        client = httpx.AsyncClient(transport=httpx.MockTransport(route))
        self.addAsyncCleanup(client.aclose)
        return patch.object(self.api, "_client", client)

    async def test_paging(self):
        def page(req):
            self.assertEqual(req.url.path, "/s/lab/api/workflows/executions/x/logs")
            self.assertEqual(req.url.params["sortOrder"], "desc")
            self.assertEqual(req.url.params["size"], "100")
            n = int(req.url.params["page"])
            start = 201 - (n - 1) * 100
            return httpx.Response(200, json={"total": 201, "page": n, "logs": [
                {"message": f"line-{i}"} for i in range(start, max(0, start-100), -1)]})
        with self.mock(page):
            result = await self.api.get_execution_logs("x")
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(len(result["logs"]), 201)
        text = _summarize_execution({}, result)
        self.assertTrue(text.endswith("line-201"))
        self.assertNotIn("line-171", text)

    async def test_http_errors(self):
        for status in (401, 403, 404, 500):
            with self.mock(lambda req: httpx.Response(status)):
                with self.assertRaises(httpx.HTTPStatusError) as caught:
                    await self.api.get_execution_logs("x")
            self.assertIn(str(status), lookup_error(caught.exception))
        self.assertEqual(len(self.calls), 4)

    async def test_incomplete(self):
        for payload in ({}, {"logs": [], "total": 1}, {"page": 2, "logs": []}):
            with self.mock(lambda req: httpx.Response(200, json=payload)):
                with self.assertRaises(ValueError):
                    await self.api.get_execution_logs("x")

    async def test_cap(self):
        with self.mock(lambda req: httpx.Response(200, json={"logs": ["x"]*100, "total": 5001})):
            self.assertTrue((await self.api.get_execution_logs("x"))["truncated"])
        self.assertEqual(len(self.calls), 50)

    async def test_no_extra_page(self):
        with self.mock(lambda req: httpx.Response(200, json={"logs": ["x"]*100, "total": 100})):
            await self.api.get_execution_logs("x")
        self.assertEqual(len(self.calls), 1)

    def test_long_result(self):
        text = limit_output("x"*12000 + "final")
        self.assertEqual(len(text), 11900)
        self.assertTrue(text.endswith("final"))

    async def test_compact_poll_then_output(self):
        states = iter(["pending", "running", "running", "waiting_for_child", "completed"])
        def handler(req):
            self.assertEqual(req.url.params["omitStepExecutions"], "true")
            if req.url.params["includeOutput"] == "true":
                return httpx.Response(200, json={"status": "completed", "output": False})
            return httpx.Response(200, json={"status": next(states)})
        report, sleep = AsyncMock(), AsyncMock()
        with self.mock(handler):
            execution = await poll_execution(self.api, "id", report, sleep)
        self.assertIs(output_of(execution), False)
        self.assertEqual(len(self.calls), 6)
        self.assertEqual(sleep.await_args_list, [call(n) for n in (1, 2, 3, 5, 5)])
        self.assertEqual(report.await_args_list, [call("PENDING"), call("RUNNING"), call("WAITING_FOR_CHILD")])

    async def test_stop_without_fetching_logs_or_outputs(self):
        for status in ("skipped", "failed", "cancelled", "timed_out", "waiting_for_input"):
            with self.mock(lambda req: httpx.Response(200, json={"status": status})):
                result = await poll_execution(self.api, "id", self.fail, AsyncMock())
            self.assertEqual(result["status"], status)
        self.assertEqual(len(self.calls), 5)

    async def test_legacy_query_fallback(self):
        def handler(req):
            if req.url.query:
                return httpx.Response(400)
            return httpx.Response(200, json={"status": "completed", "output": 0})
        with self.mock(handler):
            for _ in range(2):
                result = await poll_execution(self.api, "id", self.fail, AsyncMock())
                self.assertEqual(output_of(result), 0)
        self.assertEqual(len(self.calls), 3)

    async def test_privilege_failure_no_retries(self):
        with self.mock(lambda req: httpx.Response(403)):
            with self.assertRaises(httpx.HTTPStatusError):
                await poll_execution(self.api, "x", self.fail, AsyncMock())
        self.assertEqual(len(self.calls), 1)

    async def test_client_reused_and_closed(self):
        client = self.api.client
        self.assertIs(client, self.api.client)
        await self.api.aclose()
        self.assertTrue(client.is_closed)
