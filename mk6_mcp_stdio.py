#!/usr/bin/env python3
"""Puente stdio -> Streamable HTTP para el servidor MCP del MK6.0.

Sirve para clientes MCP que solo hablan stdio: el cliente lanza este script
como si fuera un servidor local y el puente reenvia cada mensaje JSON-RPC al
servidor HTTP (local o de la red) con el token Bearer.

Ejemplo:
  MK6_MCP_TOKEN=... python3 mk6_mcp_stdio.py --url http://127.0.0.1:8765/mcp
  python3 mk6_mcp_stdio.py --url http://192.168.1.43:8765/mcp --env-file ../.env
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

from mk6_mcp import find_env_file, load_env_file


def _error_response(msg_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _extract_id(payload):
    if isinstance(payload, dict) and "id" in payload:
        return payload.get("id")
    return None


class MCPHttpBridge:
    def __init__(self, url: str, token: str | None, timeout: float = 30.0) -> None:
        self.url = url
        self.token = token
        self.timeout = timeout

    def send(self, payload):
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        request = urllib.request.Request(self.url, data=body, headers=headers, method="POST")
        msg_id = _extract_id(payload)
        is_notification = isinstance(payload, dict) and "id" not in payload
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                status = response.status
                content_type = response.headers.get("Content-Type", "")
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            if raw:
                try:
                    return json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    pass
            if is_notification:
                return None
            return _error_response(msg_id, -32000, f"HTTP {exc.code}: {exc.reason}")
        except urllib.error.URLError as exc:
            if is_notification:
                return None
            return _error_response(msg_id, -32000, f"no se pudo contactar con el servidor: {exc.reason}")
        except TimeoutError:
            if is_notification:
                return None
            return _error_response(msg_id, -32000, "tiempo de espera agotado")
        if status in (202, 204) or not raw:
            return None
        text = raw.decode("utf-8", errors="replace").strip()
        if not text:
            return None
        if "text/event-stream" in content_type.lower():
            messages = []
            for line in text.splitlines():
                if line.startswith("data:"):
                    data = line[5:].strip()
                    if not data:
                        continue
                    try:
                        messages.append(json.loads(data))
                    except json.JSONDecodeError:
                        continue
            if not messages:
                return None
            return messages[0] if len(messages) == 1 else messages
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            if is_notification:
                return None
            return _error_response(msg_id, -32000, f"respuesta no JSON del servidor: {text[:200]}")


def serve_bridge(bridge: MCPHttpBridge, instream=None, outstream=None) -> int:
    instream = instream or sys.stdin
    outstream = outstream or sys.stdout
    for raw in instream:
        line = raw.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            response = _error_response(None, -32700, f"JSON invalido: {exc}")
            outstream.write(json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n")
            outstream.flush()
            continue
        response = bridge.send(payload)
        if response is not None:
            outstream.write(json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n")
            outstream.flush()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default=os.environ.get("MK6_MCP_URL"),
                        help="URL del endpoint MCP, por ejemplo http://192.168.1.43:8765/mcp")
    parser.add_argument("--token-file", default=None,
                        help="archivo que contiene solo el token")
    parser.add_argument("--env-file", default=None,
                        help="archivo .env del que leer MK6_MCP_TOKEN")
    parser.add_argument("--timeout", type=float, default=30.0,
                        help="tiempo maximo de espera de cada peticion HTTP")
    args = parser.parse_args(argv)
    if not args.url:
        print("ERROR: indica --url o define MK6_MCP_URL", file=sys.stderr)
        return 2
    env_file: dict[str, str] = {}
    try:
        path = find_env_file(args.env_file)
        if path is not None:
            env_file = load_env_file(path)
    except OSError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    token = os.environ.get("MK6_MCP_TOKEN", env_file.get("MK6_MCP_TOKEN"))
    if args.token_file:
        try:
            token = Path(args.token_file).expanduser().read_text(encoding="utf-8").strip()
        except OSError as exc:
            print(f"ERROR: no se pudo leer el token: {exc}", file=sys.stderr)
            return 2
    if token == "":
        token = None
    bridge = MCPHttpBridge(args.url, token, timeout=args.timeout)
    try:
        return serve_bridge(bridge)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
