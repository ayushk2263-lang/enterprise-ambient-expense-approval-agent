import { createBrowserRouter, RouterProvider } from "react-router-dom";

import { ProtectedRoute } from "@/components/auth/protected-route";
import { AppShell } from "@/components/layout/app-shell";
import { AuthProvider } from "@/hooks/use-auth";
import { AnalyticsPage } from "@/pages/analytics";
import { ApprovalDetailPage } from "@/pages/approval-detail";
import { ApprovalsPage } from "@/pages/approvals";
import { AuditPage } from "@/pages/audit";
import { EmployeesPage } from "@/pages/employees";
import { ExpenseDetailPage } from "@/pages/expense-detail";
import { ExpenseNewPage } from "@/pages/expense-new";
import { ExpensesPage } from "@/pages/expenses";
import { LoginPage } from "@/pages/login";
import { NotFound } from "@/pages/not-found";
import { NotificationsPage } from "@/pages/notifications";
import { OverviewPage } from "@/pages/overview";
import { PoliciesPage } from "@/pages/policies";
import { PolicySimulatorPage } from "@/pages/policy-simulator";
import { ProfilePage } from "@/pages/profile";
import { SettingsPage } from "@/pages/settings";

/**
 * Route table.
 *
 * Every signed-in route is behind `ProtectedRoute`; role-restricted pages are
 * gated again with an explicit role list. The API re-checks every request, so
 * this is navigation hygiene rather than a security boundary.
 */
const router = createBrowserRouter([
  { path: "/login", element: <LoginPage /> },
  {
    path: "/",
    element: (
      <ProtectedRoute>
        <AppShell />
      </ProtectedRoute>
    ),
    children: [
      { index: true, element: <OverviewPage /> },
      { path: "expenses", element: <ExpensesPage /> },
      { path: "expenses/new", element: <ExpenseNewPage /> },
      { path: "expenses/:expenseId", element: <ExpenseDetailPage /> },
      { path: "notifications", element: <NotificationsPage /> },
      { path: "profile", element: <ProfilePage /> },
      {
        path: "approvals",
        element: (
          <ProtectedRoute roles={["manager", "finance_admin"]}>
            <ApprovalsPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "approvals/:requestId",
        element: (
          <ProtectedRoute roles={["manager", "finance_admin"]}>
            <ApprovalDetailPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "analytics",
        element: (
          <ProtectedRoute roles={["manager", "finance_admin"]}>
            <AnalyticsPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "policies",
        element: (
          <ProtectedRoute roles={["finance_admin"]}>
            <PoliciesPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "policies/simulator",
        element: (
          <ProtectedRoute roles={["finance_admin"]}>
            <PolicySimulatorPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "employees",
        element: (
          <ProtectedRoute roles={["finance_admin"]}>
            <EmployeesPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "audit",
        element: (
          <ProtectedRoute roles={["finance_admin"]}>
            <AuditPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "settings",
        element: (
          <ProtectedRoute roles={["finance_admin"]}>
            <SettingsPage />
          </ProtectedRoute>
        ),
      },
      { path: "*", element: <NotFound /> },
    ],
  },
]);

export function App() {
  return (
    <AuthProvider>
      <RouterProvider router={router} />
    </AuthProvider>
  );
}
