"""MCP server tests: JSON-RPC 2.0 protocol, stdio transport, loopback HTTP security, and Direct/API backends."""
import http.client
import http.server
import io
import json
import os
import socket
import subprocess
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
from vietsub.services.mcp_http import is_loopback_host, is_valid_session_id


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

    def test_strict_host_origin_session_validation_and_custom_token_length(self):
        for good in ("127.0.0.1", "127.0.0.1:8765", "localhost", "LOCALHOST:80", "::1", "[::1]", "[::1]:8765"):
            with self.subTest(good=good):
                self.assertTrue(is_loopback_host(good))
        for bad in (
            "[::1].evil.example",
            "[::1].evil.example:8765",
            "[::1]:abc",
            "[::1]:0",
            "[::1]:70000",
            "[::1]:",
            "[::1",
            "[127.0.0.1]",
            "::1:8765",
            "127.0.0.1:abc",
            "127.0.0.1:0",
            "127.0.0.1:99999",
            "127.0.0.1:",
            "127.0.0.1:80:80",
            "localhost.evil.example",
            "",
            "localhost\r\nX-Inject: 1",
        ):
            with self.subTest(bad=bad):
                self.assertFalse(is_loopback_host(bad))

        self.assertTrue(is_valid_session_id("abc-123_XYZ.9"))
        for bad_sid in ("", "has space", "bad\r\nid", "../escape", "a" * 129, "semi;colon"):
            with self.subTest(bad_sid=bad_sid):
                self.assertFalse(is_valid_session_id(bad_sid))

        # Custom MCP token minimum length >= 16 characters.
        with self.assertRaisesRegex(ValueError, "at least 16"):
            McpHttpConfig(token="short_15_chars!")
        with self.assertRaisesRegex(ValueError, "at least 16"):
            McpHttpConfig(token="   ")
        with self.assertRaisesRegex(ValueError, "control characters"):
            McpHttpConfig(token="valid_token_16ch\n")
        ok_cfg = McpHttpConfig(token="valid_token_16ch", host="::1", port=0)
        self.assertEqual(ok_cfg.token, "valid_token_16ch")

        # Raw HTTP socket tests for duplicate Host, empty/duplicate Origin, [::1].evil.example, and bad session IDs.
        server = create_server(FakeBackend())
        config = McpHttpConfig(
            host="127.0.0.1",
            port=0,
            allow_origins=frozenset({"http://localhost:3000"}),
            max_sessions=2,
            session_ttl_seconds=60.0,
        )
        with McpHttpServer(server, config) as httpd:
            payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode("utf-8")

            def raw_wire(header_lines):
                req = (
                    "POST /mcp HTTP/1.1\r\n"
                    + "\r\n".join(header_lines)
                    + f"\r\nContent-Length: {len(payload)}\r\nConnection: close\r\n\r\n"
                ).encode("utf-8") + payload
                with socket.create_connection(("127.0.0.1", httpd.port), timeout=5) as sock:
                    sock.sendall(req)
                    chunks = []
                    while chunk := sock.recv(4096):
                        chunks.append(chunk)
                raw_resp = b"".join(chunks).decode("utf-8", "replace")
                status_line = raw_resp.splitlines()[0]
                return int(status_line.split()[1])

            auth = f"Authorization: Bearer {httpd.token}"
            ctype = "Content-Type: application/json"
            host_ok = f"Host: 127.0.0.1:{httpd.port}"

            self.assertEqual(raw_wire(["Host: [::1].evil.example", auth, ctype]), 403)
            self.assertEqual(raw_wire(["Host: 127.0.0.1:notaport", auth, ctype]), 403)
            self.assertEqual(raw_wire([host_ok, "Host: evil.example", auth, ctype]), 403)
            self.assertEqual(raw_wire([auth, ctype]), 403)
            self.assertEqual(raw_wire([host_ok, "Origin:", auth, ctype]), 403)
            self.assertEqual(raw_wire([host_ok, "Origin: http://localhost:3000", "Origin: https://evil.example", auth, ctype]), 403)
            self.assertEqual(raw_wire([host_ok, "Origin: http://localhost:3000", auth, ctype]), 200)
            self.assertEqual(raw_wire([host_ok, f"{MCP_SESSION_HEADER}: bad value!", auth, ctype]), 400)
            self.assertEqual(raw_wire([host_ok, f"{MCP_SESSION_HEADER}:", auth, ctype]), 400)

            # Session bounding and TTL eviction.
            srv = httpd._httpd
            srv.sessions.clear()
            s1 = srv.register_or_touch_session("sess-1", now=100.0)
            s2 = srv.register_or_touch_session("sess-2", now=101.0)
            srv.register_or_touch_session(s1, now=102.0)  # touch s1 so s2 is oldest
            s3 = srv.register_or_touch_session("sess-3", now=103.0)
            self.assertEqual(set(srv.sessions), {s1, s3})
            self.assertNotIn(s2, srv.sessions)
            # Expire all after TTL (60s).
            srv.prune_sessions(now=200.0)
            self.assertEqual(srv.sessions, {})

    def test_ipv6_loopback_mcp_server_and_http_api_backend(self):
        server = create_server(FakeBackend())
        config = McpHttpConfig(host="::1", port=0)
        try:
            httpd = McpHttpServer(server, config)
        except OSError as error:
            self.skipTest(f"IPv6 loopback unavailable in this environment: {error}")
        with httpd:
            self.assertTrue(httpd.url.startswith("http://[::1]:"))
            conn = http.client.HTTPConnection("::1", httpd.port, timeout=5)
            try:
                payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode("utf-8")
                conn.request(
                    "POST",
                    "/mcp",
                    body=payload,
                    headers={"Authorization": f"Bearer {httpd.token}", "Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                self.assertEqual(json.loads(resp.read())["result"], {})
            finally:
                conn.close()

        # HttpApiBackend wraps [::1] in Host header.
        seen_hosts = []

        class Ipv6StubServer(http.server.ThreadingHTTPServer):
            address_family = socket.AF_INET6

        class Ipv6StubHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def do_GET(self):
                seen_hosts.append(self.headers.get("Host"))
                body = json.dumps({"status": "idle", "logs": []}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        api_srv = Ipv6StubServer(("::1", 0), Ipv6StubHandler)
        thread = threading.Thread(target=api_srv.serve_forever, daemon=True)
        thread.start()
        try:
            api_port = api_srv.server_address[1]
            backend = HttpApiBackend(f"http://[::1]:{api_port}", "explicit-token-123")
            prog = backend.get_progress()
            self.assertEqual(prog["status"], "idle")
            self.assertEqual(seen_hosts, [f"[::1]:{api_port}"])
        finally:
            api_srv.shutdown()
            api_srv.server_close()

    def test_token_file_windows_acl_and_cli_short_token_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "owner.token"
            write_token_file(path, "0123456789abcdef_secret")
            self.assertEqual(read_token_file(path), "0123456789abcdef_secret")
            if os.name == "nt":
                icacls = os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32", "icacls.exe")
                acl_out = subprocess.run([icacls, str(path)], check=True, capture_output=True, text=True).stdout
                self.assertIn(":(R,W,D)", acl_out)
                self.assertNotIn("(I)", acl_out)

            # Empty token rejected.
            with self.assertRaises(ValueError):
                write_token_file(path, "   ")

            # Simulated icacls failure on Windows raises and leaves no temp file.
            if os.name == "nt":
                fail_path = Path(tmp) / "fail.token"
                failed_proc = subprocess.CompletedProcess(["icacls"], 5, stdout="", stderr="Access denied")
                with (
                    patch("vietsub.services.mcp_http.subprocess.run", return_value=failed_proc),
                    self.assertRaisesRegex(RuntimeError, "icacls"),
                ):
                    write_token_file(fail_path, "0123456789abcdef")
                self.assertFalse(fail_path.exists())

        # CLI rejects short custom MCP tokens.
        err = io.StringIO()
        with patch.object(mcp_cli, "_resolve_backend", return_value=FakeBackend()), patch("sys.stderr", err):
            code = mcp_cli.main(["--transport", "http", "--port", "0", "--token", "too-short"])
        self.assertEqual(code, 1)
        self.assertIn("16", err.getvalue())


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

    def test_http_api_backend_get_job_editor_paginates_within_limit_200(self):
        requested_paths = []
        tasks = [{"id": f"ed-{i}", "status": "success", "action": "render"} for i in range(250)]

        class EditorApiHandler(http.server.BaseHTTPRequestHandler):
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
                requested_paths.append(self.path)
                if self.path.startswith("/api/editor/history"):
                    from urllib.parse import parse_qs, urlparse

                    qs = parse_qs(urlparse(self.path).query)
                    limit = int(qs.get("limit", ["50"])[0])
                    offset = int(qs.get("offset", ["0"])[0])
                    if limit > 200 or limit < 1:
                        self._reply(400, {"error": "limit must be between 1 and 200"})
                        return
                    self._reply(200, {"available": True, "total": len(tasks), "tasks": tasks[offset:offset + limit]})
                else:
                    self._reply(404, {"error": "not found"})

        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), EditorApiHandler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            backend = HttpApiBackend(f"http://127.0.0.1:{httpd.server_port}", "explicit-token-123")
            found = backend.get_job("ed-240", kind="editor")
            self.assertEqual(found["kind"], "editor")
            self.assertEqual(found["job"]["id"], "ed-240")
            # Must never send limit > 200.
            self.assertTrue(all("limit=200" in p for p in requested_paths))
            self.assertEqual(len(requested_paths), 2)

            # list_queue(kind="editor", limit=500) also clamps to 200.
            page = backend.list_queue(kind="editor", limit=500)
            self.assertEqual(len(page["tasks"]), 200)
            self.assertIn("limit=200", requested_paths[-1])

            with self.assertRaises(KeyError):
                backend.get_job("missing-ed", kind="editor")
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_direct_backend_passes_read_only_when_jobstore_supports_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "jobs.sqlite3"
            with jobstore.JobStore(db_path) as store:
                store.save_job("vietsub", "v1", "queued", {"id": "v1", "status": "queued"})

            seen_flags = []
            real_store = jobstore.JobStore

            class ReadOnlyAwareStore:
                def __init__(self, path, *, read_only=False):
                    seen_flags.append(read_only)
                    self._inner = real_store(path)

                def __enter__(self):
                    return self._inner.__enter__()

                def __exit__(self, *exc):
                    return self._inner.__exit__(*exc)

            backend = DirectBackend(app_module=app, store_path=db_path)
            with patch.object(jobstore, "JobStore", ReadOnlyAwareStore):
                backend.get_status()
                backend.list_queue(kind="vietsub")
                backend.get_job("v1", kind="vietsub")
            self.assertEqual(seen_flags, [True, True, True])

    def test_mcp_http_closes_rejected_post_and_validates_headers_and_host(self):
        token = "t" * 32
        cfg = McpHttpConfig(host="  127.0.0.1  ", port=0, token=token)
        self.assertEqual(cfg.host, "127.0.0.1")
        body = b'{"jsonrpc":"2.0","id":1,"method":"ping"}'
        with McpHttpServer(McpServer(), cfg) as srv:
            port = srv.port
            for label, extra_hdr, expected in (
                ("fake content-type", "Content-Type: text/plain; x=application/json\r\n", b" 415 "),
                ("duplicate content-type", "Content-Type: application/json\r\nContent-Type: text/plain\r\n", b" 415 "),
                ("transfer-encoding", "Content-Type: application/json\r\nTransfer-Encoding: chunked\r\n", b" 400 "),
            ):
                with self.subTest(label=label), socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
                    req = (
                        f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                        f"Authorization: Bearer {token}\r\n{extra_hdr}"
                        f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
                    ).encode() + body
                    sock.sendall(req)
                    reply = sock.recv(4096)
                    self.assertIn(expected, reply.split(b"\r\n", 1)[0])

            # Rejected POST with unread body containing a pipelined valid request must close after 1 response.
            smuggled = (
                f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                f"Authorization: Bearer {token}\r\nContent-Type: application/json\r\n"
                f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
            ).encode() + body
            outer = (
                f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                f"Authorization: Bearer {'x' * 32}\r\nContent-Type: application/json\r\n"
                f"Content-Length: {len(smuggled)}\r\n\r\n"
            ).encode() + smuggled
            with socket.create_connection(("127.0.0.1", port), timeout=3) as sock:
                sock.sendall(outer)
                chunks = []
                while True:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    chunks.append(chunk)
                raw_reply = b"".join(chunks)
                self.assertEqual(raw_reply.count(b"HTTP/1.1 "), 1)
                self.assertIn(b" 401 ", raw_reply.split(b"\r\n", 1)[0])

    def test_write_token_file_rejects_junction_parent_directory(self):
        if os.name != "nt":
            self.skipTest("Windows NTFS junction test")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = root / "outside"
            outside.mkdir()
            junction = root / "link_parent"
            subprocess.run(["cmd", "/c", "mklink", "/J", str(junction), str(outside)], check=True, capture_output=True)
            try:
                with self.assertRaises(OSError):
                    write_token_file(junction / "mcp.token", "0123456789abcdef_secret")
                self.assertFalse((outside / "mcp.token").exists())
            finally:
                subprocess.run(["cmd", "/c", "rmdir", str(junction)], check=False, capture_output=True)

    def test_http_backend_falls_back_to_queue_on_409_and_handles_non_json_error(self):
        class _Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def do_GET(self):
                if self.path == "/api/projects/queued-1":
                    payload = json.dumps({"error": "Job chưa tạo bộ file dự án."}).encode("utf-8")
                    self.send_response(409)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                elif self.path.startswith("/api/queue?"):
                    payload = json.dumps({"total": 1, "jobs": [{"id": "queued-1", "status": "queued", "step": "resolve"}]}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                else:
                    body_html = b"<html><body>404 Not Found</body></html>"
                    self.send_response(404)
                    self.send_header("Content-Type", "text/html")
                    self.send_header("Content-Length", str(len(body_html)))
                    self.end_headers()
                    self.wfile.write(body_html)

        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            backend = HttpApiBackend(f"http://127.0.0.1:{httpd.server_port}", "valid-token-123456")
            found = backend.get_job("queued-1", kind="vietsub")
            self.assertEqual(found["kind"], "vietsub")
            self.assertEqual(found["job"]["status"], "queued")
            with self.assertRaisesRegex(RuntimeError, r"HTTP 404:"):
                backend.get_job("missing-html", kind="vietsub")
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main()
