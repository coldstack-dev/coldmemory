"""Print MCP config for each client. It never edits a client's settings."""

import argparse
import json
import shlex
import sys
from pathlib import Path

CLIENTS = ("claude-code", "t3-code", "codex", "cursor", "antigravity")


def snippet(client, store, package_root=None, python=sys.executable, *, scope="private", trust_key=None, local_unsigned=False):
    root = package_root or Path(__file__).resolve().parent.parent
    server = {"command": python,
              "args": ["-m", "coldmemory.mcp_server", "--store", str(Path(store).expanduser().absolute())],
              "env": {"PYTHONPATH": str(root)}}
    if local_unsigned and scope == "private" and not trust_key:
        server["args"].append("--local-unsigned")
    elif trust_key and not local_unsigned:
        server["args"] += ["--scope", scope, "--trust-key", f"{scope}={Path(trust_key).expanduser().absolute()}"]
    else:
        raise ValueError("choose a trust key or explicit private local unsigned mode")
    if client == "claude-code":
        return f"claude mcp add-json --scope user coldmemory {shlex.quote(json.dumps(server))}"
    if client == "codex":
        return ("[mcp_servers.coldmemory]\n"
                f"command = {json.dumps(server['command'])}\nargs = {json.dumps(server['args'])}\n"
                f"env = {{ PYTHONPATH = {json.dumps(server['env']['PYTHONPATH'])} }}")
    if client == "t3-code":
        return json.dumps({"name": "coldmemory", "server": server}, indent=2)
    if client in ("cursor", "antigravity"):
        return json.dumps({"mcpServers": {"coldmemory": server}}, indent=2)
    raise ValueError("unknown client")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="coldmemory.hooks_snippet", description=__doc__)
    parser.add_argument("client", choices=CLIENTS)
    parser.add_argument("--store", required=True)
    parser.add_argument("--scope", default="private")
    parser.add_argument("--trust-key", type=Path, metavar="PUBKEY")
    parser.add_argument("--local-unsigned", action="store_true")
    args = parser.parse_args(argv)
    print(snippet(args.client, args.store, scope=args.scope, trust_key=args.trust_key, local_unsigned=args.local_unsigned))


if __name__ == "__main__":
    main()
