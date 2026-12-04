import type { LucideIcon } from "lucide-react";
import {
  BarChart3,
  Bell,
  ClipboardCheck,
  LayoutDashboard,
  PlusCircle,
  Receipt,
  ScrollText,
  Settings,
  ShieldCheck,
  Users,
} from "lucide-react";

/** Role codes mirror the backend enum (docs/API.md §1.2). */
export type RoleCode = "employee" | "manager" | "finance_admin";

export interface NavItem {
  label: string;
  to: string;
  icon: LucideIcon;
  description: string;
  /** Roles allowed to see the item. Enforced by the API; the UI filters in Phase 4. */
  roles: RoleCode[];
  end?: boolean;
}

/**
 * Navigation defined once for the sidebar and for page titles.
 *
 * The sidebar filters these by the authenticated user's roles. Hiding an item is
 * a convenience only — the API is the authority on permissions.
 */
export const navItems: NavItem[] = [
  {
    label: "Overview",
    to: "/",
    icon: LayoutDashboard,
    description: "Organization spending and approval health at a glance.",
    roles: ["employee", "manager", "finance_admin"],
    end: true,
  },
  {
    label: "Expenses",
    to: "/expenses",
    icon: Receipt,
    description: "Every expense you can see, with status and risk context.",
    roles: ["employee", "manager", "finance_admin"],
  },
  {
    label: "Submit Expense",
    to: "/expenses/new",
    icon: PlusCircle,
    description: "Submit an expense with receipts and category details.",
    roles: ["employee", "manager", "finance_admin"],
  },
  {
    label: "Approvals",
    to: "/approvals",
    icon: ClipboardCheck,
    description: "Review pending approvals with AI risk assessments.",
    roles: ["manager", "finance_admin"],
  },
  {
    label: "Analytics",
    to: "/analytics",
    icon: BarChart3,
    description: "Spending trends, category mix and approval performance.",
    roles: ["manager", "finance_admin"],
  },
  {
    label: "Policies",
    to: "/policies",
    icon: ShieldCheck,
    description: "Deterministic expense policies and approval thresholds.",
    roles: ["finance_admin"],
  },
  {
    label: "Employees",
    to: "/employees",
    icon: Users,
    description: "People, departments and role assignments.",
    roles: ["finance_admin"],
  },
  {
    label: "Audit Logs",
    to: "/audit",
    icon: ScrollText,
    description: "Immutable history of consequential actions.",
    roles: ["finance_admin"],
  },
  {
    label: "Notifications",
    to: "/notifications",
    icon: Bell,
    description: "Approval requests, decisions and alerts for you.",
    roles: ["employee", "manager", "finance_admin"],
  },
  {
    label: "Settings",
    to: "/settings",
    icon: Settings,
    description: "Organization preferences and automation guardrails.",
    roles: ["finance_admin"],
  },
];

export function findNavItem(pathname: string): NavItem | undefined {
  return navItems.find((item) =>
    item.end ? pathname === item.to : pathname === item.to || pathname.startsWith(`${item.to}/`),
  );
}
