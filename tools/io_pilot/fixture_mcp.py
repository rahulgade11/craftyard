"""Minimal local stdio file-tool adapter; not a general filesystem server."""

import json
from pathlib import Path
import sys

from fixtures import FILES
from pilot import publish_new, source


def tool(name, fields, required):
    return {"name": name, "description": "Synthetic fixture " + name,
            "inputSchema": {"type": "object", "properties": {
                k: {"type": "integer" if k in ("start", "count") else "string"} for k in fields
            }, "required": required, "additionalProperties": False}}


def reply(method, params, root):
    if method == "initialize":
        return dict(protocolVersion=params["protocolVersion"], capabilities={"tools": {}, "resources": {}},
                    serverInfo={"name": "fixture", "version": "1"})
    if method == "resources/list":
        return {"resources": [dict(uri="fixture:///" + name, name=name, mimeType="text/plain")
                              for name in FILES]}
    if method == "resources/read":
        name = params["uri"].removeprefix("fixture:///")
        if params["uri"] != "fixture:///" + name:
            raise ValueError("invalid URI")
        return {"contents": [dict(uri=params["uri"], text=source(root, name))]}
    if method == "tools/list":
        return {"tools": [tool("read", ["path", "start", "count"], ["path"]),
                          tool("generate", ["spec", "reference", "target"],
                               ["spec", "reference", "target"]),
                          tool("create", ["target", "content"], ["target", "content"])]}
    if method != "tools/call":
        raise ValueError("unknown method")
    args = params["arguments"]
    if params["name"] == "read":
        lines = source(root, args["path"]).splitlines()
        start = args.get("start", 1)
        count = args.get("count", len(lines))
        if start < 1 or count < 1:
            raise ValueError("invalid range")
        result = "\n".join(lines[start-1:start-1+count])
    elif params["name"] == "create":
        publish_new(root, args["target"], args["content"])
        result = "Created " + args["target"]
    else:
        raise ValueError("generation requires successful opt-in delegation")
    return {"content": [{"type": "text", "text": result}]}


if __name__ == "__main__":
    while raw := sys.stdin.buffer.readline(32769):
        if len(raw) > 32768:
            sys.exit(1)
        msg = json.loads(raw)
        if "id" not in msg:
            continue
        envelope = {"jsonrpc": "2.0", "id": msg["id"]}
        try:
            envelope["result"] = reply(msg["method"], msg.get("params", {}), Path(sys.argv[1]))
        except (ValueError, KeyError, OSError):
            envelope["error"] = {"code": -32602, "message": "unsupported or invalid fixture operation"}
        print(json.dumps(envelope), flush=True)
