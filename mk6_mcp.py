#!/usr/bin/env python3
"""Servidor MCP para controlar un receptor Mould King MK6.0.

Transportes:
  http   Streamable HTTP en /mcp (recomendado para servicio local y LAN)
  stdio  JSON-RPC por entrada/salida estandar (un solo cliente local)

Ejemplos:
  python3 mk6_mcp.py --sim --insecure-no-auth
  python3 mk6_mcp.py --host 0.0.0.0 --env-file ../.env
  python3 mk6_mcp.py --transport stdio --sim
  sudo python3 mk6_mcp.py --host 0.0.0.0 --env-file ../.env

La configuracion se puede dar por CLI, variables de entorno o archivo .env.
Prioridad: CLI > entorno > .env > valores por defecto.
"""

from __future__ import annotations

import argparse
import hmac
import json
import logging
import os
import signal
import ssl
import sys
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from mcp_core import MCPServer, PROTOCOL_VERSIONS
from mk6_controller import MK6Controller

LOGGER = logging.getLogger("mk6.mcp")

ENV_PREFIX = "MK6_MCP_"


def load_env_file(path: str | os.PathLike[str]) -> dict[str, str]:
    values: dict[str, str] = {}
    with open(path, encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].lstrip()
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            if key:
                values[key] = value
    return values


def find_env_file(explicit: str | None) -> Path | None:
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"no existe el archivo de entorno: {path}")
        return path
    env_path = os.environ.get(ENV_PREFIX + "ENV_FILE")
    if env_path:
        path = Path(env_path).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"no existe el archivo de entorno: {path}")
        return path
    here = Path(__file__).resolve().parent
    for candidate in (
        Path.cwd() / ".env",
        here / ".env",
        here.parent / ".env",
    ):
        if candidate.is_file():
            return candidate
    return None


def _setting(cli_value, name: str, env_file: dict[str, str], default):
    if cli_value is not None:
        return cli_value
    if name in os.environ:
        return os.environ[name]
    if name in env_file:
        return env_file[name]
    return default


def _setting_bool(cli_value: bool, name: str, env_file: dict[str, str], default: bool) -> bool:
    if cli_value:
        return True
    raw = os.environ.get(name, env_file.get(name))
    if raw is None:
        return default
    return str(raw).strip().lower() in ("1", "true", "yes", "si", "on")


def _setting_float(cli_value, name: str, env_file: dict[str, str], default: float) -> float:
    value = _setting(cli_value, name, env_file, default)
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise SystemExit(f"valor invalido para {name}: {value!r}") from exc


def _setting_int(cli_value, name: str, env_file: dict[str, str], default: int) -> int:
    value = _setting(cli_value, name, env_file, default)
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise SystemExit(f"valor invalido para {name}: {value!r}") from exc


@dataclass
class ServerSettings:
    transport: str = "http"
    host: str = "127.0.0.1"
    port: int = 8765
    path: str = "/mcp"
    token: str | None = None
    insecure_no_auth: bool = False
    allowed_origins: tuple[str, ...] = field(default_factory=tuple)
    tls_cert: str | None = None
    tls_key: str | None = None
    max_body_bytes: int = 65536


def _is_loopback(host: str) -> bool:
    return host in ("127.0.0.1", "localhost", "::1")


class MCPHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, settings: ServerSettings, controller: MK6Controller):
        super().__init__(address, MCPRequestHandler)
        self.settings = settings
        self.mcp_server = MCPServer(controller)


class MCPRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "mk6-mcp/0.1"

    @property
    def settings(self) -> ServerSettings:
        return self.server.settings

    @property
    def mcp_server(self) -> MCPServer:
        return self.server.mcp_server

    def log_message(self, fmt: str, *args) -> None:
        LOGGER.info("%s %s", self.address_string(), fmt % args)

    def _send(self, status: int, body: bytes = b"", content_type: str = "application/json",
              headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        if content_type:
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _send_json(self, status: int, payload, headers: dict[str, str] | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", headers)

    def _json_rpc_error(self, status: int, code: int, message: str, msg_id=None,
                        headers: dict[str, str] | None = None) -> None:
        self._send_json(
            status,
            {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}},
            headers,
        )

    def _authorized(self) -> bool:
        if self.settings.insecure_no_auth:
            return True
        token = self.settings.token
        if not token:
            return False
        provided = self.headers.get("Authorization", "")
        expected = f"Bearer {token}"
        return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))

    def _origin_allowed(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        return origin in self.settings.allowed_origins

    def do_GET(self) -> None:
        self._send(405, b"", "application/json", {"Allow": "POST"})

    def do_DELETE(self) -> None:
        self._send(405, b"", "application/json", {"Allow": "POST"})

    def do_OPTIONS(self) -> None:
        self._send(405, b"", "application/json", {"Allow": "POST"})

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        if path != self.settings.path:
            self.close_connection = True
            self._send_json(404, {"error": "ruta no encontrada"})
            return
        if not self._origin_allowed():
            self.close_connection = True
            self._send_json(403, {"error": "origen no permitido"})
            return
        if not self._authorized():
            self.close_connection = True
            headers = {"WWW-Authenticate": "Bearer"}
            if not self.settings.token:
                self._json_rpc_error(401, -32001, "autenticacion requerida", headers=headers)
            else:
                self._json_rpc_error(401, -32001, "token invalido o ausente", headers=headers)
            return
        protocol_header = self.headers.get("MCP-Protocol-Version")
        if protocol_header and protocol_header not in PROTOCOL_VERSIONS + ("2024-11-05",):
            self.close_connection = True
            self._json_rpc_error(400, -32022, f"version de protocolo no soportada: {protocol_header}")
            return
        content_type = self.headers.get("Content-Type", "")
        if content_type and not content_type.lower().startswith("application/json"):
            self.close_connection = True
            self._json_rpc_error(415, -32600, "Content-Type debe ser application/json")
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self.close_connection = True
            self._json_rpc_error(411, -32600, "falta Content-Length valido")
            return
        if length < 0 or length > self.settings.max_body_bytes:
            self.close_connection = True
            self._json_rpc_error(413, -32600, "cuerpo demasiado grande")
            return
        body = self.rfile.read(length)
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            self._json_rpc_error(400, -32700, f"JSON invalido: {exc}", msg_id=None)
            return
        try:
            response = self.mcp_server.handle_payload(payload)
        except Exception as exc:
            LOGGER.exception("fallo procesando solicitud MCP")
            self._json_rpc_error(500, -32603, f"error interno: {exc}")
            return
        if response is None:
            self._send(202, b"")
            return
        self._send_json(200, response)


def serve_http(settings: ServerSettings, controller: MK6Controller,
               tls_context: ssl.SSLContext | None = None) -> int:
    server = MCPHTTPServer((settings.host, settings.port), settings, controller)
    if tls_context is not None:
        server.socket = tls_context.wrap_socket(server.socket, server_side=True)
    stopping = threading.Event()

    def _stop(signum, frame) -> None:
        if stopping.is_set():
            return
        stopping.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    old_int = signal.signal(signal.SIGINT, _stop)
    old_term = signal.signal(signal.SIGTERM, _stop)
    scheme = "https" if tls_context is not None else "http"
    LOGGER.info("Servidor MCP MK6 escuchando en %s://%s:%d%s", scheme, settings.host,
                settings.port, settings.path)
    if not _is_loopback(settings.host):
        LOGGER.info("Interfaz de red activa: usa token, firewall y TLS si el medio no es confiable")
    if settings.insecure_no_auth:
        LOGGER.warning("Autenticacion desactivada (--insecure-no-auth); solo para loopback/local")
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        signal.signal(signal.SIGINT, old_int)
        signal.signal(signal.SIGTERM, old_term)
        server.server_close()
        controller.close()
    return 0


def serve_stdio(mcp_server: MCPServer, controller: MK6Controller,
                instream=None, outstream=None) -> int:
    instream = instream or sys.stdin
    outstream = outstream or sys.stdout
    try:
        for raw in instream:
            line = raw.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError as exc:
                response = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"JSON invalido: {exc}"},
                }
            else:
                response = mcp_server.handle_payload(payload)
            if response is not None:
                outstream.write(json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n")
                outstream.flush()
    finally:
        controller.close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--transport", choices=("http", "stdio"), default=None,
                        help="transporte MCP (por defecto http)")
    parser.add_argument("--host", default=None, help="direccion de escucha HTTP (por defecto 127.0.0.1)")
    parser.add_argument("--port", type=int, default=None, help="puerto HTTP (por defecto 8765)")
    parser.add_argument("--path", default=None, help="ruta HTTP del endpoint (por defecto /mcp)")
    parser.add_argument("--hci", type=int, default=None, help="indice del adaptador hciN (por defecto 0)")
    parser.add_argument("--device", type=int, choices=(1, 2, 3), default=None,
                        help="slot por defecto del receptor (1..3)")
    parser.add_argument("--app-id", default=None, help="app_id de 2 bytes en hexadecimal (por defecto 7BA7)")
    parser.add_argument("--max-duration-ms", type=int, default=None,
                        help="duracion maxima de un movimiento en ms (por defecto 5000)")
    parser.add_argument("--default-duration-ms", type=int, default=None,
                        help="duracion por defecto de un movimiento en ms (por defecto 500)")
    parser.add_argument("--idle-release-s", type=float, default=None,
                        help="segundos de inactividad antes de desarmar (0 desactiva, por defecto 120)")
    parser.add_argument("--update-hz", type=float, default=None,
                        help="frecuencia del bucle de movimiento (por defecto 20)")
    parser.add_argument("--hard-reset", action="store_true", help="resetear el controlador al conectar")
    parser.add_argument("--sim", action="store_true", help="usar emisor simulado, sin tocar la radio")
    parser.add_argument("--env-file", default=None, help="archivo .env con la configuracion y el token")
    parser.add_argument("--token-file", default=None, help="archivo que contiene el token (alternativa a MK6_MCP_TOKEN)")
    parser.add_argument("--insecure-no-auth", action="store_true",
                        help="desactivar el token (solo permitido en loopback)")
    parser.add_argument("--allow-origin", action="append", default=None,
                        help="origen de navegador permitido; repetible")
    parser.add_argument("--tls-cert", default=None, help="certificado TLS PEM (opcional)")
    parser.add_argument("--tls-key", default=None, help="clave privada TLS PEM (opcional)")
    parser.add_argument("--max-body-bytes", type=int, default=None,
                        help="tamano maximo del cuerpo HTTP (por defecto 65536)")
    parser.add_argument("--log-level", default=None, help="nivel de log (INFO por defecto)")
    return parser


def build_settings(args) -> tuple[ServerSettings, MK6Controller]:
    env_path = find_env_file(args.env_file)
    env_file = load_env_file(env_path) if env_path else {}
    if env_path:
        LOGGER.info("Archivo de entorno cargado: %s", env_path)

    transport = _setting(args.transport, "MK6_MCP_TRANSPORT", env_file, "http")
    host = _setting(args.host, "MK6_MCP_HOST", env_file, "127.0.0.1")
    port = _setting_int(args.port, "MK6_MCP_PORT", env_file, 8765)
    path = _setting(args.path, "MK6_MCP_PATH", env_file, "/mcp")
    if not path.startswith("/"):
        path = "/" + path

    token = os.environ.get("MK6_MCP_TOKEN", env_file.get("MK6_MCP_TOKEN"))
    token_file = _setting(args.token_file, "MK6_MCP_TOKEN_FILE", env_file, None)
    if token_file:
        try:
            token = Path(token_file).expanduser().read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise SystemExit(f"no se pudo leer el token de {token_file}: {exc}") from exc
    if token == "":
        token = None

    insecure_no_auth = _setting_bool(
        args.insecure_no_auth, "MK6_MCP_INSECURE_NO_AUTH", env_file, False
    )
    if transport == "http":
        if insecure_no_auth and not _is_loopback(host):
            raise SystemExit("--insecure-no-auth solo se permite con host loopback")
        if not token and not insecure_no_auth:
            raise SystemExit(
                "falta el token: define MK6_MCP_TOKEN, usa --token-file o crea un .env"
            )

    origins_cli = args.allow_origin
    if origins_cli is not None:
        origins = tuple(dict.fromkeys(origins_cli))
    else:
        raw_origins = os.environ.get(
            "MK6_MCP_ALLOW_ORIGINS", env_file.get("MK6_MCP_ALLOW_ORIGINS", "")
        )
        origins = tuple(
            dict.fromkeys(o.strip() for o in raw_origins.split(",") if o.strip())
        )

    tls_cert = _setting(args.tls_cert, "MK6_MCP_TLS_CERT", env_file, None)
    tls_key = _setting(args.tls_key, "MK6_MCP_TLS_KEY", env_file, None)
    if bool(tls_cert) != bool(tls_key):
        raise SystemExit("TLS necesita tanto --tls-cert como --tls-key")

    settings = ServerSettings(
        transport=transport,
        host=host,
        port=port,
        path=path,
        token=token,
        insecure_no_auth=insecure_no_auth,
        allowed_origins=origins,
        tls_cert=tls_cert,
        tls_key=tls_key,
        max_body_bytes=_setting_int(args.max_body_bytes, "MK6_MCP_MAX_BODY_BYTES", env_file, 65536),
    )

    device = _setting_int(args.device, "MK6_MCP_SLOT", env_file, 1)
    app_id = _setting(args.app_id, "MK6_MCP_APP_ID", env_file, "7BA7")
    simulated = _setting_bool(args.sim, "MK6_MCP_SIM", env_file, False)
    hard_reset = _setting_bool(args.hard_reset, "MK6_MCP_HARD_RESET", env_file, False)
    controller = MK6Controller(
        hci=_setting_int(args.hci, "MK6_MCP_HCI", env_file, 0),
        device=device,
        app_id=app_id,
        max_duration_ms=_setting_int(args.max_duration_ms, "MK6_MCP_MAX_DURATION_MS", env_file, 5000),
        default_duration_ms=_setting_int(
            args.default_duration_ms, "MK6_MCP_DEFAULT_DURATION_MS", env_file, 500
        ),
        idle_release_s=_setting_float(
            args.idle_release_s, "MK6_MCP_IDLE_RELEASE_S", env_file, 120.0
        ),
        update_hz=_setting_float(args.update_hz, "MK6_MCP_UPDATE_HZ", env_file, 20.0),
        hard_reset=hard_reset,
        simulated=simulated,
    )
    return settings, controller


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    level = getattr(logging, str(args.log_level or os.environ.get("MK6_MCP_LOG_LEVEL", "INFO")).upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        settings, controller = build_settings(args)
    except SystemExit:
        raise
    except Exception as exc:
        print(f"ERROR de configuracion: {exc}", file=sys.stderr)
        return 2
    if settings.transport == "stdio":
        return serve_stdio(MCPServer(controller), controller)
    tls_context = None
    if settings.tls_cert and settings.tls_key:
        tls_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        try:
            tls_context.load_cert_chain(settings.tls_cert, settings.tls_key)
        except Exception as exc:
            controller.close()
            print(f"ERROR cargando TLS: {exc}", file=sys.stderr)
            return 2
    try:
        return serve_http(settings, controller, tls_context)
    except OSError as exc:
        controller.close()
        print(f"ERROR al escuchar en {settings.host}:{settings.port}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
