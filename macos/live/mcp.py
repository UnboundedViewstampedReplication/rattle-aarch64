#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Serve local Rattle observations and pre-staged trials over MCP stdio."""

import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import live

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
LIMIT = 65536
TOOLS = {
    "live_status": ("Inspect the active version without reading state.", {}, []),
    "live_pending": ("List this editor's staged proposals.", {}, []),
    "live_trace": ("Read up to 100 committed events visible to this editor.",
                   {"after": {"type": "integer", "minimum": 0, "maximum": 2**63 - 1}}, []),
    "live_trial": ("Compare a trusted proposal with the active version without saving results.",
                   {"ticket": {"type": "string", "pattern": "^[0-9a-f]{24}$"},
                    "action": {"type": "string", "pattern": "^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$"},
                    "words": {"type": "array", "items": {"type": "string", "maxLength": 256},
                              "maxItems": 32},
                    "migrated": {"type": "boolean"}}, ["ticket", "action"]),
}


def valid(data, spec):
    kind = spec["type"]
    if kind == "boolean":
        return isinstance(data, bool)
    if kind == "integer":
        return type(data) is int and spec["minimum"] <= data <= spec["maximum"]
    if kind == "array":
        return (isinstance(data, list) and len(data) <= spec["maxItems"]
                and all(valid(item, spec["items"]) for item in data))
    if kind == "string" and isinstance(data, str) and "\x00" not in data:
        if "pattern" in spec:
            return re.fullmatch(spec["pattern"], data) is not None
        return len(data) <= spec["maxLength"]
    return False


def failure(number, code, message):
    return {"jsonrpc": "2.0", "id": number, "error": {"code": code, "message": message}}


class Service:
    def __init__(self, options):
        self.options = options
        self.phase = "new"

    def call(self, name, args):
        # The owner fixes the context when starting this process. Client data
        # can never select another database, identity, executable or operation.
        try:
            result = live.editor_request(self.options.db, self.options.session,
                                         self.options.editor, name[5:],
                                         timeout=self.options.timeout, **args)
        except live.ERRORS:
            return {"isError": True, "content": [{"type": "text", "text":
                    "Operation failed. Check this editor's proposals and the current version."}]}
        return {"isError": False, "content": [{"type": "text", "text": live.encode(result)}]}

    def handle(self, request):
        if (not isinstance(request, dict) or request.get("jsonrpc") != "2.0"
                or not isinstance(request.get("method"), str)):
            return failure(None, -32600, "Invalid Request")
        method = request["method"]
        params = request.get("params", {})
        if "id" not in request:
            if (method == "notifications/initialized" and self.phase == "initializing"
                    and isinstance(params, dict)):
                self.phase = "ready"
            return None
        number = request["id"]
        if type(number) not in (str, int):
            return failure(None, -32600, "Invalid Request")
        if not isinstance(params, dict):
            return failure(number, -32602, "Invalid params")
        if method == "initialize":
            if self.phase != "new":
                return failure(number, -32600, "Already initialized")
            version = params.get("protocolVersion")
            if not isinstance(version, str):
                return failure(number, -32602, "Invalid protocolVersion")
            result = {"protocolVersion": version if version in VERSIONS else VERSIONS[0],
                      "capabilities": {"tools": {"listChanged": False}},
                      "serverInfo": {"name": "rattle-live", "version": "1.0"}}
            self.phase = "initializing"
        elif method == "ping":
            result = {}
        elif self.phase != "ready":
            return failure(number, -32002, "Initialize first")
        elif method == "tools/list":
            result = {"tools": [
                {"name": name, "description": about,
                 "inputSchema": {"type": "object", "properties": fields,
                                 "required": required, "additionalProperties": False}}
                for name, (about, fields, required) in TOOLS.items()]}
        elif method == "tools/call":
            name, args = params.get("name"), params.get("arguments", {})
            if (not isinstance(name, str) or name not in TOOLS or not isinstance(args, dict)
                    or params.keys() - {"name", "arguments", "_meta"}):
                return failure(number, -32602, "Invalid tool or arguments")
            _, fields, required = TOOLS[name]
            if (args.keys() - fields.keys() or not set(required) <= args.keys()
                    or not all(valid(value, fields[key]) for key, value in args.items())):
                return failure(number, -32602, "Invalid arguments")
            result = self.call(name, args)
        else:
            return failure(number, -32601, "Method not found")
        return {"jsonrpc": "2.0", "id": number, "result": result}


def invalid_number(_):
    raise ValueError("nonfinite JSON number")


def serve(options):
    service = Service(options)
    source = sys.stdin.buffer
    while True:
        line = source.readline(LIMIT + 1)
        if not line:
            return
        if len(line) > LIMIT:
            while line and not line.endswith(b"\n"):
                line = source.readline(LIMIT + 1)
            reply = failure(None, -32600, "Request exceeds 64 KiB")
        else:
            try:
                request = json.loads(line.decode("utf-8"), parse_constant=invalid_number)
                reply = service.handle(request)
            except (ValueError, RecursionError):
                reply = failure(None, -32700, "Parse error")
        if reply is not None:
            print(live.encode(reply), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True, help="trusted live SQLite database")
    parser.add_argument("--session", type=live.identifier, default="main")
    parser.add_argument("--editor", type=live.identifier, required=True)
    parser.add_argument("--timeout", type=live.seconds, default=5, help="trial timeout in seconds")
    options = parser.parse_args()
    if not options.db.is_file():
        parser.error("use an existing trusted database")
    serve(options)
