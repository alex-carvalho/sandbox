# Jenkins Hybrid Authentication & MCP Gateway PoC (SAML 2.0 + OIDC/JWT + LiteLLM)

This Proof of Concept (PoC) demonstrates a hybrid authentication architecture for **Jenkins** using **Keycloak** as a single Identity Provider (IdP) and **LiteLLM Proxy** as an MCP Gateway:

1. **Interactive Web UI (SAML 2.0):** Humans authenticate in the browser via SAML 2.0 against Keycloak.
2. **Programmatic API & MCP Access (OIDC / JWT Bearer):** AI clients (such as Claude Code) and API callers authenticate statelessly using short-lived OIDC JWTs validated by Jenkins via JWKS — **with zero static Jenkins API tokens**.
3. **Unified Identity & RBAC:** Both SAML assertions and OIDC JWTs resolve to the exact same Jenkins user identifier (`email`) and role/group claims (`Role` / `roles`), enforcing identical `projectMatrix` job-level permissions.
4. **LLM Token Isolation:** When routed through LiteLLM's OAuth2 (`authorization_code` + PKCE) gateway mode, user OIDC tokens are stored encrypted server-side in PostgreSQL and injected at the HTTP transport layer — so the LLM never sees any credentials in its context.

---

## Architecture & How It Works

```text
┌─────────────────────┐    SAML 2.0 (Browser Redirect)     ┌───────────────────────────┐
│   Human (Browser)   │ ─────────────────────────────────► │   Jenkins (:8081)         │
└─────────────────────┘                                    │  - SamlSecurityRealm      │
                                                           │  - projectMatrix RBAC     │
┌─────────────────────┐   MCP tool call (no Jenkins JWT)   │  - jwt-auth-filter        │
│ AI Client / Claude  │ ───(LiteLLM key / session only)──► │  - mcp-server             │
│   (LLM context)     │                                    │    (/mcp-server/mcp)      │
└─────────────────────┘                                    └───────▲──────────▲────────┘
           │                                                       │          │
           │ Interactive OIDC Login                                │ Bearer   │ JWKS
           │ (Authorization Code + PKCE)                           │ <JWT>    │ Validation
           ▼                                                       │          │
┌──────────────────────────────────────┐                           │          │
│       LiteLLM Proxy (:4000)          │───────────────────────────┘          │
│  - MCP Gateway                       │                                      │
│  - Encrypted per-user tokens (PG)    │◄────── Token Exchange ───────┐       │
└──────────────────────────────────────┘                              │       │
                                                               ┌──────┴───────┴────────┐
                                                               │   Keycloak (:8080)    │
                                                               │  Realm: jenkins-poc   │
                                                               │  - SAML 2.0 Client    │
                                                               │  - OIDC Client        │
                                                               └───────────────────────┘
```

### Key Design Choices

- **`jwt-auth-filter` instead of `jwt-auth`:** The `jwt-auth` plugin replaces Jenkins' `SecurityRealm` and cannot coexist with `SamlSecurityRealm`. Instead, `jwt-auth-filter` registers an `HttpServletFilter` and `CrumbExclusion` under `security.jwtBearer`, allowing browser SAML logins and stateless `Authorization: Bearer <JWT>` API/MCP calls to work side by side.
- **Identity Unification:**
  - **SAML 2.0:** Maps `email` -> `usernameAttributeName` and `Role` -> `groupsAttributeName`.
  - **OIDC JWT:** Maps `email` -> `usernameClaim` and `roles` -> `groupsClaim`.
  - Both produce the same Jenkins principal (e.g., `alice.dev@example.com`) and authorities (e.g., `team-payments`), so Jenkins' `projectMatrix` authorization applies uniformly.
- **RFC 9728 Protected Resource Discovery:** Jenkins exposes `/.well-known/oauth-protected-resource/mcp-server/mcp` pointing to the Keycloak realm, enabling MCP clients and gateways to discover OAuth2 authorization endpoints dynamically.
- **Token Isolation from LLM Context:** The LLM only emits structured MCP tool calls (e.g., `getJobs`, `triggerBuild`). In `oauth2` (`authorization_code`) mode, LiteLLM binds each user's OAuth token to their `user_id` in PostgreSQL and attaches `Authorization: Bearer <JWT>` when forwarding requests to Jenkins.

---

## Services & Ports

| Service | Container | Port | Purpose |
|---|---|---|---|
| `keycloak` | `keycloak-poc` | `8080` | Single IdP (`jenkins-poc` realm) for SAML 2.0 and OIDC/JWKS (`http://localhost:8080`) |
| `jenkins` | `jenkins-poc` | `8081` | Jenkins LTS (`2.580+`, JDK 21) with SAML, `jwt-auth-filter`, `mcp-server`, and `projectMatrix` (`http://localhost:8081`) |
| `litellm` | `litellm-poc` | `4000` | LiteLLM Proxy & MCP Gateway (`http://localhost:4000`) |
| `postgres` | `litellm-postgres-poc` | `5432` (internal) | PostgreSQL 16 backing LiteLLM (`STORE_MODEL_IN_DB`) and encrypted per-user OAuth2 tokens |

---

## Repository Structure

```text
.
├── docker-compose.yml                # Orchestrates keycloak, jenkins, postgres, and litellm on iam-net
├── test-poc.sh                       # End-to-end validation script (REST API, RBAC, and LiteLLM MCP calls)
├── keycloak/
│   └── realm-export.json             # Auto-imported realm (jenkins-poc), users, roles, SAML SP, and OIDC client
├── jenkins/
│   ├── Dockerfile                    # Builds jenkins/jenkins:lts with pre-installed plugins and JCasC/Groovy
│   ├── plugins.txt                   # saml, jwt-auth-filter, configuration-as-code, matrix-auth, mcp-server
│   ├── casc.yaml                     # JCasC: SamlSecurityRealm, projectMatrix RBAC, security.jwtBearer, URL
│   └── init.groovy.d/
│       └── seed-jobs.groovy          # Idempotently seeds 3 jobs with per-job AuthorizationMatrixProperty
└── litellm/
    └── config.yaml                   # LiteLLM DB settings, SSRF allowlist, and 3 Jenkins MCP server modes
```

---

## Identity, Credentials & RBAC Matrix

### Platform & Client Credentials

- **Keycloak Admin Console (`http://localhost:8080`):** `admin` / `admin`
- **Keycloak Realm:** `jenkins-poc`
- **OIDC Client:** `jenkins-mcp-client` / `mcp-secret-123` (Standard Flow, Direct Access Grants, and Service Accounts enabled)
- **LiteLLM Admin UI (`http://localhost:4000/ui`):** `admin` / `admin` (Master Key: `sk-litellm-poc-123`)

### Test Users (Password for all human accounts: `password123`)

| Username | Email (Jenkins ID) | Keycloak Realm Role | Role Scope |
|---|---|---|---|
| `dev.user` | `dev.user@example.com` | `jenkins-admin` | Full `Overall/Administer` |
| `alice.dev` | `alice.dev@example.com` | `team-payments` | `Overall/Read`, `View/Read` |
| `bob.dev` | `bob.dev@example.com` | `team-catalog` | `Overall/Read`, `View/Read` |
| `service-account-jenkins-mcp-client` | `mcp.service@example.com` | `jenkins-admin` | OIDC client credentials service account |

### Seeded Jenkins Jobs & Permissions

| Job Name | `dev.user` (`jenkins-admin`) | `alice.dev` (`team-payments`) | `bob.dev` (`team-catalog`) |
|---|---|---|---|
| `payments-api` | Full Admin | `Read`, `Build`, `Cancel`, `Workspace` | `Read` only (`Build` returns `403`) |
| `catalog-web` | Full Admin | No access (`404` / hidden) | `Read`, `Build`, `Cancel`, `Workspace` |
| `infra-deploy-prod` | Full Admin | No access (`404` / hidden) | No access (`404` / hidden) |

---

## LiteLLM MCP Gateway Modes

`litellm/config.yaml` exposes three endpoints pointing to `http://jenkins:8080/mcp-server/mcp`:

| Endpoint | `auth_type` | How Auth Works |
|---|---|---|
| `/jenkins_passthrough/mcp` | `true_passthrough` | Forwards the caller's `Authorization: Bearer <JWT>` directly to Jenkins with no LiteLLM admission check. |
| `/jenkins_delegate/mcp` | `oauth_delegate` | Validates LiteLLM's admission key (`x-litellm-api-key`) and forwards the caller's separate upstream JWT to Jenkins. |
| `/jenkins_oauth/mcp` | `oauth2` (`authorization_code`) | Interactive per-user OAuth2 + PKCE flow. LiteLLM stores encrypted per-user tokens in PostgreSQL and injects them upstream so the client/LLM never handles the Jenkins JWT. |

---

## Current State

### Verified Working
- **SAML 2.0 Web UI:** Browser redirects to Keycloak and logs users into Jenkins under their `email` identity and `Role` groups.
- **Anonymous Access Blocked:** Unauthenticated requests to `/api/json` return `HTTP 403`.
- **JWT/OIDC Authentication:** Bearer tokens issued by Keycloak authenticate `/whoAmI/api/json`, `/api/json`, and `POST /job/<name>/build` with the exact same `email` identity and authorities as SAML.
- **Per-User Job RBAC:** Verified via `test-poc.sh` across `dev.user`, `alice.dev`, and `bob.dev` (job visibility filtering, build permission enforcement, and `403`/`404` isolation).
- **LiteLLM MCP Passthrough & Delegate:** Both `/jenkins_passthrough/mcp` and `/jenkins_delegate/mcp` enforce per-user `getJobs` visibility and `triggerBuild` permissions when called with user JWTs.

### Configured, Pending Runtime Verification
- **Server-Side OAuth2 (`jenkins_oauth`) + PostgreSQL Persistence:** `docker-compose.yml` and `litellm/config.yaml` have been updated with the `postgres` (`postgres:16-alpine`) service, `DATABASE_URL`, `LITELLM_SALT_KEY`, `STORE_MODEL_IN_DB=True`, `PROXY_BASE_URL`, and `litellm_settings.user_url_allowed_hosts` (to allow local/container OAuth discovery without SSRF blocks).
- **Next Verification Step:** Start the updated stack (`docker-compose up -d`), inspect `litellm-poc` startup logs (Prisma migrations and `jenkins_oauth` OAuth discovery), and test the interactive browser OIDC login flow via `claude mcp login jenkins_oauth` or the LiteLLM UI.

---

## Quick Start & Testing

1. **Start all services:**
   ```bash
   docker-compose up -d --build
   ```

2. **Check LiteLLM database & OAuth2 startup state:**
   ```bash
   docker logs litellm-poc --tail 80
   curl -i http://localhost:4000/health/liveliness
   curl -i http://localhost:4000/jenkins_oauth/mcp
   ```
   *(An unauthenticated request to `/jenkins_oauth/mcp` should return `401` with a `WWW-Authenticate` challenge.)*

3. **Run the automated REST API + MCP RBAC test suite:**
   ```bash
   ./test-poc.sh
   ```

4. **Connect Claude Code using interactive OAuth2 (`jenkins_oauth`):**
   ```bash
   claude mcp add --transport http jenkins_oauth http://localhost:4000/jenkins_oauth/mcp
   claude mcp login jenkins_oauth
   ```
   Sign in via the browser prompt with `alice.dev` or `bob.dev` (`password123`) to verify per-user job visibility and build permissions without exposing any token to the LLM.

---

## Key Technical Notes

- **Jenkins Base Image:** Uses `jenkins/jenkins:lts` (JDK 21, core `>= 2.568.3`), required by `jwt-auth-filter`, `mcp-server`, and current `configuration-as-code` dependencies.
- **Keycloak Hostname Consistency:** `KC_HOSTNAME=http://localhost:8080` and `KC_HOSTNAME_BACKCHANNEL_DYNAMIC=false` ensure SAML Entity IDs and JWT `iss` claims remain `http://localhost:8080/realms/jenkins-poc` even when Jenkins fetches SAML metadata or JWKS internally via `http://keycloak:8080`.
- **Protected Paths for Crumb Exclusion:** `security.jwtBearer.protectedPaths` includes `/job/**` alongside `/**/api/**`, `/mcp-server/**`, `/mcp/**`, and `/whoAmI/**` so `POST /job/<name>/build` with a Bearer token bypasses Jenkins CSRF crumb checks without affecting browser cookie sessions.
- **MCP Origin Header Check:** `-Dio.jenkins.plugins.mcp.server.Endpoint.requireOriginMatch=false` is enabled on Jenkins so proxied requests from LiteLLM are accepted.
- **Adapting to Other OIDC/SAML IdPs:** Any external IdP can replace Keycloak as long as (1) its Authorization Server issues JWKS-verifiable JWT access tokens (as opposed to opaque tokens), and (2) the JWT username and group claims match the attributes used by Jenkins' SAML configuration.
