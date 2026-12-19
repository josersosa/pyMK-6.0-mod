"""Pruebas de los transportes MCP: HTTP, stdio directo y puente stdio.

Todas usan emisor simulado; no tocan la radio ni necesitan root.
"""

import http.client
import io
import json
import threading
import unittest

import mcp_core
import mk6_controller as ctrl
import mk6_mcp
import mk6_mcp_stdio


class HTTPBase(unittest.TestCase):
    def setUp(self):
        self.controller = ctrl.MK6Controller(simulated=True, idle_release_s=0, update_hz=50)
        self.settings = mk6_mcp.ServerSettings(
            host="127.0.0.1",
            port=0,
            token="secreto",
            path="/mcp",
            allowed_origins=("http://cliente.local",),
            max_body_bytes=1024,
        )
        self.server = mk6_mcp.MCPHTTPServer(("127.0.0.1", 0), self.settings, self.controller)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        self.thread.start()

        def cleanup():
            self.server.shutdown()
            self.thread.join(timeout=2.0)
            self.server.server_close()
            self.controller.close()

        self.addCleanup(cleanup)

    def request(self, method, path, payload=None, token="secreto", headers=None, body=None):
        if body is None and payload is not None:
            body = json.dumps(payload).encode("utf-8")
        headers = dict(headers or {})
        headers.setdefault("Content-Type", "application/json")
        if token is not None:
            headers.setdefault("Authorization", f"Bearer {token}")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        data = response.read()
        status = response.status
        response_headers = {k.lower(): v for k, v in response.getheaders()}
        conn.close()
        return status, response_headers, data

    def post(self, payload, **kwargs):
        return self.request("POST", kwargs.pop("path", "/mcp"), payload, **kwargs)


class TestHTTP(HTTPBase):
    def test_initialize_y_notificacion(self):
        status, headers, data = self.post(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-11-25"},
            }
        )
        self.assertEqual(status, 200)
        self.assertIn("application/json", headers["content-type"])
        result = json.loads(data)["result"]
        self.assertEqual(result["protocolVersion"], "2025-11-25")
        self.assertIn("mk6_arm", result["instructions"])

        status, _, data = self.post(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}
        )
        self.assertEqual(status, 202)
        self.assertEqual(data, b"")

    def test_autenticacion(self):
        payload = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
        status, headers, data = self.post(payload, token=None)
        self.assertEqual(status, 401)
        self.assertIn("bearer", headers.get("www-authenticate", "").lower())
        self.assertEqual(headers.get("connection", "").lower(), "close")
        self.assertEqual(json.loads(data)["error"]["code"], -32001)
        status, _, _ = self.post(payload, token="malo")
        self.assertEqual(status, 401)
        status, _, _ = self.post(payload)
        self.assertEqual(status, 200)

    def test_insecure_no_auth_ignora_token(self):
        self.settings.insecure_no_auth = True
        status, _, _ = self.post(
            {"jsonrpc": "2.0", "id": 1, "method": "ping"}, token=None
        )
        self.assertEqual(status, 200)

    def test_get_rechazado(self):
        status, headers, _ = self.request("GET", "/mcp", token="secreto")
        self.assertEqual(status, 405)
        self.assertEqual(headers.get("allow"), "POST")

    def test_ruta_incorrecta(self):
        status, _, _ = self.post({"jsonrpc": "2.0", "id": 1, "method": "ping"}, path="/otro")
        self.assertEqual(status, 404)

    def test_origen(self):
        payload = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
        status, _, _ = self.post(payload, headers={"Origin": "http://malicioso.example"})
        self.assertEqual(status, 403)
        status, _, _ = self.post(payload, headers={"Origin": "http://cliente.local"})
        self.assertEqual(status, 200)
        status, _, _ = self.post(payload)
        self.assertEqual(status, 200)

    def test_json_invalido(self):
        status, _, data = self.post(None, body=b"{malo")
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(data)["error"]["code"], -32700)

    def test_cuerpo_demasiado_grande(self):
        status, _, _ = self.post(None, body=b"x" * 2048)
        self.assertEqual(status, 413)

    def test_content_type_incorrecto(self):
        status, _, _ = self.post(
            None, body=b"{}", headers={"Content-Type": "text/plain"}
        )
        self.assertEqual(status, 415)

    def test_version_no_soportada(self):
        payload = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
        status, _, data = self.post(payload, headers={"MCP-Protocol-Version": "1900-01-01"})
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(data)["error"]["code"], -32022)

    def test_herramientas_por_http(self):
        status, _, data = self.post(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
             "params": {"name": "mk6_arm", "arguments": {}}}
        )
        self.assertEqual(status, 200)
        result = json.loads(data)["result"]
        self.assertTrue(result["structuredContent"]["armed"])
        status, _, data = self.post(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
        )
        names = [tool["name"] for tool in json.loads(data)["result"]["tools"]]
        self.assertIn("mk6_move", names)

    def test_lote(self):
        status, _, data = self.post(
            [
                {"jsonrpc": "2.0", "id": 1, "method": "ping"},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "ping"},
            ]
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(data)), 2)

    def test_puente_http(self):
        bridge = mk6_mcp_stdio.MCPHttpBridge(
            f"http://127.0.0.1:{self.port}/mcp", "secreto", timeout=5
        )
        result = bridge.send({"jsonrpc": "2.0", "id": 1, "method": "ping"})
        self.assertEqual(result["result"], {})
        malo = mk6_mcp_stdio.MCPHttpBridge(
            f"http://127.0.0.1:{self.port}/mcp", "malo", timeout=5
        )
        result = malo.send({"jsonrpc": "2.0", "id": 1, "method": "ping"})
        self.assertEqual(result["error"]["code"], -32001)

        entrada = io.StringIO(
            '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}\n'
            '{"jsonrpc":"2.0","method":"notifications/initialized"}\n'
            '{"jsonrpc":"2.0","id":2,"method":"tools/list"}\n'
        )
        salida = io.StringIO()
        mk6_mcp_stdio.serve_bridge(bridge, instream=entrada, outstream=salida)
        lines = [json.loads(line) for line in salida.getvalue().splitlines()]
        self.assertEqual([item["id"] for item in lines], [1, 2])
        self.assertIn("tools", lines[1]["result"])


class TestStdio(unittest.TestCase):
    def test_stdio_directo(self):
        controller = ctrl.MK6Controller(simulated=True, idle_release_s=0, update_hz=50)
        self.addCleanup(controller.close)
        server = mcp_core.MCPServer(controller)
        entrada = io.StringIO(
            '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}\n'
            '{"jsonrpc":"2.0","method":"notifications/initialized"}\n'
            '{"jsonrpc":"2.0","id":2,"method":"tools/call",'
            '"params":{"name":"mk6_status","arguments":{}}}\n'
        )
        salida = io.StringIO()
        mk6_mcp.serve_stdio(server, controller, instream=entrada, outstream=salida)
        lines = [json.loads(line) for line in salida.getvalue().splitlines()]
        self.assertEqual([item["id"] for item in lines], [1, 2])
        self.assertTrue(lines[1]["result"]["structuredContent"]["ok"])

    def test_stdio_json_invalido(self):
        controller = ctrl.MK6Controller(simulated=True, idle_release_s=0, update_hz=50)
        self.addCleanup(controller.close)
        server = mcp_core.MCPServer(controller)
        entrada = io.StringIO("{malo\n")
        salida = io.StringIO()
        mk6_mcp.serve_stdio(server, controller, instream=entrada, outstream=salida)
        line = json.loads(salida.getvalue().strip())
        self.assertEqual(line["error"]["code"], -32700)


if __name__ == "__main__":
    unittest.main(verbosity=2)
