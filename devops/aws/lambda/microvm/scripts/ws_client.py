#!/usr/bin/env python3
"""Standalone WebSocket client for testing the Lambda MicroVMs POC."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

try:
    import websockets
except ImportError:
    print("ERROR: 'websockets' package not found. Install with: pip install websockets", file=sys.stderr)
    sys.exit(1)


async def run_client(
    url: str,
    token: str | None,
    port: int,
    command: str | None,
    tick_count: int | None,
) -> None:
    subprotocols = None
    if token:
        subprotocols = [
            "lambda-microvms",
            f"lambda-microvms.authentication.{token}",
            f"lambda-microvms.port.{port}",
        ]

    async with websockets.connect(url, subprotocols=subprotocols) as ws:
        welcome = json.loads(await ws.recv())
        print(f"<== {json.dumps(welcome)}")

        if command:
            await ws.send(json.dumps({"type": "shell", "command": command}))
            while True:
                msg = json.loads(await ws.recv())
                print(f"<== {json.dumps(msg)}")
                if msg.get("type") in {"exit", "error"}:
                    break
            return

        if tick_count:
            await ws.send(json.dumps({"type": "tick", "count": tick_count, "interval": 0.3}))
            for _ in range(tick_count):
                msg = json.loads(await ws.recv())
                print(f"<== {json.dumps(msg)}")
            return

        print("Interactive mode. Enter shell commands (or 'ping', 'tick', 'quit'):")
        while True:
            try:
                line = input("ws> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not line or line in {"quit", "exit"}:
                break
            if line == "ping":
                await ws.send(json.dumps({"type": "ping"}))
                print(f"<== {await ws.recv()}")
            elif line == "tick":
                await ws.send(json.dumps({"type": "tick", "count": 5, "interval": 0.3}))
                for _ in range(5):
                    print(f"<== {await ws.recv()}")
            else:
                await ws.send(json.dumps({"type": "shell", "command": line}))
                while True:
                    msg = json.loads(await ws.recv())
                    print(f"<== {json.dumps(msg)}")
                    if msg.get("type") in {"exit", "error"}:
                        break


def main() -> None:
    parser = argparse.ArgumentParser(description="WebSocket client for Lambda MicroVMs POC")
    parser.add_argument("--url", default="ws://localhost:8080/ws/terminal", help="WebSocket URL")
    parser.add_argument("--token", default=None, help="AWS MicroVM auth token (for wss://)")
    parser.add_argument("--port", type=int, default=8080, help="Target MicroVM port")
    parser.add_argument("--command", default=None, help="Run a single shell command and exit")
    parser.add_argument("--tick", type=int, default=None, help="Stream N heartbeats and exit")
    args = parser.parse_args()

    asyncio.run(run_client(args.url, args.token, args.port, args.command, args.tick))


if __name__ == "__main__":
    main()
