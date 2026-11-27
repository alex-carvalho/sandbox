# POC — AWS Lambda MicroVMs

Proof of concept validating the key capabilities of **AWS Lambda MicroVMs** compared to standard AWS Lambda functions:

1. **Code Execution Sandbox (AI Agent / Code Interpreter):** stateful Python session (`/exec/python`), isolated shell execution (`/exec/shell`), and persistent filesystem (`/files`).
2. **Lifecycle Benchmark (`launch` vs `suspend` vs `resume`):** measures real latencies and verifies that both **RAM** (`boot_id`, Python variables, allocated memory buffer) and **disk** survive `suspend`/`resume`.
3. **Persistent Connections (WebSockets + SSE):** streaming terminal over `WS /ws/terminal` and live events over `GET /stream/logs`.

---

## Project Structure

```text
.
├── app/
│   ├── Dockerfile              # Official Amazon Linux 2023 image for Lambda MicroVMs
│   ├── requirements.txt
│   └── server.py               # FastAPI server (sandbox + state + WebSocket + SSE)
├── scripts/
│   ├── setup_aws.sh            # Creates S3 bucket and IAM Role (MicrovmBuildRole)
│   ├── deploy_image.sh         # Packages app/, uploads to S3, and builds MicroVM Image
│   ├── benchmark_lifecycle.py  # Tests sandbox, WS, and benchmarks launch/suspend/resume
│   ├── ws_client.py            # WebSocket client (local and AWS with subprotocols)
│   └── cleanup_aws.sh          # Terminates MicroVMs, deletes images, S3 bucket, and IAM role
├── Dockerfile.local            # For local testing with Docker
└── README.md
```

---

## Prerequisites

* **Local:** Docker + Python 3.10+ (optional `pip install websockets` on host to run WebSocket tests in scripts).
* **AWS:** AWS CLI **>= 2.39.6** with `aws lambda-microvms` support.
  * On macOS, if `aws lambda-microvms help` fails, upgrade with:
    ```bash
    brew upgrade awscli
    ```

---

## 1. Local Testing with Docker

Build and run the local container using `Dockerfile.local`:

```bash
docker build -f Dockerfile.local -t microvm-poc-local .
docker run --rm -p 8080:8080 --name microvm-poc microvm-poc-local
```

In another terminal, run the local validation suite:

```bash
python3 scripts/benchmark_lifecycle.py --mode local --url http://localhost:8080
```

To test the WebSocket terminal interactively:

```bash
python3 scripts/ws_client.py --url ws://localhost:8080/ws/terminal
```

---

## 2. AWS Deployment and Benchmark

### Step 1 — Provision S3 Bucket and IAM Role

```bash
./scripts/setup_aws.sh
```

### Step 2 — Build the MicroVM Image

```bash
./scripts/deploy_image.sh
```

### Step 3 — Run the Lifecycle Benchmark (`launch` → `suspend` → `resume`)

```bash
python3 scripts/benchmark_lifecycle.py \
  --mode aws \
  --image microvm-poc-image \
  --region us-east-1
```

The script launches a MicroVM, measures boot time, runs Python/shell code and allocates 16 MB in RAM, tests WebSocket streaming, suspends the MicroVM, resumes it after 5s, verifies that `boot_id`, Python variables, and disk files remain intact, and terminates the MicroVM (`terminate-microvm`) to avoid lingering charges. Pass `--keep` to leave it running for manual inspection.

### Step 4 — Cleanup AWS Resources

Remove MicroVMs, MicroVM image(s), S3 bucket contents, the S3 bucket itself, the IAM build role, and the local `build/` directory:

```bash
# Delete a specific image + S3 bucket + IAM role
./scripts/cleanup_aws.sh

# Or delete all MicroVM images in the region + S3 bucket + IAM role
./scripts/cleanup_aws.sh us-east-1 <your-unique-bucket> all MicrovmBuildRole
```

---

## Manual Step-by-Step Testing via CLI

Use the steps below to manually test every MicroVM capability (`launch`, stateful Python/shell sandbox, RAM + disk state, SSE/WebSocket streaming, `suspend`/`resume`, and `terminate`) using `aws lambda-microvms`, `curl`, and `ws_client.py`.

### 1. Get Image ARN and Launch a MicroVM

```bash
REGION="us-east-1"
IMAGE_NAME="microvm-poc-image"

IMAGE_ARN=$(aws lambda-microvms list-microvm-images \
  --region "$REGION" \
  --name-filter "$IMAGE_NAME" \
  --query "items[?name=='${IMAGE_NAME}'] | [0].imageArn" \
  --output text)

MICROVM_ID=$(aws lambda-microvms run-microvm \
  --region "$REGION" \
  --image-identifier "$IMAGE_ARN" \
  --ingress-network-connectors "arn:aws:lambda:${REGION}:aws:network-connector:aws-network-connector:HTTP_INGRESS" \
  --query 'microvmId' \
  --output text)

echo "MICROVM_ID=$MICROVM_ID"
```

Wait until `state` is `RUNNING` and grab the `ENDPOINT`:

```bash
aws lambda-microvms get-microvm \
  --region "$REGION" \
  --microvm-identifier "$MICROVM_ID"

ENDPOINT=$(aws lambda-microvms get-microvm \
  --region "$REGION" \
  --microvm-identifier "$MICROVM_ID" \
  --query 'endpoint' \
  --output text)
ENDPOINT="https://${ENDPOINT#https://}"

echo "ENDPOINT=$ENDPOINT"
```

### 2. Generate an Auth Token

```bash
TOKEN=$(aws lambda-microvms create-microvm-auth-token \
  --region "$REGION" \
  --microvm-identifier "$MICROVM_ID" \
  --expiration-in-minutes 30 \
  --allowed-ports '[{"port": 8080}]' \
  --query 'authToken."X-aws-proxy-auth"' \
  --output text)
```

### 3. Check Health (`boot_id`)

Save/note the `boot_id` returned here — it will remain identical after `suspend`/`resume`:

```bash
curl -s "${ENDPOINT}/health" \
  -H "X-aws-proxy-auth: $TOKEN" \
  -H "X-aws-proxy-port: 8080" | jq .
```

### 4. Test Stateful Python Sandbox

Variables defined in one call remain in Python RAM for subsequent calls:

```bash
curl -s -X POST "${ENDPOINT}/exec/python" \
  -H "X-aws-proxy-auth: $TOKEN" \
  -H "X-aws-proxy-port: 8080" \
  -H "Content-Type: application/json" \
  -d '{"code": "x = 21\nsecret = \"survived_suspend\"\nprint(\"hello from microvm\")"}' | jq .

curl -s -X POST "${ENDPOINT}/exec/python" \
  -H "X-aws-proxy-auth: $TOKEN" \
  -H "X-aws-proxy-port: 8080" \
  -H "Content-Type: application/json" \
  -d '{"code": "print(f\"x*2={x*2}, secret={secret}\")"}' | jq .
```

### 5. Test Shell Execution & Workspace Files

```bash
curl -s -X POST "${ENDPOINT}/exec/shell" \
  -H "X-aws-proxy-auth: $TOKEN" \
  -H "X-aws-proxy-port: 8080" \
  -H "Content-Type: application/json" \
  -d '{"command": "echo \"persisted_file\" > before_suspend.txt && uname -a"}' | jq .

curl -s "${ENDPOINT}/files" \
  -H "X-aws-proxy-auth: $TOKEN" \
  -H "X-aws-proxy-port: 8080" | jq .
```

### 6. Save RAM (16 MB) + Disk State

```bash
curl -s -X POST "${ENDPOINT}/state" \
  -H "X-aws-proxy-auth: $TOKEN" \
  -H "X-aws-proxy-port: 8080" \
  -H "Content-Type: application/json" \
  -d '{"key": "manual_test", "value": {"step": "before_suspend"}, "persist_to_disk": true, "alloc_mb": 16}' | jq .

curl -s "${ENDPOINT}/state" \
  -H "X-aws-proxy-auth: $TOKEN" \
  -H "X-aws-proxy-port: 8080" | jq .
```

### 7. Test Streaming (SSE & WebSocket)

Server-Sent Events (`GET /stream/logs`):

```bash
curl -N "${ENDPOINT}/stream/logs?count=5&interval=0.5" \
  -H "X-aws-proxy-auth: $TOKEN" \
  -H "X-aws-proxy-port: 8080"
```

WebSocket (`WS /ws/terminal`) — single command or interactive mode:

```bash
WS_URL="wss://${ENDPOINT#https://}/ws/terminal"

# Single streamed command
python3 scripts/ws_client.py \
  --url "$WS_URL" \
  --token "$TOKEN" \
  --port 8080 \
  --command "uname -a && ls -la"

# Or interactive terminal (type commands, 'ping', 'tick', or 'quit')
python3 scripts/ws_client.py \
  --url "$WS_URL" \
  --token "$TOKEN" \
  --port 8080
```

### 8. Suspend and Resume the MicroVM

```bash
# Suspend (saves RAM + disk snapshot)
aws lambda-microvms suspend-microvm \
  --region "$REGION" \
  --microvm-identifier "$MICROVM_ID"

# Check until state == SUSPENDED
aws lambda-microvms get-microvm \
  --region "$REGION" \
  --microvm-identifier "$MICROVM_ID" \
  --query 'state' --output text

# Resume from snapshot
aws lambda-microvms resume-microvm \
  --region "$REGION" \
  --microvm-identifier "$MICROVM_ID"

# Check until state == RUNNING
aws lambda-microvms get-microvm \
  --region "$REGION" \
  --microvm-identifier "$MICROVM_ID" \
  --query 'state' --output text
```

### 9. Verify State Survived Suspend/Resume

Confirm `boot_id` is unchanged, `secret` is still in Python RAM, `before_suspend.txt` is still on disk, and the 16 MB buffer is still allocated:

```bash
curl -s "${ENDPOINT}/health" \
  -H "X-aws-proxy-auth: $TOKEN" \
  -H "X-aws-proxy-port: 8080" | jq '{boot_id, uptime_seconds, request_count}'

curl -s -X POST "${ENDPOINT}/exec/python" \
  -H "X-aws-proxy-auth: $TOKEN" \
  -H "X-aws-proxy-port: 8080" \
  -H "Content-Type: application/json" \
  -d '{"code": "print(f\"after_resume={secret}\")"}' | jq .

curl -s -X POST "${ENDPOINT}/exec/shell" \
  -H "X-aws-proxy-auth: $TOKEN" \
  -H "X-aws-proxy-port: 8080" \
  -H "Content-Type: application/json" \
  -d '{"command": "cat before_suspend.txt"}' | jq .

curl -s "${ENDPOINT}/state" \
  -H "X-aws-proxy-auth: $TOKEN" \
  -H "X-aws-proxy-port: 8080" | jq '{boot_id, total_ram_allocated_mb, disk_state}'
```

### 10. Terminate the MicroVM

```bash
aws lambda-microvms terminate-microvm \
  --region "$REGION" \
  --microvm-identifier "$MICROVM_ID"
```
