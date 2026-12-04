/**
 * API contract types mirroring docs/API.md.
 *
 * Money is always a decimal **string** (e.g. "1250.00"): the browser never
 * performs authoritative arithmetic on it.
 */

export type RoleCode = "employee" | "manager" | "finance_admin";

export type ExpenseStatus =
  | "submitted"
  | "processing"
  | "auto_approved"
  | "pending_approval"
  | "approved"
  | "rejected"
  | "failed"
  | "cancelled";

export type PaymentMethod =
  | "card"
  | "corporate_card"
  | "cash"
  | "bank_transfer"
  | "other";

export interface Page<T> {
  items: T[];
  page: number;
  page_size: number;
  total: number;
  total_pages: number;
}

export interface UserRef {
  id: string;
  full_name: string;
  email: string;
}

export interface DepartmentRef {
  id: string;
  code: string;
  name: string;
}

export interface CategoryRef {
  id: string;
  code: string;
  name: string;
}

export interface Me {
  id: string;
  email: string;
  full_name: string;
  employee_code: string;
  roles: string[];
  is_active: boolean;
  department: DepartmentRef | null;
  manager_id: string | null;
  permissions: string[];
  last_login_at: string | null;
}

export interface Category {
  id: string;
  code: string;
  name: string;
  is_active: boolean;
}

export interface Receipt {
  id: string;
  expense_id: string;
  original_filename: string;
  content_type: string;
  byte_size: number;
  sha256: string;
  created_at: string;
  download_url: string | null;
  scan_status: "pending" | "clean" | "infected" | "error" | "skipped";
  scan_detail: string | null;
}

export interface ExpenseListItem {
  id: string;
  expense_number: string;
  title: string;
  submitter_name: string;
  department_name: string;
  category_name: string;
  amount: string;
  currency: string;
  status: ExpenseStatus;
  risk_score: number | null;
  submitted_at: string;
}

export interface RiskContext {
  score: number;
  factors: string[];
  summary: string;
  security_alert: boolean;
  redacted_categories: string[];
}

export interface Expense {
  id: string;
  expense_number: string;
  submitter: UserRef;
  department: DepartmentRef;
  category: CategoryRef;
  title: string;
  description: string;
  description_redacted: string | null;
  business_purpose: string | null;
  merchant: string | null;
  payment_method: PaymentMethod | null;
  amount: string;
  currency: string;
  incurred_on: string;
  status: ExpenseStatus;
  decision_source: string | null;
  source: string;
  risk: RiskContext | null;
  receipts: Receipt[];
  current_approval_request_id: string | null;
  submitted_at: string;
  decided_at: string | null;
  version: number;
}



export interface RiskFlag {
  id: string;
  expense_id: string;
  flag_type: string;
  severity: string;
  reason: string;
  related_expense_id: string | null;
  detector: string;
  detected_at: string;
}
export type ApprovalRequestStatus = "pending" | "approved" | "rejected" | "cancelled" | "expired";
export type ApprovalActionType = "approve" | "reject" | "comment" | "escalate";
export type RoutingReason =
  | "policy_auto_approve"
  | "above_threshold"
  | "ai_risk"
  | "injection_block"
  | "policy_blocked"
  | "manual_escalation"
  | "agent_failure";

export interface ApprovalAction {
  id: string;
  actor: UserRef | null;
  action: ApprovalActionType;
  comment: string | null;
  previous_status: string;
  new_status: string;
  created_at: string;
}

export interface AgentRunSummary {
  id: string;
  session_id: string;
  status: string;
  route: string | null;
  latency_ms: number | null;
}

export interface ApprovalRequest {
  id: string;
  expense: Expense;
  status: ApprovalRequestStatus;
  routing_reason: RoutingReason;
  assigned_to: UserRef | null;
  agent_run: AgentRunSummary | null;
  requested_at: string;
  due_at: string | null;
  resolved_at: string | null;
  actions: ApprovalAction[];
}

export interface CreateExpenseInput {
  category_id: string;
  title: string;
  description: string;
  business_purpose?: string;
  merchant?: string;
  payment_method?: PaymentMethod;
  amount: string;
  currency: string;
  incurred_on: string;
}

export interface TokenPair {
  access_token: string;
  token_type: string;
  expires_in: number;
  refresh_token?: string | null;
}

export interface TimelineEntry {
  at: string;
  kind: string;
  summary: string;
  actor: string | null;
}

export function riskLevel(score: number | null | undefined): "low" | "medium" | "high" | "unscored" {
  if (score === null || score === undefined) return "unscored";
  if (score <= 3) return "low";
  if (score <= 6) return "medium";
  return "high";
}

export interface BucketRow {
  key: string;
  label: string;
  expense_count: number;
  totals_by_currency: { currency: string; total_amount: string; expense_count: number }[];
}

export interface Breakdown {
  period: { from: string | null; to: string | null };
  status_counts: Record<ExpenseStatus, number>;
  by_department: BucketRow[];
  by_category: BucketRow[];
  risk_distribution: { level: string; count: number }[];
  policy_violations: number;
  processing_failures: number;
  agent_failures: number;
  turnaround: { decided_count: number; average_hours: number | null; pending_past_due: number };
  note: string | null;
}

export type PolicyScope = "global" | "department" | "category";
export type PolicyRuleType =
  | "auto_approve_max_amount"
  | "require_human_above_amount"
  | "risk_score_threshold"
  | "blocked_category"
  | "require_receipt_above"
  | "daily_submitter_limit"
  | "monthly_department_limit"
  | "currency_allowlist";

export interface PolicyRule {
  id: string;
  rule_type: PolicyRuleType;
  threshold_amount: string | null;
  threshold_currency: string;
  params: Record<string, unknown>;
  sequence: number;
  is_active: boolean;
}

export interface Policy {
  id: string;
  code: string;
  name: string;
  description: string | null;
  scope: PolicyScope;
  department: DepartmentRef | null;
  category: CategoryRef | null;
  priority: number;
  is_active: boolean;
  effective_from: string | null;
  effective_to: string | null;
  min_amount: string | null;
  max_amount: string | null;
  currency_restrictions: string[];
  requires_receipt: boolean;
  allows_automated_approval: boolean;
  auto_approve_max_amount: string | null;
  rules: PolicyRule[];
  created_at: string;
  updated_at: string;
}

export interface PolicyEvaluation {
  decision: "auto_approve" | "human_review" | "blocked";
  matched_rules: { policy_code: string; rule_type: string; reason: string }[];
  automated_approval_allowed: boolean;
  required_approver_role: string;
}



export interface PolicyVersion {
  id: string;
  policy_id: string;
  version_number: number;
  snapshot: Record<string, unknown>;
  change_summary: string | null;
  author_id: string | null;
  activated_at: string;
}

export interface SimulationMatchedRule {
  policy_code: string;
  rule_type: string;
  reason: string;
}

export interface SimulationOutcome {
  label: string | null;
  decision: "auto_approve" | "human_review" | "blocked";
  matched_rules: SimulationMatchedRule[];
  automated_approval_allowed: boolean;
}

export interface PolicySimulationResponse {
  policy_id: string | null;
  total: number;
  auto_approved: number;
  human_review: number;
  blocked: number;
  outcomes: SimulationOutcome[];
}
export interface Department {
  id: string;
  code: string;
  name: string;
  manager: UserRef | null;
  monthly_budget: string | null;
  currency: string;
  is_active: boolean;
  member_count: number;
  created_at: string;
}

export interface UserSummary {
  id: string;
  email: string;
  employee_code: string;
  full_name: string;
  roles: string[];
  is_active: boolean;
  department: DepartmentRef | null;
  manager_id: string | null;
  last_login_at: string | null;
  created_at: string;
}

export interface OrgSettings {
  org_name: string;
  base_currency: string;
  auto_approve_threshold: string;
  automated_approval_enabled: boolean;
  ai_enabled: boolean;
  require_receipt_above: string | null;
  approval_due_hours: number;
  timezone: string;
  updated_at: string;
}

export interface IntegrationStatus {
  name: string;
  configured: boolean;
  status: string;
  detail: string | null;
}

export interface SystemStatus {
  environment: string;
  version: string;
  checked_at: string;
  receipt_scanning: string;
  receipt_scanning_enforced: boolean;
  storage_backend: string;
  rate_limit_backend: string;
  rate_limit_enabled: boolean;
  integrations: IntegrationStatus[];
}

export interface Notification {
  id: string;
  type: string;
  title: string;
  body: string | null;
  expense_id: string | null;
  read_at: string | null;
  created_at: string;
}

export interface AuditLog {
  id: string;
  actor_id: string | null;
  actor_role: string | null;
  action: string;
  entity_type: string;
  entity_id: string | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  ip: string | null;
  user_agent: string | null;
  request_id: string | null;
  created_at: string;
}

export interface Overview {
  period: { from: string | null; to: string | null };
  totals_by_currency: { currency: string; total_amount: string; expense_count: number }[];
  counts: Record<ExpenseStatus, number>;
  pending_approval_count: number;
  recent_expenses: {
    id: string;
    expense_number: string;
    title: string;
    amount: string;
    currency: string;
    status: ExpenseStatus;
    submitted_at: string;
  }[];
  avg_risk_score: string | null;
  note: string | null;
}
