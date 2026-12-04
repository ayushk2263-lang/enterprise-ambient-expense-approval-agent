# ExpensIQ — Oracle Cloud Always Free Deployment Guide

Strictly zero-cost (₹0/month) production deployment of ExpensIQ on Oracle Cloud
Always Free + Vercel Hobby. Same-origin hosting through Caddy on the VM is the
recommended, most reliable option for authentication; Vercel Hobby with an
`/api` proxy rewrite is the documented alternative.

## 0. Cost and free-tier contract

- Monthly recurring cost target: **₹0**.
- Oracle Always Free (Ampere A1): 2 OCPU + 12 GB RAM, 200 GB block storage,
  20 GB object storage (post-trial), 10 TB outbound/month, ~50 Mbps network.
- Vercel Hobby: free for personal/non-commercial portfolio use.
- DuckDNS: free dynamic DNS.
- Let's Encrypt via Caddy: free TLS certificates.
- Gemini API: free tier (no billing account; data may be used to improve
  products).
- Never upgrade Oracle to Pay As You Go. Never enable paid Gemini billing.
  Never rely on the $300/30-day trial credit for ongoing operation.

### Budget alerts (soft limits only)

Budget alerts are **notifications, not hard caps**: Oracle evaluates them every
24 hours and they do NOT stop resource usage or billing. Create a $1 (or ₹100)
budget alert in the Oracle console (Billing → Budgets) before provisioning so
you are notified of any unexpected charge. Also set a Vercel spending limit of
$0 in the Vercel dashboard.

## 1. ARM64 compatibility (verified)

All required images and dependencies are multi-arch (linux/amd64 + linux/arm64)
or pure Python:

| Component | Image / package | ARM64 |
|---|---|---|
| OS | Ubuntu 24.04 ARM64 (Oracle image) | yes |
| PostgreSQL | `postgres:16-alpine` | multi-arch |
| Redis | `redis:7-alpine` | multi-arch |
| ClamAV | `clamav/clamav@sha256:55e069…` (index digest) | multi-arch index |
| Caddy | `caddy:2-alpine` | multi-arch |
| Python base | `python:3.12-slim` | multi-arch |
| Node (build) | `node:22-alpine` | multi-arch |
| Nginx (alt) | `nginx:1.27-alpine` | multi-arch |
| google-adk 2.3.0 | pure Python (py3-none-any) | yes |
| google-genai | pure Python | yes |
| asyncpg | ARM64 wheels published | yes |
| FastAPI/SQLAlchemy/Alembic | pure Python | yes |

The worker Dockerfile bakes the unmodified `expense_agent/` at `/original`
(read-only) so the original repository stays untouched.

## 2. Resource budget (12 GB RAM / 2 OCPU)

| Service | RAM (est.) | CPU |
|---|---|---|
| PostgreSQL 16 | 256–512 MB | low |
| Redis 7 | 32–64 MB | low |
| ClamAV (clamd + freshclam) | 1.0–1.5 GB (peak during signature update) | medium |
| FastAPI (uvicorn) | 256–512 MB | low |
| agent-worker (ADK + Gemini) | 512 MB–1 GB | medium |
| Caddy | 32–64 MB | low |
| OS + Docker | ~1 GB | low |
| **Total** | **~3.5–5 GB** | well under 2 OCPU |

ClamAV's first-boot signature download can take several minutes and ~1.5 GB
RAM; the compose `start_period: 180s` covers this. Signatures persist in the
`clamdb` volume so subsequent starts are fast.

Oracle idle reclamation: a VM is reclaimed only if CPU 95th percentile < 20% AND
network < 20% AND memory < 20% for 7 consecutive days (all three must hold).
This stack naturally uses 30–50% of RAM, so it will not be reclaimed. Do NOT
run artificial load generators.

## 3. Account setup (step by step)

### 3.1 Oracle Cloud Always Free registration

1. Go to https://cloud.oracle.com and click "Start for free".
2. Choose **Home Region = Mumbai (ap-mumbai-1)** (or Hyderabad). Home region
   cannot be changed later; pick Mumbai per preference.
3. Enter email, verify it, set a strong account password.
4. Complete identity verification:
   - **Credit/debit card required**: Visa or Mastercard. RuPay, PIN-debit and
     prepaid/virtual cards are usually rejected.
   - A small verification charge (≈ $1) is authorized and refunded; this is NOT
     a subscription. Do NOT upgrade to Pay As You Go.
   - India: a $300/30-day trial credit may be granted for select countries.
5. After registration, confirm you are on the **Always Free** tier, not
   Pay As You Go. In the console: Billing → Account → "Always Free".

**Pause here for your authorization before any provisioning.**

### 3.2 Create the Always Free Ampere A1 instance

Console → Compute → Instances → Create instance:

- Name: `expensiq-vm`
- Placement: Mumbai (ap-mumbai-1)
- Image: **Ubuntu 24.04 (aarch64 / ARM64)** — Minimal or standard.
- Shape: **VM.Standard.A1.Flex** (Ampere), **2 OCPU, 12 GB RAM** (the full
  Always Free allowance; do not exceed).
- Boot volume: 50–100 GB (within the 200 GB Always Free block storage).
- Networking: create a new VCN with a public subnet; assign a public IPv4.
- SSH keys: generate a new key pair in the console (download the private key
  `.key`) OR paste your own public key. **Never share the private key.**
- Click Create. Wait for RUNNING state.

Notes:
- Ampere A1 capacity is sometimes exhausted in a region; if "out of capacity",
  retry later or try Hyderabad. Do not switch to a paid shape.
- Note the public IP; you will point DuckDNS at it.

### 3.3 SSH access

```bash
chmod 600 ~/expensiq-vm.key
ssh -i ~/expensiq-vm.key ubuntu@<PUBLIC_IP>
```

On the VM:

```bash
sudo apt-get update && sudo apt-get upgrade -y
sudo apt-get install -y ca-certificates curl gnupg ufw
```

### 3.4 Firewall (Oracle Cloud + UFW)

Oracle Cloud has TWO firewalls: the VCN Security List (cloud side) and UFW
(host side). Both must allow 22/80/443.

**VCN Security List** (Console → Networking → VCN → Security Lists → Default):
Add ingress rules:
- TCP 22 from 0.0.0.0/0 (or your IP)
- TCP 80 from 0.0.0.0/0
- TCP 443 from 0.0.0.0/0
- UDP 443 from 0.0.0.0/0 (optional, HTTP/3)

**Host (UFW):** run `sudo bash scripts/ufw-firewall.sh` (exposes only 22/80/443).

PostgreSQL (5432), Redis (6379), ClamAV (3310), API (8000), worker (8100)
remain private on the Docker bridge network.

### 3.5 Docker + Compose on the VM

```bash
# Docker official repo (ARM64)
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker ubuntu
# log out and back in
docker --version
docker compose version
```

### 3.6 DuckDNS hostname

1. Sign up at https://www.duckdns.org (free, GitHub/Google/Reddit login).
2. Create subdomain `expensiq` → `expensiq.duckdns.org` (if available).
3. Note your token.
4. On the VM, create `/etc/expensiq/duckdns.env`:
   ```
   DUCKDNS_TOKEN=<token>
   DUCKDNS_DOMAIN=expensiq
   ```
   chmod 600. Never commit.
5. Install the update cron:
   ```
   */5 * * * * . /etc/expensiq/duckdns.env; /opt/expensiq/ExpensIQ/scripts/duckdns-update.sh >> /var/log/duckdns.log 2>&1
   ```
6. Run once manually to set the IP: `sudo bash scripts/duckdns-update.sh`.

### 3.7 Google AI Studio free API key

1. Go to https://aistudio.google.com/apikey (sign in with Google).
2. Create API key (free tier). Do NOT enable billing.
3. Note: free-tier data may be used to improve products; rate limits per
   project are not guaranteed and may change.
4. Free models available (Dec 2026): Gemini 3.5 Flash-Lite, 3.1 Flash-Lite,
   2.5 Flash-Lite, 2.0 Flash. **Gemini 2.5 Flash is deprecated** (auto-routes to
   3.5 Flash-Lite at Flash-Lite rates). The original agent's default model is
   `gemini-3.1-flash-lite` (free tier, ~10M TPM), which remains available; do
   NOT change the model string — override only via `MODEL_NAME`/`GEMINI_MODEL_NAME`
   if needed, and never mock.
5. Set `GEMINI_API_KEY` in the VM `.env`. Server-side only, never in browser.

### 3.8 Vercel account (alternative frontend)

1. Sign up at https://vercel.com (Hobby, free).
2. Import the GitHub repo `ExpensIQ` (after publishing) with Root Directory
   `ExpensIQ`. Build command is in `vercel.json`.
3. Set `VITE_API_BASE_URL` appropriately:
   - Same-origin via Caddy (recommended): deploy frontend on VM, skip Vercel.
   - Vercel + proxy: leave `VITE_API_BASE_URL=/api/v1`; `vercel.json` proxies
     `/api/*` to `https://expensiq.duckdns.org`.
4. Do not enable paid features (Analytics, Speed Insights, etc.).

### 3.9 GitHub repository (existing — do not create a new one)

Use the EXISTING repository `ayushk2263-lang/enterprise-ambient-expense-approval-agent`.
Do NOT create a separate repository, change the remote, or rewrite history.
All ExpensIQ changes stay under `ExpensIQ/`. Publishing steps require explicit
user authorization (see §6).

## 4. Deployment (after approvals)

```bash
# On the VM
sudo mkdir -p /opt/expensiq && sudo chown ubuntu:ubuntu /opt/expensiq
cd /opt/expensiq
git clone <YOUR_EXPENSIQ_REPO_URL>   # after publishing
cd ExpensIQ

cp .env.oracle.example .env
# fill POSTGRES_PASSWORD, JWT_SECRET, AGENT_WORKER_SECRET, GEMINI_API_KEY, etc.
# generate secrets:
python3 -c "import secrets; print(secrets.token_urlsafe(48))"

# Build frontend for Caddy (same-origin option)
cd frontend && npm ci && npm run build && cd ..
# copy build output into the frontend volume via a one-off container:
docker volume create expensiq_oracle_frontend 2>/dev/null || true
docker run --rm -v "$(pwd)/frontend/dist":/src:ro -v expensiq_oracle_frontend:/dst alpine sh -c 'cp -a /src/. /dst/'

# Deploy everything
bash scripts/deploy.sh
```

Then create restricted demo accounts (strong, unique passwords; never the
shared dev password `Password123!`):

```bash
docker compose -f infra/docker-compose.oracle.yml run --rm api \
  python -m app.cli create-admin --email demo-admin@expensiq.example \
  --full-name "Demo Finance Admin" --password-env DEMO_ADMIN_PASSWORD
# set DEMO_ADMIN_PASSWORD in the container env (pass via .env or -e)
```

Create additional employee/manager users via the admin UI or a seed script.

## 5. Same-origin vs Vercel decision

- **Recommended (most reliable auth):** serve frontend + backend together
  through Caddy on the VM (`expensiq.duckdns.org`). Single origin → cookies
  are host-only, `SameSite=lax` works, no CORS, no cross-site cookie issues.
- **Alternative:** Vercel Hobby frontend + `vercel.json` rewrite proxying
  `/api/*` to Oracle. Browser sees `vercel.app` as origin for both, so cookies
  are still same-site from the browser's perspective. Caveat: Vercel's edge
  proxy forwards `Host`/`X-Forwarded-*`; ensure `TRUSTED_PROXIES` includes
  Vercel's egress and `TRUSTED_HOSTS` includes the Vercel hostname if you
  also accept direct Vercel-origin requests. Test a full login/refresh/logout
  cycle on the deployed origin before claiming success.

Do not assume `SameSite=None` alone fixes browser auth; prefer same-origin.

## 6. GitHub publishing — EXISTING repository (requires explicit authorization)

Existing remote (do NOT change): `origin`
`https://github.com/ayushk2263-lang/enterprise-ambient-expense-approval-agent.git`
Default branch on remote: `main` (currently at `4d5da02` — the initial commit).
Local HEAD: `c45a346` (one commit ahead, "feat(expensiq): complete expense approval platform") plus uncommitted working-tree changes, all under `ExpensIQ/`.

Original 23 tracked files + `expense_agent/` are byte-for-byte unchanged (verified: 0 diff vs HEAD). No original file modified.

Before publishing, secret/artifact scan (run from repo root):

```bash
git status --short
git ls-files | grep -E '(^|/)\.env$|node_modules|/dist/|uploads/|\.key$|\.pem$' || echo "clean (no secrets/artifacts tracked)"
grep -RInE 'sk-[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{30,}|ghp_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|-----BEGIN .*PRIVATE KEY' . --exclude-dir=node_modules --exclude-dir=.git --exclude-dir=.venv 2>/dev/null | head || echo "no obvious secrets"
```

Publishing plan (execute ONLY after explicit authorization):
1. `git remote -v` — confirm existing remote is unchanged (do NOT add a new remote).
2. Stage ONLY verified `ExpensIQ/` files: `git add ExpensIQ/` (original files are unchanged, so this stages only ExpensIQ changes).
3. Commit with an appropriate message (proposed below).
4. Push to the existing remote's `main` branch as a fast-forward (origin/main is an ancestor of local HEAD, so no force-push and no history rewrite): `git push origin HEAD:main`.
5. Keep the original repository structure, 23 tracked files, `expense_agent/`, README, license, attribution, and commit history intact.

Proposed commit message:
```
feat(expensiq): Oracle Cloud zero-cost deployment configs and verification

Add Oracle Cloud Always Free single-host deployment (Docker Compose, Caddy,
env templates, deploy/migrate/backup/health/ufw/duckdns scripts), Vercel
same-origin API proxy rewrite, and deployment guide. Reuses existing infra.
No original files or expense_agent/ modified. Original 23 tracked files unchanged.
```

**No commit, push, or remote change has been performed. Awaiting explicit
authorization.**

## 10. Vercel Hobby same-origin proxy compatibility (investigation result)

Verified against Vercel Hobby docs (Dec 2026):
- **Proxied request timeout: 120 s** for rewrites to external origins. The worker's
  internal `agent_run_timeout_seconds` is preserved at its 120 s default (do NOT
  reduce it for the proxy); instead, the 120 s ceiling applies to the synchronous
  `/v1/assess` call that the backend makes to the worker. Typical assessments
  complete in seconds; a run that exceeds 120 s returns 504 through Vercel and
  is marked failed with retry/backoff. Background processing and the worker
  timeout are unchanged. If long-running assessments are expected, use Option B
  (Caddy same-origin, no proxy ceiling).
- **Request body size**: Vercel serverless functions cap at 4.5 MB on Hobby.
  External-rewrite bodies are streamed through the router but the documented
  safe limit is ~4.5 MB. Receipt uploads (`UPLOAD_MAX_BYTES`) must be ≤ 4 MB
  (e.g. 4194304) when using the Vercel proxy, or receipts > 4 MB fail. The
  Caddy same-origin option has no such limit and keeps the full 10 MB.
- **Fast Origin Transfer: 10 GB/month** on Hobby (proxy traffic to Oracle).
  Receipt uploads + API traffic count; a portfolio demo is well within this.
- **Fast Data Transfer: 100 GB/month** (CDN to browser).
- **Hobby terms: personal/non-commercial use only.** A recruiter-facing
  portfolio demo is personal (showcasing skills), but disclose this limitation;
  if Vercel flags it, fall back to Caddy-on-Oracle same-origin hosting.
- **Hobby projects may be shut down without notice**; keep a reproducible
  deploy path (Caddy option) as fallback.
- Cookies: Vercel proxy makes the API same-origin (`expensiq.vercel.app/api` ->
  Oracle), so `COOKIE_SAMESITE=lax` + `COOKIE_SECURE=true` host-only cookie
  works without `SameSite=None`. CSRF double-submit cookie still functions.

Conclusion: Vercel + `/api` rewrite is compatible for auth/cookies/CSRF and is
the preferred frontend host. One adjustment required for the proxy path:
  1. `UPLOAD_MAX_BYTES=4194304` (≤ 4 MB) to fit Vercel's request-body limit.
The worker timeout is preserved (120 s). If the body/timeout limits are
unacceptable, host the frontend on Oracle via Caddy (same-origin, no body or
proxy timeout limits) — configs already provided (Option B).

## 7. Verification checklist (run against the LIVE deployment)

- [ ] `https://expensiq.duckdns.org/api/v1/health` → 200
- [ ] `https://expensiq.duckdns.org/api/v1/health/ready` → 200 (DB + both schemas + scanner)
- [ ] Employee login / logout / session refresh on the real origin
- [ ] Expense submission + receipt upload + real ClamAV scan (verify clamd log)
- [ ] Live Gemini + ADK processing (assessment returns risk score)
- [ ] Manager approve + reject
- [ ] Finance Admin dashboard, analytics, audit logs
- [ ] Policy simulator (no mutation of active policies/expenses)
- [ ] Policy version history
- [ ] Risk flags
- [ ] Notifications
- [ ] Redis rate limiting (429 + Retry-After on burst)
- [ ] DB persistence across container restart
- [ ] Receipt persistence across container restart
- [ ] HTTPS certificate valid (Caddy auto-provisioned)
- [ ] Recovery after `docker compose restart`
- [ ] Worker health `/v1/health` reports threshold 0.0

## 8. Backup and maintenance

- Daily: `bash scripts/backup.sh` (cron). Retain 30 days, off-site encrypted.
- Weekly: verify restore into a disposable VM/container.
- ClamAV signatures: persist in `clamdb` volume; `FRESHCLAM_CHECKS=4` (4/day).
- Updates: pull new images, `docker compose ... up -d --build`, re-run
  migrations. Rollback = redeploy previous image (migrations are forward-only).
- Idle reclamation: stack uses >2.4 GB RAM naturally; no artificial load.

## 9. Remaining limitations

- Gemini free tier: no SLA, rate limits per-project may change, data may be
  used to improve products. Not suitable for sensitive production data.
- Oracle Always Free: capacity can be exhausted in a region; network capped
  ~50 Mbps; object storage drops to 20 GB post-trial.
- ClamAV first-boot signature download takes several minutes.
- Single VM = single point of failure; no HA. Acceptable for a portfolio.
- Budget alerts are soft (24h evaluation); they do not enforce hard limits.
- No paid monitoring; rely on health endpoints + logs.