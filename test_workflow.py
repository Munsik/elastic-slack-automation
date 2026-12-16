import unittest
from unittest.mock import patch

import httpx

from elastic import ElasticClient
from workflow_result import _summarize_execution, limit_output, lookup_error


class WorkflowTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.api = ElasticClient("https://example.test", "fake", "lab")
        self.calls = []

    def mock(self, handler):
        def route(request):
            self.calls.append(request)
            return handler(request)
        client = httpx.AsyncClient(transport=httpx.MockTransport(route))
        return patch("elastic.httpx.AsyncClient", return_value=client)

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
