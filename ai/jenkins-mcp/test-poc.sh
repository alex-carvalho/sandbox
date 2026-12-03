#!/usr/bin/env bash
set -euo pipefail

KEYCLOAK_URL="${KEYCLOAK_URL:-http://localhost:8080}"
JENKINS_URL="${JENKINS_URL:-http://localhost:8081}"
LITELLM_URL="${LITELLM_URL:-http://localhost:4000}"
LITELLM_MASTER_KEY="${LITELLM_MASTER_KEY:-sk-litellm-poc-123}"
REALM="${REALM:-jenkins-poc}"
CLIENT_ID="${CLIENT_ID:-jenkins-mcp-client}"
CLIENT_SECRET="${CLIENT_SECRET:-mcp-secret-123}"
USERNAME="${USERNAME:-dev.user}"
PASSWORD="${PASSWORD:-password123}"
EXPECTED_IDENTITY="${EXPECTED_IDENTITY:-dev.user@example.com}"
EXPECTED_ROLE="${EXPECTED_ROLE:-jenkins-admin}"

get_jwt_token() {
  local user="$1"
  local pass="$2"
  local resp
  resp="$(curl -fsS -X POST "${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/token" \
    -H "Content-Type: application/x-www-form-urlencoded" \
    -d "grant_type=password" \
    -d "client_id=${CLIENT_ID}" \
    -d "client_secret=${CLIENT_SECRET}" \
    -d "username=${user}" \
    -d "password=${pass}")"
  python3 -c 'import json, sys; print(json.load(sys.stdin)["access_token"])' <<< "${resp}"
}

assert_whoami() {
  local token="$1"
  local expected_id="$2"
  local expected_role="$3"
  local whoami_json
  whoami_json="$(curl -fsS -H "Authorization: Bearer ${token}" "${JENKINS_URL}/whoAmI/api/json")"
  python3 - "${whoami_json}" "${expected_id}" "${expected_role}" <<'PY'
import json, sys
data = json.loads(sys.argv[1])
expected_id = sys.argv[2]
expected_role = sys.argv[3]
assert data.get("authenticated") is True, f"Expected authenticated=true, got {data}"
assert data.get("name") == expected_id, f"Expected name={expected_id}, got {data.get('name')}"
authorities = data.get("authorities", [])
assert expected_role in authorities, f"Expected role '{expected_role}' in authorities={authorities}"
print(f"  OK: whoAmI -> {data['name']} (role: {expected_role})")
PY
}

assert_visible_jobs() {
  local token="$1"
  local expected_csv="$2"
  local user_label="$3"
  local jobs_json
  jobs_json="$(curl -fsS -H "Authorization: Bearer ${token}" "${JENKINS_URL}/api/json?tree=jobs%5Bname%5D")"
  python3 - "${jobs_json}" "${expected_csv}" "${user_label}" <<'PY'
import json, sys
data = json.loads(sys.argv[1])
expected = sorted([x for x in sys.argv[2].split(",") if x])
actual = sorted([j["name"] for j in data.get("jobs", [])])
assert actual == expected, f"[{sys.argv[3]}] Expected jobs={expected}, got {actual}"
print(f"  OK: [{sys.argv[3]}] visible jobs -> {actual}")
PY
}

echo "======================================================================"
echo " PoC: Jenkins Hybrid Authentication (SAML 2.0 + JWT/OIDC via Keycloak)"
echo "======================================================================"
echo ""
echo "[1/8] Interactive SAML 2.0 browser test instructions:"
echo "  1. Open: ${JENKINS_URL} (use an incognito window to switch between users)"
echo "  2. You will be redirected to Keycloak (${KEYCLOAK_URL})."
echo "  3. Available users (password for all: ${PASSWORD}):"
echo "     - dev.user  (jenkins-admin) -> sees and operates all 3 jobs"
echo "     - alice.dev (team-payments) -> sees only payments-api (with Build)"
echo "     - bob.dev   (team-catalog)  -> sees catalog-web (with Build) and payments-api (Read-only)"
echo "  4. Check ${JENKINS_URL}/whoAmI/api/json for email and authorities after login."
echo ""

echo "[2/8] Checking Keycloak, Jenkins, and LiteLLM availability..."
curl -fsS "${KEYCLOAK_URL}/realms/${REALM}/.well-known/openid-configuration" >/dev/null
echo "  OK: Keycloak OIDC discovery reachable."
JENKINS_LOGIN_CODE="$(curl -s -o /dev/null -w '%{http_code}' "${JENKINS_URL}/login")"
if [[ "${JENKINS_LOGIN_CODE}" != "200" && "${JENKINS_LOGIN_CODE}" != "302" ]]; then
  echo "  ERROR: Jenkins did not respond as expected at ${JENKINS_URL}/login (HTTP ${JENKINS_LOGIN_CODE})."
  exit 1
fi
echo "  OK: Jenkins reachable (HTTP ${JENKINS_LOGIN_CODE} on /login)."
curl -fsS -H "Authorization: Bearer ${LITELLM_MASTER_KEY}" "${LITELLM_URL}/v1/mcp/server" >/dev/null
echo "  OK: LiteLLM MCP Gateway reachable at ${LITELLM_URL}."
echo ""

echo "[3/8] Verifying anonymous access (without token) is blocked..."
ANON_CODE="$(curl -s -o /dev/null -w '%{http_code}' "${JENKINS_URL}/api/json")"
if [[ "${ANON_CODE}" != "401" && "${ANON_CODE}" != "403" ]]; then
  echo "  ERROR: Expected HTTP 401/403 for anonymous access to /api/json, got HTTP ${ANON_CODE}."
  exit 1
fi
echo "  OK: /api/json without authentication returned HTTP ${ANON_CODE}."
echo ""

echo "[4/8] Obtaining JWT Access Token from Keycloak for ${USERNAME} (grant_type=password)..."
ACCESS_TOKEN="$(get_jwt_token "${USERNAME}" "${PASSWORD}")"
if [[ -z "${ACCESS_TOKEN}" ]]; then
  echo "  ERROR: Could not extract access_token from Keycloak response."
  exit 1
fi
echo "  OK: Access Token obtained successfully."
echo ""

echo "  Relevant JWT claims (iss, aud, email, roles, groups):"
python3 - "${ACCESS_TOKEN}" <<'PY'
import base64, json, sys
token = sys.argv[1]
payload_b64 = token.split('.')[1]
payload_b64 += '=' * (-len(payload_b64) % 4)
claims = json.loads(base64.urlsafe_b64decode(payload_b64))
subset = {k: claims.get(k) for k in ("iss", "aud", "sub", "preferred_username", "email", "givenName", "roles", "groups")}
print(json.dumps(subset, indent=2))
PY
echo ""

echo "[5/8] Verifying Bearer JWT authentication against Jenkins API (${USERNAME})..."
WHOAMI_JSON="$(curl -fsS -H "Authorization: Bearer ${ACCESS_TOKEN}" "${JENKINS_URL}/whoAmI/api/json")"
echo "  Response GET ${JENKINS_URL}/whoAmI/api/json:"
echo "${WHOAMI_JSON}" | python3 -m json.tool
assert_whoami "${ACCESS_TOKEN}" "${EXPECTED_IDENTITY}" "${EXPECTED_ROLE}"

API_STATUS="$(curl -s -o /tmp/jenkins-api-response.json -w '%{http_code}' -H "Authorization: Bearer ${ACCESS_TOKEN}" "${JENKINS_URL}/api/json")"
if [[ "${API_STATUS}" != "200" ]]; then
  echo "  ERROR: GET ${JENKINS_URL}/api/json returned HTTP ${API_STATUS}."
  exit 1
fi
echo "  OK: GET ${JENKINS_URL}/api/json returned HTTP 200."
echo ""

echo "[6/8] Verifying per-job RBAC access control on REST API across all 3 users..."
DEV_TOKEN="${ACCESS_TOKEN}"
ALICE_TOKEN="$(get_jwt_token "alice.dev" "${PASSWORD}")"
BOB_TOKEN="$(get_jwt_token "bob.dev" "${PASSWORD}")"

assert_whoami "${ALICE_TOKEN}" "alice.dev@example.com" "team-payments"
assert_whoami "${BOB_TOKEN}" "bob.dev@example.com" "team-catalog"

assert_visible_jobs "${DEV_TOKEN}" "catalog-web,infra-deploy-prod,payments-api" "dev.user"
assert_visible_jobs "${ALICE_TOKEN}" "payments-api" "alice.dev"
assert_visible_jobs "${BOB_TOKEN}" "catalog-web,payments-api" "bob.dev"

ALICE_BUILD_PAYMENTS="$(curl -s -o /dev/null -w '%{http_code}' -X POST -H "Authorization: Bearer ${ALICE_TOKEN}" "${JENKINS_URL}/job/payments-api/build")"
if [[ "${ALICE_BUILD_PAYMENTS}" != "201" ]]; then
  echo "  ERROR: alice.dev should trigger build on payments-api (HTTP 201), got HTTP ${ALICE_BUILD_PAYMENTS}."
  exit 1
fi
echo "  OK: [alice.dev] POST /job/payments-api/build -> HTTP ${ALICE_BUILD_PAYMENTS}"

ALICE_BUILD_CATALOG="$(curl -s -o /dev/null -w '%{http_code}' -X POST -H "Authorization: Bearer ${ALICE_TOKEN}" "${JENKINS_URL}/job/catalog-web/build")"
if [[ "${ALICE_BUILD_CATALOG}" != "403" && "${ALICE_BUILD_CATALOG}" != "404" ]]; then
  echo "  ERROR: alice.dev should be blocked on catalog-web (HTTP 403/404), got HTTP ${ALICE_BUILD_CATALOG}."
  exit 1
fi
echo "  OK: [alice.dev] POST /job/catalog-web/build -> HTTP ${ALICE_BUILD_CATALOG} (blocked)"

BOB_READ_PAYMENTS="$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer ${BOB_TOKEN}" "${JENKINS_URL}/job/payments-api/api/json")"
if [[ "${BOB_READ_PAYMENTS}" != "200" ]]; then
  echo "  ERROR: bob.dev should read payments-api (HTTP 200), got HTTP ${BOB_READ_PAYMENTS}."
  exit 1
fi
echo "  OK: [bob.dev]   GET  /job/payments-api/api/json -> HTTP ${BOB_READ_PAYMENTS} (read-only)"

BOB_BUILD_PAYMENTS="$(curl -s -o /dev/null -w '%{http_code}' -X POST -H "Authorization: Bearer ${BOB_TOKEN}" "${JENKINS_URL}/job/payments-api/build")"
if [[ "${BOB_BUILD_PAYMENTS}" != "403" ]]; then
  echo "  ERROR: bob.dev should NOT trigger build on payments-api (HTTP 403), got HTTP ${BOB_BUILD_PAYMENTS}."
  exit 1
fi
echo "  OK: [bob.dev]   POST /job/payments-api/build -> HTTP ${BOB_BUILD_PAYMENTS} (build blocked)"

BOB_BUILD_CATALOG="$(curl -s -o /dev/null -w '%{http_code}' -X POST -H "Authorization: Bearer ${BOB_TOKEN}" "${JENKINS_URL}/job/catalog-web/build")"
if [[ "${BOB_BUILD_CATALOG}" != "201" ]]; then
  echo "  ERROR: bob.dev should trigger build on catalog-web (HTTP 201), got HTTP ${BOB_BUILD_CATALOG}."
  exit 1
fi
echo "  OK: [bob.dev]   POST /job/catalog-web/build -> HTTP ${BOB_BUILD_CATALOG}"
echo ""

echo "[7/8] Verifying MCP tool calls through LiteLLM Gateway (${LITELLM_URL})..."
python3 - "${LITELLM_URL}" "${LITELLM_MASTER_KEY}" "${DEV_TOKEN}" "${ALICE_TOKEN}" "${BOB_TOKEN}" <<'PY'
import json, sys, urllib.request

litellm_url, master_key, dev_tok, alice_tok, bob_tok = sys.argv[1:6]

def parse_sse_or_json(body):
    body = body.strip()
    if body.startswith("{"):
        return json.loads(body)
    for line in body.splitlines():
        if line.startswith("data:"):
            return json.loads(line[5:].strip())
    raise ValueError(f"Unexpected MCP response: {body}")

def mcp_call(url, headers, method, params, req_id=1):
    payload = json.dumps({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params}).encode()
    req_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        **headers,
    }
    req = urllib.request.Request(url, data=payload, headers=req_headers)
    with urllib.request.urlopen(req) as resp:
        return resp.headers.get("mcp-session-id"), parse_sse_or_json(resp.read().decode())

def extract_tool_payload(res):
    assert not res["result"].get("isError"), f"Tool returned unexpected error: {res}"
    return json.loads(res["result"]["content"][0]["text"])

routes = [
    ("jenkins_passthrough", f"{litellm_url}/jenkins_passthrough/mcp", {}),
    ("jenkins_delegate", f"{litellm_url}/jenkins_delegate/mcp", {"x-litellm-api-key": f"Bearer {master_key}"}),
]

expected_by_user = [
    ("dev.user", dev_tok, ["catalog-web", "infra-deploy-prod", "payments-api"]),
    ("alice.dev", alice_tok, ["payments-api"]),
    ("bob.dev", bob_tok, ["catalog-web", "payments-api"]),
]

for route_name, url, extra_headers in routes:
    for user_name, tok, expected_jobs in expected_by_user:
        h = {"Authorization": f"Bearer {tok}", **extra_headers}
        sid, _ = mcp_call(url, h, "initialize", {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "test-poc", "version": "1.0"},
        }, 1)
        h_sess = {**h, "mcp-session-id": sid} if sid else h
        _, jobs_res = mcp_call(url, h_sess, "tools/call", {"name": "getJobs", "arguments": {}}, 2)
        jobs_payload = extract_tool_payload(jobs_res)
        actual_jobs = sorted([j["name"] for j in jobs_payload.get("result", [])])
        assert actual_jobs == expected_jobs, f"[{route_name}][{user_name}] Expected {expected_jobs}, got {actual_jobs}"
        print(f"  OK: [{route_name}][{user_name}] getJobs -> {actual_jobs}")

# Verify triggerBuild via LiteLLM (alice.dev allowed; bob.dev denied)
alice_headers = {"Authorization": f"Bearer {alice_tok}"}
sid_a, _ = mcp_call(f"{litellm_url}/jenkins_passthrough/mcp", alice_headers, "initialize", {
    "protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test-poc", "version": "1.0"}
}, 1)
_, alice_trig = mcp_call(
    f"{litellm_url}/jenkins_passthrough/mcp",
    {**alice_headers, "mcp-session-id": sid_a},
    "tools/call",
    {"name": "triggerBuild", "arguments": {"jobFullName": "payments-api"}},
    2,
)
alice_trig_data = extract_tool_payload(alice_trig)
assert alice_trig_data.get("status") == "COMPLETED"
print("  OK: [jenkins_passthrough][alice.dev] triggerBuild(payments-api) -> COMPLETED")

bob_headers = {"Authorization": f"Bearer {bob_tok}"}
sid_b, _ = mcp_call(f"{litellm_url}/jenkins_passthrough/mcp", bob_headers, "initialize", {
    "protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test-poc", "version": "1.0"}
}, 1)
_, bob_trig = mcp_call(
    f"{litellm_url}/jenkins_passthrough/mcp",
    {**bob_headers, "mcp-session-id": sid_b},
    "tools/call",
    {"name": "triggerBuild", "arguments": {"jobFullName": "payments-api"}},
    2,
)
assert bob_trig["result"].get("isError") is True
bob_err = bob_trig["result"]["content"][0]["text"]
assert "bob.dev@example.com" in bob_err and "Job/Build" in bob_err, f"Unexpected error: {bob_err}"
print("  OK: [jenkins_passthrough][bob.dev]   triggerBuild(payments-api) -> blocked (AccessDeniedException3)")
PY
echo ""

echo "[8/8] Example MCP Client JSON configurations:"
cat <<EOF
# 1) Via LiteLLM Proxy - true_passthrough (forwards Authorization: Bearer <USER_JWT> directly to Jenkins):
{
  "mcpServers": {
    "jenkins-via-litellm-passthrough": {
      "type": "http",
      "url": "${LITELLM_URL}/jenkins_passthrough/mcp",
      "headers": {
        "Authorization": "Bearer ${ACCESS_TOKEN}"
      }
    }
  }
}

# 2) Via LiteLLM Proxy - oauth_delegate (LiteLLM key/auditing + user JWT forwarded to Jenkins):
{
  "mcpServers": {
    "jenkins-via-litellm-delegate": {
      "type": "http",
      "url": "${LITELLM_URL}/jenkins_delegate/mcp",
      "headers": {
        "x-litellm-api-key": "Bearer ${LITELLM_MASTER_KEY}",
        "Authorization": "Bearer ${ACCESS_TOKEN}"
      }
    }
  }
}

# 3) Via LiteLLM Proxy - interactive OAuth2 (Keycloak authorization_code via browser):
{
  "mcpServers": {
    "jenkins-via-litellm-oauth": {
      "type": "http",
      "url": "${LITELLM_URL}/jenkins_oauth/mcp",
      "headers": {
        "x-litellm-api-key": "Bearer ${LITELLM_MASTER_KEY}"
      }
    }
  }
}

# 4) Direct to Jenkins MCP Server (without LiteLLM):
{
  "mcpServers": {
    "jenkins-poc-direct": {
      "type": "http",
      "url": "${JENKINS_URL}/mcp-server/mcp",
      "headers": {
        "Authorization": "Bearer ${ACCESS_TOKEN}"
      }
    }
  }
}
EOF
echo ""
echo "PoC validated successfully!"
