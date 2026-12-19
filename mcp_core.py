"""Nucleo MCP (JSON-RPC 2.0) para controlar el MK6.0.

Implementa el subconjunto necesario de MCP: initialize, ping, tools/list y
tools/call. No depende del transporte; sirve igual para stdio y Streamable HTTP.
"""

from __future__ import annotations

import json
import logging

from mk6_controller import ControllerError, MK6Controller

LOGGER = logging.getLogger("mk6.mcp")

SERVER_NAME = "mk6-motor-control"
SERVER_VERSION = "0.1.0"

PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
DEFAULT_PROTOCOL_VERSION = "2025-06-18"

INSTRUCTIONS = (
    "Controla un receptor Mould King MK6.0 (6 canales A..F) por BLE. "
    "Empieza con mk6_status, luego mk6_arm y mk6_connect (con el receptor "
    "encendido y en el slot correcto). Usa mk6_move o mk6_drive con duraciones "
    "cortas y valores bajos al probar. Todo movimiento termina solo en punto "
    "muerto, pero llama a mk6_stop ante cualquier duda y mk6_disarm al acabar. "
    "No hay acuse del receptor; el failsafe del receptor es de unos 2 s y el "
    "interruptor fisico es la unica parada de emergencia real."
)


def _tool(name: str, description: str, properties: dict | None = None,
          required: list[str] | None = None) -> dict:
    schema = {
        "type": "object",
        "properties": properties or {},
        "additionalProperties": False,
    }
    if required:
        schema["required"] = required
    return {"name": name, "description": description, "inputSchema": schema}


class MCPServer:
    """Servidor MCP de herramientas sobre un MK6Controller."""

    def __init__(self, controller: MK6Controller) -> None:
        self.controller = controller

    # -- catalogo de herramientas -------------------------------------------

    def tools(self) -> list[dict]:
        duration_schema = {
            "type": "integer",
            "minimum": 50,
            "maximum": self.controller.max_duration_ms,
            "default": self.controller.default_duration_ms,
            "description": "Duracion total de la maniobra en milisegundos; al terminar los canales vuelven a cero",
        }
        ramp_schema = {
            "type": "boolean",
            "default": True,
            "description": "Si es true, aplica rampa suave de subida y bajada",
        }
        slot_schema = {
            "type": "integer",
            "enum": [1, 2, 3],
            "description": "Slot del receptor elegido con su boton (1, 2 o 3)",
        }
        channel_props = {
            name: {
                "type": "number",
                "minimum": -1,
                "maximum": 1,
                "description": f"Canal {name}: -1 atras a tope, 0 parado, +1 adelante a tope",
            }
            for name in "ABCDEF"
        }
        return [
            _tool(
                "mk6_status",
                "Devuelve el estado del servicio, la radio, la sesion armada, la conexion y los seis canales. No mueve nada.",
            ),
            _tool(
                "mk6_arm",
                "Arma la sesion de control y reinicia el temporizador de inactividad. Sin armar no se puede conectar ni mover.",
                {"slot": slot_schema},
            ),
            _tool(
                "mk6_connect",
                "Emite la trama de conexion, espera la ventana indicada para encender el receptor y deja un mando neutral activo. Requiere estar armado.",
                {
                    "slot": slot_schema,
                    "wait_s": {
                        "type": "number",
                        "minimum": 0,
                        "maximum": 10,
                        "default": 0,
                        "description": "Segundos de espera tras emitir la conexion para encender el receptor",
                    },
                },
            ),
            _tool(
                "mk6_move",
                "Mueve los canales indicados durante duration_ms con rampa opcional. Los canales omitidos quedan a cero. Al terminar, todo vuelve a punto muerto.",
                {
                    "channels": {
                        "type": "object",
                        "properties": channel_props,
                        "additionalProperties": False,
                        "minProperties": 1,
                        "description": "Valores de los canales A..F entre -1 y +1",
                    },
                    "duration_ms": duration_schema,
                    "ramp": ramp_schema,
                },
                ["channels"],
            ),
            _tool(
                "mk6_drive",
                "Atajo para robot de orugas: mezcla throttle y steer en los canales A (izquierda) y B (derecha) durante duration_ms.",
                {
                    "throttle": {
                        "type": "number",
                        "minimum": -1,
                        "maximum": 1,
                        "description": "Gas de -1 a +1",
                    },
                    "steer": {
                        "type": "number",
                        "minimum": -1,
                        "maximum": 1,
                        "description": "Giro de -1 a +1",
                    },
                    "duration_ms": duration_schema,
                    "ramp": ramp_schema,
                },
                ["throttle", "steer"],
            ),
            _tool(
                "mk6_stop",
                "Parada inmediata: pone los seis canales a cero sin rampa y preempta cualquier movimiento en curso. Mantiene la sesion armada y el anuncio neutral.",
            ),
            _tool(
                "mk6_disarm",
                "Para los canales, deja un instante el mando neutral, desactiva el anuncio y desarma la sesion. Libera la radio.",
            ),
        ]

    # -- ejecucion de herramientas ------------------------------------------

    def _call_tool(self, name: str, arguments: dict) -> dict:
        if not isinstance(arguments, dict):
            raise ControllerError("arguments debe ser un objeto JSON")
        controller = self.controller
        if name == "mk6_status":
            return controller.status()
        if name == "mk6_arm":
            return controller.arm(slot=arguments.get("slot"))
        if name == "mk6_connect":
            return controller.connect(
                slot=arguments.get("slot"),
                wait_s=arguments.get("wait_s", 0.0),
            )
        if name == "mk6_move":
            if "channels" not in arguments:
                raise ControllerError("falta el argumento channels")
            ramp = arguments.get("ramp", True)
            if not isinstance(ramp, bool):
                raise ControllerError("ramp debe ser true o false")
            return controller.move(
                arguments["channels"],
                duration_ms=arguments.get("duration_ms"),
                ramp=ramp,
            )
        if name == "mk6_drive":
            if "throttle" not in arguments or "steer" not in arguments:
                raise ControllerError("faltan throttle o steer")
            ramp = arguments.get("ramp", True)
            if not isinstance(ramp, bool):
                raise ControllerError("ramp debe ser true o false")
            return controller.drive(
                arguments["throttle"],
                arguments["steer"],
                duration_ms=arguments.get("duration_ms"),
                ramp=ramp,
            )
        if name == "mk6_stop":
            return controller.stop()
        if name == "mk6_disarm":
            return controller.disarm()
        raise KeyError(name)

    def call_tool(self, name: str, arguments: dict) -> dict:
        try:
            result = self._call_tool(name, arguments)
        except ControllerError as exc:
            message = str(exc)
            return {
                "content": [{"type": "text", "text": json.dumps(
                    {"ok": False, "error": message}, ensure_ascii=False)}],
                "isError": True,
            }
        except Exception as exc:
            LOGGER.exception("error interno en la herramienta %s", name)
            message = f"error interno: {exc}"
            return {
                "content": [{"type": "text", "text": json.dumps(
                    {"ok": False, "error": message}, ensure_ascii=False)}],
                "isError": True,
            }
        text = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
        response = {"content": [{"type": "text", "text": text}]}
        if isinstance(result, dict):
            response["structuredContent"] = result
        return response

    # -- JSON-RPC ------------------------------------------------------------

    @staticmethod
    def _error(msg_id, code: int, message: str) -> dict:
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": code, "message": message},
        }

    @staticmethod
    def _result(msg_id, result) -> dict:
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def _negotiate_version(self, params: dict) -> str:
        requested = params.get("protocolVersion") if isinstance(params, dict) else None
        if requested in PROTOCOL_VERSIONS:
            return requested
        return DEFAULT_PROTOCOL_VERSION

    def _handle_request(self, message: dict, msg_id) -> dict:
        method = message.get("method")
        params = message.get("params")
        if not isinstance(method, str):
            return self._error(msg_id, -32600, "solicitud JSON-RPC invalida")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            return self._error(msg_id, -32602, "params debe ser un objeto")

        if method == "initialize":
            return self._result(
                msg_id,
                {
                    "protocolVersion": self._negotiate_version(params),
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                    "instructions": INSTRUCTIONS,
                },
            )
        if method == "ping":
            return self._result(msg_id, {})
        if method == "tools/list":
            return self._result(msg_id, {"tools": self.tools()})
        if method == "tools/call":
            name = params.get("name")
            if not isinstance(name, str) or not name:
                return self._error(msg_id, -32602, "falta el nombre de la herramienta")
            arguments = params.get("arguments", {})
            if not isinstance(arguments, dict):
                return self._error(msg_id, -32602, "arguments debe ser un objeto")
            if name not in {tool["name"] for tool in self.tools()}:
                return self._error(msg_id, -32602, f"herramienta desconocida: {name}")
            return self._result(msg_id, self.call_tool(name, arguments))
        if method == "resources/list":
            return self._result(msg_id, {"resources": []})
        if method == "prompts/list":
            return self._result(msg_id, {"prompts": []})
        return self._error(msg_id, -32601, f"metodo no encontrado: {method}")

    def handle_message(self, message) -> dict | None:
        if not isinstance(message, dict):
            return self._error(None, -32600, "el mensaje JSON-RPC debe ser un objeto")
        if message.get("jsonrpc") != "2.0":
            return self._error(message.get("id"), -32600, "jsonrpc debe ser '2.0'")
        if "method" not in message:
            return None if "id" not in message else self._error(
                message.get("id"), -32600, "falta method"
            )
        if "id" not in message:
            return None
        msg_id = message.get("id")
        try:
            return self._handle_request(message, msg_id)
        except Exception as exc:
            LOGGER.exception("error no controlado procesando %r", message.get("method"))
            return self._error(msg_id, -32603, f"error interno: {exc}")

    def handle_payload(self, payload):
        if isinstance(payload, list):
            responses = []
            for item in payload:
                response = self.handle_message(item)
                if response is not None:
                    responses.append(response)
            return responses or None
        return self.handle_message(payload)
