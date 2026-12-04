# ExpensIQ Roadmap

Follow-up work after the Phase 1–6 implementation and the final review
(`docs/FINAL_CODE_REVIEW.md`). Nothing here is implemented; it is a prioritised
plan.

Priority scale: **P0** = blocks the first production release, **P1** = next
release, **P2** = planned, **P3** = opportunistic.
Timing is either **Before release** or **After release**.

---

## 1. Mandatory production-readiness

### 1.1 Real malware scanning for receipts
* **Problem:** receipts are scanned by a local heuristic (EICAR, executable
  magic, PDF active content), so a real malicious document can be stored and
  served.
* **Benefit:** closes the highest-severity gap in the upload path and satisfies
  most security questionnaires.
* **Complexity:** Medium.
* **Dependencies:** a vendor or a ClamAV sidecar; a queue/retry path for
  asynchronous verdicts; `receipt_scanning_backend` extended from
  `local|disabled` to the vendor backend.
* **Priority:** P0.
* **Timing:** Before release.

### 1.2 Production topology proven end-to-end
* **Problem:** the reference Composer topology (`infra/docker-compose.prod.yml`)
  has never been started; only static configuration review has happened.
* **Benefit:** removes the risk that the first real deployment fails on startup.
* **Complexity:** Low.
* **Dependencies:** Docker host; Redis; a staging database; the agent-worker image.
* **Priority:** P0.
* **Timing:** Before release.

### 1.3 Real Pub/Sub push authentication verified
* **Problem:** OIDC verification is implemented and fail-closed, but no real push
  token has ever been validated in this environment.
* **Benefit:** proves the ambient-ingestion path before it is pointed at live
  traffic.
* **Complexity:** Low.
* **Dependencies:** Google Cloud project, topic, push subscription, service account.
* **Priority:** P0.
* **Timing:** Before release.

### 1.4 Agent-worker deployment and model credentials
* **Problem:** the worker is not part of the production Compose file and real
  Gemini/ADK assessment has only been exercised against stubs.
* **Benefit:** delivers the product's core differentiator in production, and
  validates crash recovery of the ADK session store.
* **Complexity:** Medium.
* **Dependencies:** Vertex AI or Gemini API credentials; the read-only original
  agent source; an ADK schema with `CREATE` rights.
* **Priority:** P0.
* **Timing:** Before release.

### 1.5 Backup, restore and retention drills
* **Problem:** retention jobs exist, but no restore has ever been rehearsed and
  the audit trail's recovery point objective is undefined.
* **Benefit:** makes the financial audit trail defensible.
* **Complexity:** Medium.
* **Dependencies:** managed PostgreSQL with PITR; documented RPO/RTO targets.
* **Priority:** P1.
* **Timing:** Before release.

---

## 2. Reliability and security improvements

### 2.1 Secret manager integration
* **Problem:** secrets arrive as environment variables, which are visible to
  anything that can inspect the container.
* **Benefit:** rotation without redeploy, no plaintext secrets in process env.
* **Complexity:** Medium.
* **Dependencies:** Secret Manager (or Vault) plus an init path in both services.
* **Priority:** P1.
* **Timing:** After release.

### 2.2 Outbox/queue for agent assessment
* **Problem:** assessment runs in a request-scoped background task; a process
  restart loses the work (it is recovered later, but latency is unbounded).
* **Benefit:** predictable assessment latency and no lost resumes.
* **Complexity:** High.
* **Dependencies:** a durable queue (Pub/Sub or Cloud Tasks); worker autoscaling.
* **Priority:** P1.
* **Timing:** After release.

### 2.3 Structured error budget and alerting
* **Problem:** failures are logged but nothing aggregates them into signals.
* **Benefit:** faster detection of ingestion, agent and approval regressions.
* **Complexity:** Low.
* **Dependencies:** the observability stack in §7.
* **Priority:** P1.
* **Timing:** After release.

### 2.4 Automated dependency and container scanning
* **Problem:** dependency CVEs are only found by hand.
* **Benefit:** keeps the supply chain auditable with no ongoing effort.
* **Complexity:** Low.
* **Dependencies:** CI pipeline, registry scanning.
* **Priority:** P2.
* **Timing:** After release.

### 2.5 Receipt `scan_status` default hardening
* **Problem:** the column defaults to `clean`, so a future writer that forgets to
  set it would create a trusted receipt.
* **Benefit:** defence in depth in the upload path.
* **Complexity:** Low.
* **Dependencies:** one migration plus a backfill.
* **Priority:** P2.
* **Timing:** After release.

---

## 3. Enterprise features

### 3.1 SSO via OIDC/SAML
* **Problem:** users are managed locally with passwords; enterprises will not
  accept a second identity store.
* **Benefit:** removes password management, enables central deprovisioning.
* **Complexity:** High.
* **Dependencies:** an IdP, group→role mapping, JIT provisioning.
* **Priority:** P1.
* **Timing:** After release.

### 3.2 Multi-level and delegated approval chains
* **Problem:** one approver role per expense; real policies need "manager, then
  finance above X".
* **Benefit:** fits existing approval matrices and reduces policy workarounds.
* **Complexity:** High.
* **Dependencies:** an ordered approval-step model, policy schema extension,
  notification fan-out.
* **Priority:** P1.
* **Timing:** After release.

### 3.3 Expense delegation and out-of-office
* **Problem:** a manager on leave blocks their queue.
* **Benefit:** keeps cycle time low during absences.
* **Complexity:** Medium.
* **Dependencies:** approval-chain model (§3.2), audit of delegated decisions.
* **Priority:** P2.
* **Timing:** After release.

### 3.4 Multi-entity / multi-currency accounting
* **Problem:** one organisation, one base currency; totals are never converted.
* **Benefit:** supports groups with several legal entities and FX reporting.
* **Complexity:** High.
* **Dependencies:** FX rate source, entity model, reporting changes.
* **Priority:** P2.
* **Timing:** After release.

### 3.5 Fine-grained permission roles
* **Problem:** three fixed roles; auditors want read-only audit access without
  settings rights.
* **Benefit:** least privilege for auditors and finance analysts.
* **Complexity:** Medium.
* **Dependencies:** permission table, role editor UI, migration of existing grants.
* **Priority:** P2.
* **Timing:** After release.

---

## 4. AI enhancements

### 4.1 Retrieval over historical decisions
* **Problem:** the agent scores each expense in isolation and cannot compare it
  with how similar expenses were treated.
* **Benefit:** more consistent risk scores and fewer false escalations.
* **Complexity:** High.
* **Dependencies:** embeddings store, decision history indexing, PII-safe
  retrieval (redacted text only).
* **Priority:** P2.
* **Timing:** After release.

### 4.2 Receipt OCR and line-item extraction
* **Problem:** receipts are stored but not read, so itemisation is manual.
* **Benefit:** automatic itemisation, duplicate detection and mismatch checks.
* **Complexity:** High.
* **Dependencies:** an OCR/document AI service; scan-then-OCR pipeline; PII policy
  for extracted text.
* **Priority:** P1.
* **Timing:** After release.

### 4.3 Duplicate and split-expense detection
* **Problem:** resubmitted or split expenses are only caught by exact file hash.
* **Benefit:** direct financial recovery; a common audit finding.
* **Complexity:** Medium.
* **Dependencies:** merchant normalisation, fuzzy matching, reviewer feedback loop.
* **Priority:** P1.
* **Timing:** After release.

### 4.4 Evaluation harness for the risk model
* **Problem:** agent quality is unmeasured; prompt or model changes cannot be
  compared.
* **Benefit:** prevents silent quality regressions.
* **Complexity:** Medium.
* **Dependencies:** a labelled decision set, the `agents-cli eval` workflow,
  offline scoring.
* **Priority:** P1.
* **Timing:** After release.

### 4.5 Explanation surface for reviewers
* **Problem:** reviewers see a score and factors but not what would change the
  outcome.
* **Benefit:** faster, better-justified decisions and fewer escalations.
* **Complexity:** Medium.
* **Dependencies:** persisted policy trace (§4.4), decision record extensions.
* **Priority:** P2.
* **Timing:** After release.

---

## 5. Integrations

### 5.1 Accounting export (QuickBooks / NetSuite / Xero)
* **Problem:** approved expenses are re-keyed into the ledger by hand.
* **Benefit:** removes the largest remaining manual step after approval.
* **Complexity:** High.
* **Dependencies:** vendor APIs, chart-of-accounts mapping, reconciliation state.
* **Priority:** P1.
* **Timing:** After release.

### 5.2 Corporate card feeds (Ramp / Brex / Amex)
* **Problem:** card transactions are entered manually or pushed ad hoc.
* **Benefit:** turns reconciliation into matching instead of data entry.
* **Complexity:** High.
* **Dependencies:** card provider API, transaction matching, idempotent ingestion.
* **Priority:** P1.
* **Timing:** After release.

### 5.3 Slack / Teams approvals
* **Problem:** approvers must open the web app to act.
* **Benefit:** materially faster approvals, the main driver of cycle time.
* **Complexity:** Medium.
* **Dependencies:** chat app credentials, signed action callbacks, the same
  authorization checks as the API.
* **Priority:** P1.
* **Timing:** After release.

### 5.4 HRIS sync (Workday / BambooHR)
* **Problem:** departments, managers and joiners/leavers are maintained by hand.
* **Benefit:** removes the most common source of stale authorization data.
* **Complexity:** Medium.
* **Dependencies:** HRIS API, SCIM or scheduled sync, conflict rules.
* **Priority:** P2.
* **Timing:** After release.

### 5.5 Email ingestion for receipts
* **Problem:** receipts arrive by email and are forwarded manually.
* **Benefit:** captures spend at the point of occurrence.
* **Complexity:** Medium.
* **Dependencies:** inbound email provider, sender verification, the existing
  scan-before-store pipeline.
* **Priority:** P2.
* **Timing:** After release.

---

## 6. Product differentiation

### 6.1 Policy simulator
* **Problem:** finance admins cannot see how a rule change would have affected
  past expenses before publishing it.
* **Benefit:** safe policy iteration; a concrete reason to choose ExpensIQ.
* **Complexity:** Medium.
* **Dependencies:** the deterministic engine (already pure), a replay endpoint,
  historical data access controls.
* **Priority:** P1.
* **Timing:** After release.

### 6.2 Approval SLA and escalation automation
* **Problem:** overdue approvals sit until someone notices.
* **Benefit:** predictable cycle time without manual chasing.
* **Complexity:** Medium.
* **Dependencies:** the existing `due_at`, a scheduler, escalation routing rules.
* **Priority:** P1.
* **Timing:** After release.

### 6.3 Mobile capture
* **Problem:** submitting from a phone is a desktop-shaped experience.
* **Benefit:** same-day submission, better receipt quality.
* **Complexity:** High.
* **Dependencies:** mobile client, camera capture, the existing upload API.
* **Priority:** P2.
* **Timing:** After release.

### 6.4 Budget guardrails per department
* **Problem:** budgets are stored but never enforced or surfaced at approval time.
* **Benefit:** prevents overspend instead of reporting it.
* **Complexity:** Medium.
* **Dependencies:** budget consumption queries, policy rule type, UI affordance.
* **Priority:** P2.
* **Timing:** After release.

### 6.5 Auditor workspace
* **Problem:** auditors need exports and evidence packs assembled by hand.
* **Benefit:** shortens audit cycles; strong enterprise differentiator.
* **Complexity:** Medium.
* **Dependencies:** audit export (§7), receipt packaging, retention guarantees.
* **Priority:** P2.
* **Timing:** After release.

---

## 7. Scaling and observability

### 7.1 Distributed tracing
* **Problem:** one expense touches API, worker, model and database with no
  correlated trace.
* **Benefit:** diagnosis of latency and failures in a single view.
* **Complexity:** Medium.
* **Dependencies:** OpenTelemetry SDK, collector, `X-Request-ID` propagation into
  the worker (already sent as a header).
* **Priority:** P1.
* **Timing:** After release.

### 7.2 Metrics and dashboards
* **Problem:** no time series for ingestion lag, assessment latency, approval
  cycle time or error rates.
* **Benefit:** capacity planning and SLO reporting.
* **Complexity:** Low.
* **Dependencies:** a metrics backend; counters in the existing services.
* **Priority:** P1.
* **Timing:** After release.

### 7.3 Horizontal API and worker scaling
* **Problem:** the API assumes one process for background recovery and the worker
  uses a fixed semaphore.
* **Benefit:** handles growth without redesign.
* **Complexity:** Medium.
* **Dependencies:** a leader election or advisory-lock guard for the recovery
  loop; Redis limiter (already supported); queue-based worker scaling (§2.2).
* **Priority:** P1.
* **Timing:** After release.

### 7.4 Query and index review at volume
* **Problem:** list, analytics and audit queries have not been measured against
  realistic data volumes.
* **Benefit:** avoids the first performance regression under real traffic.
* **Complexity:** Low.
* **Dependencies:** a seeded dataset of ~1M expenses, `EXPLAIN ANALYZE` review.
* **Priority:** P2.
* **Timing:** After release.

### 7.5 Read replicas for reporting
* **Problem:** analytics and exports run against the primary.
* **Benefit:** protects approval latency from reporting load.
* **Complexity:** Medium.
* **Dependencies:** a replica, a reporting session factory, replication-lag
  expectations.
* **Priority:** P3.
* **Timing:** After release.

---

## Suggested order

1. §1.1–§1.4 (production blockers), §1.5.
2. §6.1, §6.2, §7.1, §7.2 — visible value with contained risk.
3. §5.1, §5.2, §5.3, §3.1, §3.2, §4.2, §4.3, §4.4.
4. Everything else as demand appears.
