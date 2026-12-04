/** Typed endpoint wrappers. One place per resource, mirroring docs/API.md. */

import { api } from "@/lib/api-client";
import { env } from "@/lib/env";
import type {
  ApprovalAction,
  ApprovalRequest,
  AuditLog,
  Breakdown,
  Category,
  CreateExpenseInput,
  Department,
  Expense,
  ExpenseListItem,
  Me,
  Notification,
  OrgSettings,
  Overview,
  Page,
  Policy,
  PolicySimulationResponse,
  PolicyVersion,
  PolicyEvaluation,
  Receipt,
  RiskFlag,
  SystemStatus,
  TimelineEntry,
  TokenPair,
  UserSummary,
} from "@/lib/types";

export const authApi = {
  login: (email: string, password: string) =>
    api.post<TokenPair>("/auth/login", { email, password }),
  logout: () => api.post<{ status: string; message?: string }>("/auth/logout"),
  me: () => api.get<Me>("/auth/me"),
  refresh: () => api.post<TokenPair>("/auth/refresh", {}),
} as const;

export interface ExpenseQuery {
  page?: number;
  page_size?: number;
  q?: string;
  status?: string;
  status_in?: string;
  sort?: string;
  department_id?: string;
  category_id?: string;
  submitter_id?: string;
  currency?: string;
  date_from?: string;
  date_to?: string;
  min_amount?: string;
  max_amount?: string;
}

function queryString(input: object): string {
  const params = new URLSearchParams();
  Object.entries(input as Record<string, unknown>).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  });
  const suffix = params.toString();
  return suffix ? `?${suffix}` : "";
}

export const expenseApi = {
  list: (query: ExpenseQuery = {}) =>
    api.get<Page<ExpenseListItem>>(`/expenses${queryString(query)}`),
  get: (id: string) => api.get<Expense>(`/expenses/${id}`),
  create: (input: CreateExpenseInput, idempotencyKey: string) =>
    api.post<{ expense: Expense; replayed: boolean }>("/expenses", input, {
      headers: { "Idempotency-Key": idempotencyKey },
    }),
  timeline: (id: string) => api.get<TimelineEntry[]>(`/expenses/${id}/timeline`),
  riskFlags: (id: string) => api.get<RiskFlag[]>(`/expenses/${id}/risk-flags`),
  cancel: (id: string, reason?: string) =>
    api.post<Expense>(`/expenses/${id}/cancel${queryString({ reason })}`),
  uploadReceipt: (expenseId: string, file: File) => {
    // Keep in sync with backend UPLOAD_MAX_BYTES (4 MB for the Vercel proxy path).
    // Multipart overhead is a few KB, so a 4 MB file stays under Vercel's ~4.5 MB limit.
    const MAX_RECEIPT_BYTES = 4 * 1024 * 1024;
    if (file.size > MAX_RECEIPT_BYTES) {
      throw new Error(
        `Receipt exceeds the ${MAX_RECEIPT_BYTES} byte limit (${file.size} bytes).`,
      );
    }
    const form = new FormData();
    form.append("file", file);
    return api.post<Receipt>(`/expenses/${expenseId}/receipts`, form);
  },
} as const;

export const categoryApi = {
  list: () => api.get<Category[]>("/categories"),
} as const;

export interface ApprovalQuery {
  page?: number;
  page_size?: number;
  status?: string;
  assigned_to_me?: boolean;
  q?: string;
  category_id?: string;
  department_id?: string;
  date_from?: string;
  date_to?: string;
  min_amount?: string;
  max_amount?: string;
  sort?: string;
}

export const approvalApi = {
  list: (query: ApprovalQuery = {}) =>
    api.get<Page<ApprovalRequest>>(`/approvals${queryString(query)}`),
  get: (id: string) => api.get<ApprovalRequest>(`/approvals/${id}`),
  actions: (id: string) => api.get<ApprovalAction[]>(`/approvals/${id}/actions`),
  approve: (id: string, body: { comment?: string; expected_version?: number }) =>
    api.post<ApprovalRequest>(`/approvals/${id}/approve`, body),
  reject: (id: string, body: { comment: string; expected_version?: number }) =>
    api.post<ApprovalRequest>(`/approvals/${id}/reject`, body),
  comment: (id: string, comment: string) =>
    api.post<ApprovalAction>(`/approvals/${id}/comments`, { comment }),
} as const;

export const analyticsApi = {
  overview: (query: { date_from?: string; date_to?: string; department_id?: string } = {}) =>
    api.get<Overview>(`/analytics/overview${queryString(query)}`),
  breakdown: (query: { date_from?: string; date_to?: string; department_id?: string } = {}) =>
    api.get<Breakdown>(`/analytics/breakdown${queryString(query)}`),
  exportUrl: (query: { date_from?: string; date_to?: string; department_id?: string } = {}) =>
    `${env.apiBaseUrl}/analytics/export.csv${queryString(query)}`,
} as const;

export const notificationApi = {
  list: (query: { page?: number; page_size?: number; unread_only?: boolean } = {}) =>
    api.get<Page<Notification>>(`/notifications${queryString(query)}`),
  unreadCount: () => api.get<{ unread: number }>("/notifications/unread-count"),
  markRead: (id: string) => api.post<Notification>(`/notifications/${id}/read`),
  markAllRead: () => api.post<{ message?: string }>("/notifications/read-all"),
} as const;

export const auditApi = {
  list: (
    query: {
      page?: number;
      page_size?: number;
      action?: string;
      entity_type?: string;
      actor_id?: string;
      date_from?: string;
      date_to?: string;
    } = {},
  ) => api.get<Page<AuditLog>>(`/audit-logs${queryString(query)}`),
} as const;

export const settingsApi = {
  get: () => api.get<OrgSettings>("/settings"),
  update: (body: Partial<OrgSettings>) => api.patch<OrgSettings>("/settings", body),
  status: () => api.get<SystemStatus>("/settings/status"),
} as const;

export const policyApi = {
  list: (query: { page?: number; page_size?: number; is_active?: boolean; scope?: string; q?: string } = {}) =>
    api.get<Page<Policy>>(`/policies${queryString(query)}`),
  get: (id: string) => api.get<Policy>(`/policies/${id}`),
  create: (body: Record<string, unknown>) => api.post<Policy>("/policies", body),
  update: (id: string, body: Record<string, unknown>) => api.patch<Policy>(`/policies/${id}`, body),
  deactivate: (id: string) => api.delete<Policy>(`/policies/${id}`),
  evaluate: (body: {
    amount: string;
    currency: string;
    category_id: string;
    department_id: string;
    has_receipt: boolean;
    risk_score?: number;
  }) => api.post<PolicyEvaluation>("/policies/evaluate", body),
  simulate: (body: {
    policy_id?: string | null;
    scenarios: Array<{
      amount: string;
      currency: string;
      category_id: string;
      department_id: string;
      has_receipt: boolean;
      risk_score?: number | null;
      label?: string | null;
    }>;
  }) => api.post<PolicySimulationResponse>("/policies/simulate", body),
  versions: (id: string) => api.get<PolicyVersion[]>(`/policies/${id}/versions`),
  activate: (id: string) => api.post<{ id: string; is_active: boolean }>(`/policies/${id}/activate`, {}),
} as const;

export const peopleApi = {
  users: (query: {
    page?: number;
    page_size?: number;
    q?: string;
    role?: string;
    department_id?: string;
    is_active?: boolean;
  } = {}) => api.get<Page<UserSummary>>(`/users${queryString(query)}`),
  updateUser: (id: string, body: { full_name?: string; department_id?: string | null; is_active?: boolean }) =>
    api.patch<UserSummary>(`/users/${id}`, body),
  setRoles: (id: string, role_codes: string[]) =>
    api.post<UserSummary>(`/users/${id}/roles`, { role_codes }),
  deactivate: (id: string) => api.post<{ message?: string }>(`/users/${id}/deactivate`),
  departments: (includeInactive = false) =>
    api.get<Department[]>(`/departments${queryString({ include_inactive: includeInactive })}`),
  createDepartment: (body: {
    code: string;
    name: string;
    manager_user_id?: string | null;
    currency?: string;
    monthly_budget?: string | null;
  }) => api.post<Department>("/departments", body),
  updateDepartment: (
    id: string,
    body: { name?: string; manager_user_id?: string | null; is_active?: boolean; monthly_budget?: string | null },
  ) => api.patch<Department>(`/departments/${id}`, body),
  assignMember: (departmentId: string, userId: string) =>
    api.post<UserSummary>(`/departments/${departmentId}/members`, { user_id: userId }),
} as const;
