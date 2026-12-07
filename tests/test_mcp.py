"""MCP server tests: JSON-RPC 2.0 protocol, stdio transport, loopback HTTP security, and Direct/API backends."""
import http.client
import http.server
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from . import _isolation
except ImportError:
    import _isolation  # noqa: F401

import app
from vietsub.core import jobstore
from vietsub.core.mcp import (
    INVALID_PARAMS,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    PROTOCOL_VERSION,
    McpServer,
    ToolError,
    ToolSpec,
    serve_stdio,
)
from vietsub.mcp import (
    MCP_SESSION_HEADER,
    MCP_TOKEN_HEADER,
    DirectBackend,
    HttpApiBackend,
    McpHttpConfig,
    McpHttpServer,
    create_server,
    read_token_file,
    write_token_file,
)
from vietsub.mcp import __main__ as mcp_cli


class FakeBackend:
    """In-memory McpBackend verifying every tool/resource route and argument forwarding."""

    def __init__(self):
        self.calls = []

    def get_status(self):
        self.calls.append(("get_status",))
        return {"ready": True, "running": False, "queue_counts": {"vietsub": {"queued": 1}}}

    def get_progress(self, after_log_index=0):
        self.calls.append(("get_progress", after_log_index))
        return {"status": "idle", "logs": [], "next_log_index": after_log_index}

    def list_queue(self, *, kind="vietsub", q="", status="", source="", offset=0, limit=50):
        self.calls.append(("list_queue", kind, q, status, source, offset, limit))
        return {"kind": kind, "jobs": [{"id": "job-1", "status": "queued"}], "total": 1, "matched": 1}

    def get_job(self, job_id, *, kind="vietsub"):
        self.calls.append(("get_job", job_id, kind))
        if job_id == "missing":
            raise KeyError("Job not found")
        return {"kind": kind, "job": {"id": job_id, "status": "queued"}, "steps": []}

    def add_job(self, *, url, lang="ch", name="", channel_preset_id=None, autostart=False):
        self.calls.append(("add_job", url, lang, name, channel_preset_id, autostart))
        return {"job": {"id": "new-job", "source_url": url, "ocr_lang": lang}, "autostart": autostart}

    def start_queue(self):
        self.calls.append(("start_queue",))
        return {"status": "started"}

    def run_workflow(self, *, url="", lang="ch", name="", mode="single"):
        self.calls.append(("run_workflow", url, lang, name, mode))
        return {"status": "success", "mode": mode, "url": url}

    def retry_job(self, job_id):
        self.calls.append(("retry_job", job_id))
        return {"job": {"id": job_id, "status": "queued"}}

    def cancel_workflow(self):
        self.calls.append(("cancel_workflow",))
        return {"cancelled": True, "status": "cancelling"}

    def list_providers(self, *, kind=None):
        self.calls.append(("list_providers", kind))
        return {"providers": {"translation": [{"id": "deepseek"}]}, "plugins": []}

    def get_asr_status(self):
        self.calls.append(("get_asr_status",))
        return {"availability": {"available": False}, "asr": {"subtitle_source": "ocr"}}


class McpProtocolAndStdioTests(unittest.TestCase):
    def setUp(self):
        self.backend = FakeBackend()
        self.server = create_server(self.backend, version="3.0.0-test")

    def test_initialize_ping_tools_list_and_resources_list(self):
        init = self.server.handle_message({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2024-11-05"},
        })
        self.assertEqual(init["result"]["protocolVersion"], "2024-11-05")
        self.assertEqual(init["result"]["serverInfo"], {"name": "vietsub-studio", "version": "3.0.0-test"})
        # Unknown requested protocol falls back to latest supported version.
        init2 = self.server.handle_message({
            "jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}
        })
        self.assertEqual(init2["result"]["protocolVersion"], PROTOCOL_VERSION)
        # Notification produces no response.
        self.assertIsNone(self.server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertEqual(self.server.handle_message({"jsonrpc": "2.0", "id": 3, "method": "ping"})["result"], {})

        tools = self.server.handle_message({"jsonrpc": "2.0", "id": 4, "method": "tools/list"})["result"]["tools"]
        names = {tool["name"] for tool in tools}
        for expected in (
            "vietsub_get_status", "vietsub_get_progress", "vietsub_list_queue", "vietsub_get_job",
            "vietsub_add_job", "vietsub_start_queue", "vietsub_run_workflow", "vietsub_retry_job",
            "vietsub_cancel_workflow", "vietsub_list_providers", "vietsub_asr_status",
        ):
            self.assertIn(expected, names)

        resources = self.server.handle_message({"jsonrpc": "2.0", "id": 5, "method": "resources/list"})["result"]["resources"]
        self.assertEqual(
            {res["uri"] for res in resources},
            {"vietsub://status", "vietsub://queue", "vietsub://progress", "vietsub://providers"},
        )

    def test_tool_calls_resources_and_validation_errors(self):
        call_add = self.server.handle_message({
            "jsonrpc": "2.0",
            "id": "a",
            "method": "tools/call",
            "params": {
                "name": "vietsub_add_job",
                "arguments": {"url": "https://www.douyin.com/video/123", "lang": "ja", "name": "ep1", "autostart": True},
            },
        })
        self.assertFalse(call_add["result"]["isError"])
        self.assertEqual(call_add["result"]["structuredContent"]["job"]["id"], "new-job")
        self.assertEqual(self.backend.calls[-1], ("add_job", "https://www.douyin.com/video/123", "ja", "ep1", None, True))

        # Domain error turns into isError=True (not JSON-RPC crash).
        missing = self.server.handle_message({
            "jsonrpc": "2.0", "id": "b", "method": "tools/call",
            "params": {"name": "vietsub_get_job", "arguments": {"job_id": "missing"}},
        })
        self.assertTrue(missing["result"]["isError"])

        # Schema validation failures return -32602 Invalid params.
        for bad_args in (
            {"lang": "ch"},                             # missing required url
            {"url": 123},                               # wrong type
            {"url": "https://x", "lang": "xx"},         # invalid enum
            {"url": "https://x", "extra": True},        # additionalProperties=False
        ):
            reply = self.server.handle_message({
                "jsonrpc": "2.0", "id": "bad", "method": "tools/call",
                "params": {"name": "vietsub_add_job", "arguments": bad_args},
            })
            self.assertEqual(reply["error"]["code"], INVALID_PARAMS)

        # Unknown tool / method / parse / empty batch / invalid request.
        self.assertEqual(json.loads(self.server.handle_json_text("{bad"))["error"]["code"], PARSE_ERROR)
        self.assertEqual(self.server.handle_message([])["error"]["code"], INVALID_REQUEST)
        self.assertEqual(self.server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "unknown"})["error"]["code"], METHOD_NOT_FOUND)
        self.assertEqual(
            self.server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "resources/read", "params": {"uri": "vietsub://nope"}})["error"]["code"],
            INVALID_PARAMS,
        )

        # Reading all 4 resources succeeds.
        for uri in ("vietsub://status", "vietsub://queue", "vietsub://progress", "vietsub://providers"):
            res = self.server.handle_message({
                "jsonrpc": "2.0", "id": uri, "method": "resources/read", "params": {"uri": uri}
            })
            self.assertEqual(res["result"]["contents"][0]["uri"], uri)
            self.assertIsInstance(json.loads(res["result"]["contents"][0]["text"]), dict)

    def test_stdio_transport_roundtrips_requests_and_skips_notifications(self):
        lines = "\n".join([
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            "",
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "vietsub_get_status"}}),
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "vietsub_start_queue"}}),
            json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "vietsub_cancel_workflow"}}),
            json.dumps({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "vietsub_retry_job", "arguments": {"job_id": "j1"}}}),
            json.dumps({"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "vietsub_run_workflow", "arguments": {"mode": "queue"}}}),
            json.dumps({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "vietsub_asr_status"}}),
            json.dumps({"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "vietsub_list_providers", "arguments": {"kind": "tts"}}}),
        ]) + "\n"
        stdout = io.StringIO()
        self.assertEqual(serve_stdio(self.server, io.StringIO(lines), stdout), 0)
        replies = [json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual([r["id"] for r in replies], [1, 2, 3, 4, 5, 6, 7, 8])
        self.assertTrue(replies[1]["result"]["structuredContent"]["ready"])

    def test_batch_requests_and_string_tool_errors(self):
        custom = McpServer()
        custom.register_tool(ToolSpec(
            name="echo_str",
            description="returns plain string or raises ToolError",
            input_schema={"type": "object", "properties": {"fail": {"type": "boolean"}}, "additionalProperties": False},
            handler=lambda args: (_ for _ in ()).throw(ToolError("safe fail")) if args.get("fail") else "hello",
        ))
        batch = custom.handle_message([
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "echo_str", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "echo_str", "arguments": {"fail": True}}},
        ])
        self.assertEqual(len(batch), 2)
        self.assertEqual(batch[0]["result"]["content"][0]["text"], "hello")
        self.assertTrue(batch[1]["result"]["isError"])

    def test_schema_types_bounds_duplicate_registration_and_internal_errors(self):
        custom = McpServer()
        spec = ToolSpec(
            name="typed",
            description="checks all json schema types",
            input_schema={
                "type": "object",
                "properties": {
                    "num": {"type": "number", "minimum": 0.5, "maximum": 2.0},
                    "arr": {"type": "array"},
                    "obj": {"type": "object"},
                    "nil": {"type": "null"},
                    "cnt": {"type": "integer", "minimum": 1, "maximum": 5},
                },
                "additionalProperties": False,
            },
            handler=lambda args: {"ok": True, **args},
        )
        custom.register_tool(spec)
        with self.assertRaises(ValueError):
            custom.register_tool(spec)
        self.assertEqual(custom.tool_names(), ("typed",))
        self.assertEqual(custom.resource_uris(), ())

        ok = custom.handle_message({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "typed", "arguments": {"num": 1.25, "arr": [1], "obj": {"a": 1}, "nil": None, "cnt": 3}},
        })
        self.assertFalse(ok["result"]["isError"])

        for bad in ({"num": 0.1}, {"num": 3.0}, {"arr": "not-list"}, {"obj": 5}, {"cnt": True}):
            err = custom.handle_message({
                "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "typed", "arguments": bad},
            })
            self.assertEqual(err["error"]["code"], INVALID_PARAMS)

        # Malformed top-level message and non-object params.
        self.assertEqual(custom.handle_message("not-an-object")["error"]["code"], INVALID_REQUEST)
        self.assertEqual(custom.handle_message({"jsonrpc": "2.0", "id": 3, "method": "ping", "params": [1]})["error"]["code"], INVALID_PARAMS)
        self.assertEqual(custom.handle_message({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "typed", "arguments": "bad"}})["error"]["code"], INVALID_PARAMS)
        self.assertEqual(custom.handle_message({"jsonrpc": "2.0", "id": 5, "method": "resources/read", "params": {}})["error"]["code"], INVALID_PARAMS)

        # Unexpected exception inside a resource reader becomes redacted -32603 internal error.
        custom.register_tool(ToolSpec(
            name="boom",
            description="raises unexpected exception",
            input_schema={"type": "object", "properties": {}},
            handler=lambda _a: (_ for _ in ()).throw(ZeroDivisionError("div0")),
        ))
        crash = custom.handle_message({"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "boom"}})
        self.assertEqual(crash["error"]["code"], -32603)


class McpHttpSecurityTests(unittest.TestCase):
    def test_non_loopback_bind_is_refused(self):
        for bad_host in ("0.0.0.0", "192.168.1.5", "example.com"):
            with self.subTest(host=bad_host), self.assertRaises(ValueError):
                McpHttpConfig(host=bad_host, port=0)
        with self.assertRaises(ValueError):
            McpHttpConfig(port=70000)
        with self.assertRaises(ValueError):
            McpHttpConfig(endpoint="no-slash")
        with self.assertRaises(ValueError):
            McpHttpConfig(max_body_bytes=0)

    def test_token_file_atomic_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "mcp.token"
            write_token_file(path, "tok_abc123")
            self.assertEqual(read_token_file(path), "tok_abc123")
            empty = Path(tmp) / "empty.token"
            empty.write_text("   \n", encoding="utf-8")
            with self.assertRaises(ValueError):
                read_token_file(empty)

    def test_http_transport_enforces_token_host_origin_content_type_and_size(self):
        server = create_server(FakeBackend())
        config = McpHttpConfig(host="127.0.0.1", port=0, max_body_bytes=4096)
        with McpHttpServer(server, config) as httpd:
            self.assertNotEqual(httpd.token, app.API_TOKEN, "MCP HTTP token must be distinct from desktop API_TOKEN")

            def raw_request(method, path="/mcp", headers=None, body=b""):
                conn = http.client.HTTPConnection("127.0.0.1", httpd.port, timeout=5)
                try:
                    conn.request(method, path, body=body, headers=headers or {})
                    resp = conn.getresponse()
                    return resp.status, dict(resp.getheaders()), resp.read()
                finally:
                    conn.close()

            valid_headers = {
                "Authorization": f"Bearer {httpd.token}",
                "Content-Type": "application/json",
            }
            payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode("utf-8")

            # 1. Missing or wrong token -> 401
            status, headers, _ = raw_request("POST", headers={"Content-Type": "application/json"}, body=payload)
            self.assertEqual(status, 401)
            self.assertEqual(headers.get("WWW-Authenticate"), "Bearer")
            status, _, _ = raw_request("POST", headers={"Authorization": "Bearer wrong", "Content-Type": "application/json"}, body=payload)
            self.assertEqual(status, 401)

            # 2. Foreign Origin -> 403
            status, _, _ = raw_request("POST", headers={**valid_headers, "Origin": "https://evil.example"}, body=payload)
            self.assertEqual(status, 403)

            # 3. Foreign Host (DNS rebinding) -> 403
            status, _, _ = raw_request("POST", headers={**valid_headers, "Host": "evil.example:8765"}, body=payload)
            self.assertEqual(status, 403)

            # 4. Wrong endpoint -> 404; non-JSON -> 415; oversize -> 413; GET -> 405
            self.assertEqual(raw_request("POST", path="/wrong", headers=valid_headers, body=payload)[0], 404)
            self.assertEqual(raw_request("POST", headers={"Authorization": f"Bearer {httpd.token}", "Content-Type": "text/plain"}, body=b"hi")[0], 415)
            self.assertEqual(raw_request("POST", headers=valid_headers, body=b"x" * 5000)[0], 413)
            self.assertEqual(raw_request("GET", headers={"Authorization": f"Bearer {httpd.token}"})[0], 405)

            # 5. Valid Bearer request -> 200 with session header and security headers
            status, headers, body = raw_request("POST", headers=valid_headers, body=payload)
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["result"], {})
            self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
            self.assertEqual(headers.get("Cache-Control"), "no-store")
            session_id = headers.get(MCP_SESSION_HEADER)
            self.assertTrue(session_id)

            # 6. Alternative X-VietSub-MCP-Token header + notification -> 202
            notif = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode("utf-8")
            status, _, _ = raw_request(
                "POST",
                headers={MCP_TOKEN_HEADER: httpd.token, "Content-Type": "application/json", MCP_SESSION_HEADER: session_id},
                body=notif,
            )
            self.assertEqual(status, 202)

            # 7. DELETE session -> 204
            status, _, _ = raw_request("DELETE", headers={"Authorization": f"Bearer {httpd.token}", MCP_SESSION_HEADER: session_id})
            self.assertEqual(status, 204)


class DirectAndHttpBackendTests(unittest.TestCase):
    def test_direct_backend_reads_sqlite_filters_queues_and_redacts_editor_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "jobs.sqlite3"
            with jobstore.JobStore(db_path) as store:
                store.save_job("vietsub", "v1", "queued", {
                    "id": "v1", "source_url": "https://www.douyin.com/video/111", "video_id": "111",
                    "project_name": "Tiên Hiệp Tập 1", "source_type": "douyin", "status": "queued", "step": "resolve",
                })
                store.save_job("vietsub", "v2", "error", {
                    "id": "v2", "source_url": "https://www.youtube.com/watch?v=abc", "video_id": "abc",
                    "project_name": "Review Phim", "source_type": "youtube", "status": "error", "error": "network timeout",
                })
                store.record_step("vietsub", "v2", "download", "error", percent=45.0, detail="timeout")
                store.save_job("editor", "e1", "success", {
                    "id": "e1", "job_id": "v1", "action": "render", "status": "success", "phase": "done",
                    "percent": 100, "output_path": r"C:\secret\private.mp4",
                })
                store.save_job("upload", "u1", "scheduled", {
                    "id": "u1", "platform": "youtube", "profile_id": "p1", "status": "scheduled",
                    "metadata": {"title": "Episode 1"},
                })

            backend = DirectBackend(app_module=app, store_path=db_path)
            status = backend.get_status()
            self.assertEqual(status["queue_counts"]["vietsub"], {"queued": 1, "error": 1})
            self.assertEqual(status["queue_counts"]["editor"], {"success": 1})
            self.assertEqual(status["queue_counts"]["upload"], {"scheduled": 1})

            # Vietnamese accent-insensitive filtering on vietsub queue.
            filtered = backend.list_queue(kind="vietsub", q="tien hiep", status="queued")
            self.assertEqual([j["id"] for j in filtered["jobs"]], ["v1"])

            # Job inspection includes recorded steps.
            detail = backend.get_job("v2", kind="vietsub")
            self.assertEqual(detail["job"]["source_type"], "youtube")
            self.assertEqual(detail["steps"][0]["name"], "download")

            # Editor records must NEVER leak output_path from SQLite.
            editor_list = backend.list_queue(kind="editor")
            self.assertEqual(editor_list["total"], 1)
            self.assertNotIn("output_path", editor_list["jobs"][0])
            self.assertNotIn("private.mp4", json.dumps(editor_list))

            upload_list = backend.list_queue(kind="upload", q="episode")
            self.assertEqual([j["id"] for j in upload_list["jobs"]], ["u1"])

            providers_info = backend.list_providers(kind="translation")
            self.assertIn("deepseek", [item["id"] for item in providers_info["providers"]["translation"]])

    def test_http_api_backend_requires_loopback_and_explicit_token_and_calls_api(self):
        with self.assertRaises(ValueError):
            HttpApiBackend("https://remote.example", "tok")
        with self.assertRaises(ValueError):
            HttpApiBackend("http://127.0.0.1:5000", "")

        received = []

        class StubHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def _reply(self, status, data):
                body = json.dumps(data).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                received.append(("GET", self.path, self.headers.get("X-VietSub-Token")))
                if self.path == "/api/health":
                    self._reply(200, {"ready": True, "checks": {"videocr": {"ok": True}}})
                elif self.path.startswith("/api/queue"):
                    self._reply(200, {"jobs": [{"id": "j1"}], "total": 1, "matched": 1, "counts": {"queued": 1}, "running": False})
                elif self.path.startswith("/api/progress"):
                    self._reply(200, {"status": "idle", "logs": []})
                elif self.path == "/api/asr/status":
                    self._reply(200, {"available": True})
                else:
                    self._reply(404, {"error": "not found"})

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                received.append(("POST", self.path, self.headers.get("X-VietSub-Token"), body))
                if self.path == "/api/queue":
                    self._reply(201, {"id": "created-1", **body})
                elif self.path == "/api/queue/start":
                    self._reply(202, {"status": "started"})
                else:
                    self._reply(200, {"ok": True})

        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            backend = HttpApiBackend(f"http://127.0.0.1:{httpd.server_port}", "explicit-token-123")
            status = backend.get_status()
            self.assertTrue(status["ready"])
            added = backend.add_job(url="https://www.douyin.com/video/9", lang="ch", autostart=True)
            self.assertEqual(added["job"]["id"], "created-1")
            self.assertTrue(backend.get_asr_status()["available"])
            self.assertTrue(all(call[2] == "explicit-token-123" for call in received))
            # Never fetches "/" HTML to scrape a token!
            self.assertFalse(any(call[1] == "/" for call in received))
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_mcp_cli_stdio_smoke(self):
        request_line = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}) + "\n"
        out = io.StringIO()
        with (
            patch.object(mcp_cli, "_resolve_backend", return_value=FakeBackend()),
            patch("sys.stdin", io.StringIO(request_line)),
            patch("sys.stdout", out),
        ):
            code = mcp_cli.main(["--transport", "stdio"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue().strip())["result"], {})


if __name__ == "__main__":
    unittest.main()
