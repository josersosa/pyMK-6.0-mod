"""Pruebas del nucleo MCP (JSON-RPC y herramientas) sin red ni radio."""

import unittest

import mcp_core
import mk6_controller as ctrl


class MCPCoreBase(unittest.TestCase):
    def setUp(self):
        self.controller = ctrl.MK6Controller(simulated=True, idle_release_s=0, update_hz=50)
        self.addCleanup(self.controller.close)
        self.server = mcp_core.MCPServer(self.controller)

    def req(self, method, params=None, msg_id=1):
        message = {"jsonrpc": "2.0", "id": msg_id, "method": method}
        if params is not None:
            message["params"] = params
        return self.server.handle_payload(message)


class TestCicloDeVida(MCPCoreBase):
    def test_initialize(self):
        result = self.req(
            "initialize",
            {"protocolVersion": "2025-11-25", "clientInfo": {"name": "test", "version": "1"}},
        )["result"]
        self.assertEqual(result["protocolVersion"], "2025-11-25")
        self.assertEqual(result["serverInfo"]["name"], "mk6-motor-control")
        self.assertIn("tools", result["capabilities"])
        self.assertIn("mk6_arm", result["instructions"])

    def test_ping_y_notificaciones(self):
        self.assertEqual(self.req("ping")["result"], {})
        self.assertIsNone(
            self.server.handle_payload({"jsonrpc": "2.0", "method": "notifications/initialized"})
        )

    def test_metodo_desconocido(self):
        response = self.req("no/existe")
        self.assertEqual(response["error"]["code"], -32601)

    def test_mensaje_invalido(self):
        response = self.server.handle_payload("no es un objeto")
        self.assertEqual(response["error"]["code"], -32600)
        response = self.server.handle_payload({"jsonrpc": "1.0", "id": 1, "method": "ping"})
        self.assertEqual(response["error"]["code"], -32600)

    def test_lote(self):
        response = self.server.handle_payload(
            [
                {"jsonrpc": "2.0", "id": 1, "method": "ping"},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "ping"},
            ]
        )
        self.assertEqual(len(response), 2)
        self.assertEqual([item["id"] for item in response], [1, 2])


class TestHerramientas(MCPCoreBase):
    def call(self, name, arguments=None):
        params = {"name": name}
        if arguments is not None:
            params["arguments"] = arguments
        return self.req("tools/call", params)["result"]

    def test_lista_de_herramientas(self):
        tools = self.req("tools/list")["result"]["tools"]
        names = [tool["name"] for tool in tools]
        self.assertEqual(
            names,
            [
                "mk6_status",
                "mk6_arm",
                "mk6_connect",
                "mk6_move",
                "mk6_drive",
                "mk6_stop",
                "mk6_disarm",
            ],
        )
        for tool in tools:
            self.assertEqual(tool["inputSchema"]["type"], "object")

    def test_flujo_arm_connect_move_stop_disarm(self):
        status = self.call("mk6_status")["structuredContent"]
        self.assertFalse(status["armed"])
        error = self.call("mk6_move", {"channels": {"A": 0.5}})
        self.assertTrue(error["isError"])

        armed = self.call("mk6_arm", {})["structuredContent"]
        self.assertTrue(armed["armed"])
        connected = self.call("mk6_connect", {"wait_s": 0})["structuredContent"]
        self.assertTrue(connected["connected"])
        moved = self.call(
            "mk6_move", {"channels": {"A": 0.5}, "duration_ms": 100, "ramp": False}
        )
        self.assertNotIn("isError", moved)
        self.assertEqual(moved["structuredContent"]["bytes"], [0x80] * 6)
        stopped = self.call("mk6_stop")["structuredContent"]
        self.assertTrue(stopped["armed"])
        disarmed = self.call("mk6_disarm")["structuredContent"]
        self.assertFalse(disarmed["armed"])
        self.assertFalse(disarmed["advertising"])

    def test_errores_de_herramienta(self):
        result = self.call("mk6_move", {"channels": {"A": 0.5}})
        self.assertTrue(result["isError"])
        self.assertIn("armado", result["content"][0]["text"])
        result = self.call("mk6_arm", {"slot": 9})
        self.assertTrue(result["isError"])

    def test_herramienta_desconocida(self):
        response = self.req("tools/call", {"name": "mk6_no_existe", "arguments": {}})
        self.assertEqual(response["error"]["code"], -32602)

    def test_falta_nombre_o_argumentos(self):
        response = self.req("tools/call", {})
        self.assertEqual(response["error"]["code"], -32602)
        response = self.req("tools/call", {"name": "mk6_move", "arguments": []})
        self.assertEqual(response["error"]["code"], -32602)

    def test_drive(self):
        self.call("mk6_arm", {})
        self.call("mk6_connect", {})
        result = self.call(
            "mk6_drive", {"throttle": 0.5, "steer": 0.2, "duration_ms": 100, "ramp": False}
        )
        self.assertNotIn("isError", result)
        self.assertEqual(result["structuredContent"]["bytes"], [0x80] * 6)


if __name__ == "__main__":
    unittest.main(verbosity=2)
