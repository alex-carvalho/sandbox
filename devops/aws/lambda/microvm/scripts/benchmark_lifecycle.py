#!/usr/bin/env python3
"""End-to-end test and lifecycle benchmark for AWS Lambda MicroVMs POC."""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import time
import urllib.error
import urllib.request
from typing import Any

try:
    import websockets
except ImportError:
    websockets = None


def http_json(
    url: str,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    req_headers = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} on {url}: {body}") from exc


def run_aws_cli(args: list[str], region: str) -> dict[str, Any]:
    cmd = ["aws", "lambda-microvms", "--region", region, "--output", "json", *args]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed: {' '.join(cmd)}\n{proc.stderr.strip()}")
    return json.loads(proc.stdout) if proc.stdout.strip() else {}


def poll_microvm_status(microvm_id: str, target_status: str, region: str, timeout_s: int = 180) -> dict[str, Any]:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        info = run_aws_cli(["get-microvm", "--microvm-identifier", microvm_id], region)
        status = info.get("state")
        if status == target_status:
            return info
        if status in {"FAILED", "TERMINATED", "TERMINATING"} and target_status != status:
            raise RuntimeError(f"MicroVM {microvm_id} entered unexpected state: {status}")
        time.sleep(1.0)
    raise TimeoutError(f"Timed out waiting for MicroVM {microvm_id} to reach {target_status}")


def resolve_image_arn(image: str, region: str) -> str:
    if image.startswith("arn:"):
        return image
    resp = run_aws_cli(["list-microvm-images", "--name-filter", image], region)
    for item in resp.get("items", []):
        if item.get("name") == image:
            return item["imageArn"]
    raise RuntimeError(f"MicroVM image '{image}' not found in region {region}")


async def test_websocket(ws_url: str, token: str | None = None, port: int = 8080) -> bool:
    if websockets is None:
        print("  [SKIP] 'websockets' package not installed locally; skipping WS test.")
        return False

    subprotocols = None
    if token:
        subprotocols = [
            "lambda-microvms",
            f"lambda-microvms.authentication.{token}",
            f"lambda-microvms.port.{port}",
        ]

    async with websockets.connect(ws_url, subprotocols=subprotocols) as ws:
        welcome = json.loads(await ws.recv())
        assert welcome.get("type") == "welcome", f"Unexpected welcome: {welcome}"

        await ws.send(json.dumps({"type": "ping"}))
        pong = json.loads(await ws.recv())
        assert pong.get("type") == "pong", f"Unexpected pong: {pong}"

        await ws.send(json.dumps({"type": "shell", "command": "echo ws_ok && uname -m"}))
        lines: list[str] = []
        while True:
            msg = json.loads(await ws.recv())
            if msg.get("type") == "output":
                lines.append(msg.get("line", ""))
            elif msg.get("type") == "exit":
                assert msg.get("returncode") == 0
                break
        assert "ws_ok" in lines, f"Unexpected WS output: {lines}"
    return True


def run_sandbox_checks(base_url: str, headers: dict[str, str] | None = None) -> str:
    print("==> Testing /health...")
    health = http_json(f"{base_url}/health", headers=headers)
    boot_id = health["boot_id"]
    print(f"    boot_id={boot_id} | pid={health['pid']} | arch={health['machine']}")

    print("==> Testing stateful Python sandbox (/exec/python)...")
    r1 = http_json(
        f"{base_url}/exec/python",
        method="POST",
        payload={"code": "x = 21\nsecret = 'survived_suspend'\nprint('defined')"},
        headers=headers,
    )
    assert r1["error"] is None, r1
    r2 = http_json(
        f"{base_url}/exec/python",
        method="POST",
        payload={"code": "print(f'x*2={x*2}, secret={secret}')"},
        headers=headers,
    )
    assert "x*2=42" in r2["stdout"], r2
    print(f"    Python OK: {r2['stdout'].strip()}")

    print("==> Testing shell + filesystem (/exec/shell)...")
    sh = http_json(
        f"{base_url}/exec/shell",
        method="POST",
        payload={"command": "echo 'persisted_file' > before_suspend.txt && uname -a"},
        headers=headers,
    )
    assert sh["returncode"] == 0, sh
    print(f"    Shell OK: {sh['stdout'].strip()}")

    print("==> Saving RAM (16 MB) + disk state (/state)...")
    st = http_json(
        f"{base_url}/state",
        method="POST",
        payload={
            "key": "poc_session",
            "value": {"step": "before_suspend", "ok": True},
            "persist_to_disk": True,
            "alloc_mb": 16,
        },
        headers=headers,
    )
    assert st["status"] == "saved", st
    return boot_id


def run_local(base_url: str) -> None:
    base_url = base_url.rstrip("/")
    boot_id = run_sandbox_checks(base_url)

    ws_url = base_url.replace("https://", "wss://").replace("http://", "ws://") + "/ws/terminal"
    print(f"==> Testing WebSocket at {ws_url}...")
    ws_ok = asyncio.run(test_websocket(ws_url))

    files = http_json(f"{base_url}/files")
    print("\n=== LOCAL SUMMARY ===")
    print(f"boot_id:   {boot_id}")
    print(f"files:     {[f['name'] for f in files['files']]}")
    print(f"websocket: {'OK' if ws_ok else 'SKIPPED'}")


def run_aws(image: str, region: str, keep: bool) -> None:
    image_arn = resolve_image_arn(image, region)
    print(f"==> Launching MicroVM from image '{image}' ({image_arn}) in {region}...")
    t0 = time.perf_counter()
    launched = run_aws_cli(
        [
            "run-microvm",
            "--image-identifier",
            image_arn,
            "--ingress-network-connectors",
            f"arn:aws:lambda:{region}:aws:network-connector:aws-network-connector:HTTP_INGRESS",
        ],
        region,
    )
    microvm_id = launched["microvmId"]
    info = poll_microvm_status(microvm_id, "RUNNING", region)
    launch_ms = round((time.perf_counter() - t0) * 1000, 1)

    endpoint = info.get("endpoint") or info.get("url")
    if not endpoint:
        raise RuntimeError(f"Endpoint not found in get-microvm output: {info}")
    if not endpoint.startswith("http"):
        endpoint = f"https://{endpoint}"
    endpoint = endpoint.rstrip("/")

    print(f"    MicroVM {microvm_id} RUNNING in {launch_ms} ms | endpoint={endpoint}")

    try:
        token_resp = run_aws_cli(
            [
                "create-microvm-auth-token",
                "--microvm-identifier",
                microvm_id,
                "--expiration-in-minutes",
                "30",
                "--allowed-ports",
                '[{"port": 8080}]',
            ],
            region,
        )
        auth_map = token_resp.get("authToken", {})
        token = auth_map.get("X-aws-proxy-auth") or token_resp.get("token")
        if not token:
            raise RuntimeError(f"Auth token not found in create-microvm-auth-token output: {token_resp}")
        headers = {"X-aws-proxy-auth": token, "X-aws-proxy-port": "8080"}

        boot_id_before = run_sandbox_checks(endpoint, headers=headers)

        ws_url = endpoint.replace("https://", "wss://") + "/ws/terminal"
        print(f"==> Testing WebSocket at {ws_url}...")
        ws_ok = asyncio.run(test_websocket(ws_url, token=token, port=8080))

        print("==> Suspending MicroVM (saving RAM + disk snapshot)...")
        t_susp = time.perf_counter()
        run_aws_cli(["suspend-microvm", "--microvm-identifier", microvm_id], region)
        poll_microvm_status(microvm_id, "SUSPENDED", region)
        suspend_ms = round((time.perf_counter() - t_susp) * 1000, 1)
        print(f"    SUSPENDED in {suspend_ms} ms")

        print("==> Sleeping 5s in SUSPENDED state...")
        time.sleep(5)

        print("==> Resuming MicroVM (resume-microvm)...")
        t_res = time.perf_counter()
        run_aws_cli(["resume-microvm", "--microvm-identifier", microvm_id], region)
        poll_microvm_status(microvm_id, "RUNNING", region)
        resume_ms = round((time.perf_counter() - t_res) * 1000, 1)
        print(f"    RUNNING again in {resume_ms} ms")

        health_after = http_json(f"{endpoint}/health", headers=headers)
        boot_id_after = health_after["boot_id"]
        assert boot_id_after == boot_id_before, (
            f"boot_id changed after resume! before={boot_id_before} after={boot_id_after}"
        )

        py_after = http_json(
            f"{endpoint}/exec/python",
            method="POST",
            payload={"code": "print(f'after_resume={secret}')"},
            headers=headers,
        )
        assert "after_resume=survived_suspend" in py_after["stdout"], py_after

        sh_after = http_json(
            f"{endpoint}/exec/shell",
            method="POST",
            payload={"command": "cat before_suspend.txt"},
            headers=headers,
        )
        assert "persisted_file" in sh_after["stdout"], sh_after

        state_after = http_json(f"{endpoint}/state", headers=headers)

        print("\n=== BENCHMARK SUMMARY (AWS LAMBDA MICROVM) ===")
        print(f"MicroVM ID:          {microvm_id}")
        print(f"Launch time:         {launch_ms} ms")
        print(f"Suspend time:        {suspend_ms} ms")
        print(f"Resume time:         {resume_ms} ms")
        print(f"boot_id preserved:   {boot_id_before == boot_id_after} ({boot_id_after})")
        print(f"RAM buffer retained: {state_after['total_ram_allocated_mb']} MB")
        print(f"Python RAM var:      {py_after['stdout'].strip()}")
        print(f"Disk file content:   {sh_after['stdout'].strip()}")
        print(f"WebSocket:           {'OK' if ws_ok else 'SKIPPED'}")
    finally:
        if keep:
            print(f"\n[--keep] MicroVM kept running: {microvm_id}")
        else:
            print(f"\n==> Terminating MicroVM {microvm_id}...")
            run_aws_cli(["terminate-microvm", "--microvm-identifier", microvm_id], region)
            print("    MicroVM terminated.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark & validation for Lambda MicroVMs POC")
    parser.add_argument("--mode", choices=["local", "aws"], required=True)
    parser.add_argument("--url", default="http://localhost:8080", help="Base URL for local mode")
    parser.add_argument("--image", default="microvm-poc-image", help="MicroVM image name for aws mode")
    parser.add_argument("--region", default="us-east-1", help="AWS region for aws mode")
    parser.add_argument("--keep", action="store_true", help="Do not terminate MicroVM after benchmark")
    args = parser.parse_args()

    if args.mode == "local":
        run_local(args.url)
    else:
        run_aws(args.image, args.region, args.keep)


if __name__ == "__main__":
    main()
