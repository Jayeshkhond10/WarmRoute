# WarmRoute

**The right warmth. The right place. At the right time.**

WarmRoute is a humanitarian winter relief logistics platform built for **AWS Bharat Builds Tour – Winter Hacks 2026**. It connects donors, NGOs, shelters, and volunteers to coordinate winter supplies (blankets, jackets, sweaters, thermal wear, gloves, socks, sleeping bags, and winter kits) with explainable allocation, race-condition-safe inventory locking, and QR-based delivery verification.

---

## Key Innovations

- **WarmMatch Engine** (`backend/src/warmmatch/engine.py`): Deterministic, explainable priority scoring (0–100) using configurable weights:

  `Priority = 0.30U + 0.25N + 0.20S + 0.15W + 0.10D`

  - `U`: Urgency level (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`)
  - `N`: Unmet population need normalized across active competing requests
  - `S`: Supply shortage ratio (`remaining_need / required_qty`)
  - `W`: Weather severity (flagged and excluded/down-weighted if unverified or stale)
  - `D`: Delivery proximity (Haversine distance from nearest matching hub)
  - Supports partial allocations, never allocates more than available stock, prevents double-matching across competing requests, and explains deferred/rejected decisions.
  - Allocations require explicit NGO Administrator approval — no automatic distribution without human review.

- **NeedFresh** (`backend/src/warmmatch/need_fresh.py` & `backend/src/handlers/freshness_job.py`): Flags outdated shelter requests (>48h configurable threshold) and pauses them from WarmMatch until reconfirmed. Triggered on a schedule via **Amazon EventBridge** with **Amazon SNS** alerts.

- **StockLock** (`backend/src/common/db.py`): Atomic multi-item conditional transactions (`TransactWriteItems` on DynamoDB; thread-safe rollback semantics in local demo mode) preventing overselling and duplicate volunteer delivery claims under concurrent requests.

- **RouteWise** (`backend/src/warmmatch/route_wise.py`): Practical nearest-hub clustering with deterministic greedy nearest-neighbor stop ordering (intentionally documented as a heuristic, not globally optimal routing).

- **Proof of Warmth** (`backend/src/proof_of_warmth/qr_service.py`): HMAC-SHA256-signed opaque QR delivery verification tokens (`WR1.<DELIVERY_ID>.<SIGNATURE>`). Signing secrets are generated and stored in **AWS Secrets Manager**, retrieved securely at runtime, and cached within the Lambda execution environment. Zero beneficiary PII or shelter contact details are ever encoded into QR codes.

---

## Project Structure

```text
├── backend/
│   ├── local_server.py            # Local HTTP runner for the exact Lambda handler
│   ├── pyproject.toml
│   ├── requirements.txt
│   ├── requirements-dev.txt
│   └── src/
│       ├── common/                # Config, Cognito RBAC auth, validation, DynamoDB StockLock store, S3/SNS helpers, demo seed data
│       ├── warmmatch/             # WarmMatch engine, NeedFresh, RouteWise
│       ├── proof_of_warmth/       # HMAC QR generation & verification
│       └── handlers/              # API Gateway router & EventBridge NeedFresh job
├── frontend/
│   ├── package.json
│   ├── vite.config.js
│   ├── .env.example
│   └── src/
│       ├── api/client.js          # Unified API client (Demo + Cognito JWT)
│       ├── context/AuthContext.jsx
│       ├── components/            # Responsive Sidebar Layout, Badges, Cards, Modal, QR Display
│       └── pages/                 # Dashboard, Donations, Shelters, Smart Matching, Deliveries, Collection Points, Impact Reports, Settings, Login
├── infrastructure/
│   ├── template.yaml              # AWS SAM / CloudFormation template
│   └── samconfig.toml             # Separate [dev] and [prod] configs
└── tests/
    ├── test_warmmatch_engine.py
    ├── test_stock_lock.py
    ├── test_api_workflows.py
    ├── test_qr_secrets.py         # Secrets Manager retrieval, caching & fail-closed tests
    └── test_aws_integration.py    # Moto-mocked DynamoDB StockLock & GSI tests
```

---

## AWS Architecture

```text
React (AWS Amplify / Vercel)
   └──► Amazon API Gateway (HTTP API + Cognito JWT Authorizer + Throttling)
           └──► AWS Lambda (Python 3.12, Least-Privilege IAM)
                   ├──► Amazon DynamoDB (Single-Table, PAY_PER_REQUEST, GSI1/GSI2, TransactWriteItems)
                   ├──► Amazon S3 (Private delivery evidence bucket, presigned PUT URLs)
                   ├──► Amazon SNS (Urgent request, NeedFresh & delivery alerts)
                   └──► AWS Secrets Manager (QR signing secret retrieval)
Amazon EventBridge (rate: 6 hours)
   └──► NeedFresh Lambda ──► DynamoDB + SNS
```

### DynamoDB Single-Table Access Patterns (`warmroute-{env}-main`)

| Entity | PK | SK | GSI1PK / GSI1SK | GSI2PK / GSI2SK |
|---|---|---|---|---|
| Donation | `DONATION#<id>` | `META` | `ENTITY#DONATION` / `<status>#<date>#<id>` | `CATEGORY#<cat>` / `CP#<cp>#DON#<id>` |
| Inventory | `INVENTORY#<cat>` | `CP#<cp_id>` | `ENTITY#INVENTORY` / `<cat>#<cp_id>` | — |
| Shelter | `SHELTER#<id>` | `PROFILE` | `ENTITY#SHELTER` / `<area>#<id>` | — |
| Request | `REQUEST#<id>` | `META` | `ENTITY#REQUEST` / `<status>#<urgency>#<id>` | `SHELTER#<id>` / `REQUEST#<ts>#<id>` |
| Collection Point | `CP#<id>` | `META` | `ENTITY#COLLECTION_POINT` / `<id>` | — |
| Allocation | `ALLOCATION#<id>` | `META` | `ENTITY#ALLOCATION` / `<status>#<ts>#<id>` | `REQUEST#<id>` / `ALLOC#<ts>#<id>` |
| Delivery | `DELIVERY#<id>` | `META` | `ENTITY#DELIVERY` / `<status>#<ts>#<id>` | `VOLUNTEER#<uid>` / `DELIVERY#<ts>#<id>` |
| Delivery Audit | `DELIVERY#<id>` | `AUDIT#<ts>#<eid>` | — | — |
| System Audit | `AUDIT#<yyyymmdd>` | `<ts>#<eid>` | `ENTITY#AUDIT` / `<ts>#<eid>` | — |
| Settings | `CONFIG#SYSTEM` | `SETTINGS` | — | — |

---

## Environment Modes (`DEMO` vs. `PRODUCTION`)

WarmRoute enforces two strictly separated runtime modes controlled exclusively by the backend (never by an editable frontend toggle):

| Aspect | `DEMO` Mode (Local Only) | `PRODUCTION` Mode (AWS) |
|---|---|---|
| Backend `APP_MODE` | `DEMO` (set explicitly in `local_server.py`) | `PRODUCTION` (enforced in `infrastructure/template.yaml`) |
| Data Store | Thread-safe `InMemoryStore` with demo seed data | Amazon DynamoDB (`DB_BACKEND=dynamodb`, **zero** sample data) |
| Authentication | Demo role selection (`X-Demo-Role` header) | Amazon Cognito Hosted UI OAuth2 + PKCE (`AUTH_MODE=cognito`) |
| Weather Defaults | Local demo reading | Empty & `verified: false` until configured by admin/source |
| QR Signing | Local development secret; no Secrets Manager required | AWS Secrets Manager-generated secret retrieved at runtime |
| Failure Behavior | Local stub notifications / evidence metadata | **Fail-closed:** `503 SERVICE_UNAVAILABLE` / `500 CONFIGURATION_ERROR`; never falls back to demo data |
| Service Health Status | Marked `Local Demo` | Live probes for supported services; S3 is configuration-only to preserve least-privilege access |

`validate_runtime_config()` blocks startup in `PRODUCTION` if required DynamoDB/Cognito settings are missing, `DB_BACKEND != dynamodb`, `AUTH_MODE != cognito`, `DEMO_MODE=true`, or `SEED_DEMO_DATA=true`. It also requires a valid `QR_SIGNING_SECRET_ARN` and rejects plaintext `QR_SIGNING_SECRET`. The QR signing secret is retrieved securely from AWS Secrets Manager at runtime. Production never falls back to the local development secret.

---

## Running Locally (DEMO Mode)

### 1. Start the Backend API

```bash
cd backend
uv venv --python 3.12 .venv
# Activate .venv, then:
uv pip install -r requirements-dev.txt
python local_server.py
```

`local_server.py` explicitly sets `APP_MODE=DEMO`, `DB_BACKEND=memory`, `AUTH_MODE=demo`, `DEMO_MODE=true`, and `SEED_DEMO_DATA=true`. Check `http://127.0.0.1:8000/health` or `http://127.0.0.1:8000/api/system/status`.

*(Windows note: if Smart App Control blocks `.venv\Scripts\python.exe`, run using the `uv`-managed Python 3.12 executable directly with `$env:PYTHONPATH = "backend\src;backend\.deps"`.)*

### 2. Start the Frontend

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api/*` directly to `http://127.0.0.1:8000`.

### 3. Production Frontend Build

```bash
cd frontend
npm run build
```

---

## Running Automated Tests

```bash
python -m pytest tests -v
```

*(Or with `$env:PYTHONPATH = "backend\src;backend\.deps"` using Python 3.12.)*

Tests verify:

- WarmMatch priority formula, determinism, and tie-breaking
- Partial allocation, category matching, and insufficient stock handling
- NeedFresh stale request blocking & reconfirmation
- Weather verification & stale reading warnings
- RouteWise hub clustering & Haversine distances
- Multi-threaded concurrent StockLock reservations & volunteer delivery claim races
- Full API workflow (Donation → Request → WarmMatch → StockLock Approval → Volunteer Pickup → Proof of Warmth QR Verification)
- Server-side RBAC authorization checks (`401` / `403`)
- DEMO vs. PRODUCTION mode separation and fail-closed production validation
- Secrets Manager QR secret retrieval, caching, malformed-response handling, retrieval-failure handling, and log sanitization
- Moto-mocked AWS DynamoDB `TransactWriteItems` & GSI access patterns

---

## Deploying to AWS (`PRODUCTION` Mode: SAM + Amplify)

1. Install and configure the AWS CLI and AWS SAM CLI (`aws configure`).
2. Review the AWS region, account, budget alerts, and expected service costs before deployment.
3. Build the backend stack:

```bash
cd infrastructure
sam build -t template.yaml
```

4. Deploy the production stack using the configured `prod` environment:

```bash
sam deploy --config-env prod --parameter-overrides "Environment=prod AuthMode=cognito CorsOrigin=https://frontend-tau-rust-12.vercel.app"
```

**QR signing secret:** CloudFormation creates a 64-character random secret in AWS Secrets Manager. The Lambda API function receives only the secret ARN and has narrowly scoped `secretsmanager:GetSecretValue` permission for that secret. No QR signing secret parameter or plaintext Lambda environment variable is required. The secret is retained if the CloudFormation stack is deleted or replaced. Do not manually generate, paste, or commit a QR signing secret.

5. Record the CloudFormation outputs (`ApiBaseUrl`, `CognitoUserPoolId`, `CognitoClientId`, `EvidenceBucketName`, `SnsTopicArn`).
6. Configure the Cognito Hosted UI domain and add your frontend URL as an allowed callback and sign-out URL (OAuth2 Authorization Code grant with `openid`, `email`, and `profile` scopes).
7. Configure frontend environment variables using `frontend/.env.example`:
   - `VITE_API_BASE_URL` = `<ApiBaseUrl>/api`
   - `VITE_AWS_REGION` = `ap-south-1`
   - `VITE_COGNITO_USER_POOL_ID` = `<CognitoUserPoolId>`
   - `VITE_COGNITO_CLIENT_ID` = `<CognitoClientId>`
   - `VITE_COGNITO_DOMAIN` = `<your-cognito-hosted-ui-domain>`
   - `VITE_COGNITO_REDIRECT_URI` = `https://frontend-tau-rust-12.vercel.app`
8. Create Cognito users and assign them to the `admin`, `donor`, `shelter`, or `volunteer` User Pool group. For shelter users, set `custom:shelter_id` to their registered shelter ID.
9. Sign in and use **Settings → Verify Connections** to check the configured AWS integrations. DynamoDB, Cognito, and SNS support live probes; S3 is reported as configured without a live bucket-list permission.
10. Never commit secrets, `.env` files, AWS access keys, or credentials to Git.

---

## Operational Transparency:

- **Settings → AWS Cloud Integration Status** distinguishes `Connected` (successfully probed), `Configured` (configuration present but not live-probed), `Unavailable` (failed or missing required configuration), `Unverified` (optional or unverified production integration), and `Local Demo`.
- RouteWise explicitly documents that it uses a greedy proximity-grouping heuristic and does not claim globally optimal vehicle routing.
- Secrets Manager retrieval errors are logged using sanitized error labels; secret values and AWS response bodies are never logged.
- The QR secret is cached within each Lambda execution environment. Rotating it invalidates QR codes signed with the previous secret unless a dual-key verification strategy is implemented.

