import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApprovalDetailPage } from "@/pages/approval-detail";
import { ApiError } from "@/lib/api-client";
import { renderWithProviders } from "@/test/render";

const api = vi.hoisted(() => ({
  get: vi.fn(),
  approve: vi.fn(),
  reject: vi.fn(),
  evaluate: vi.fn(),
  user: { id: "u-manager", roles: ["manager"] } as { id: string; roles: string[] },
}));

vi.mock("@/lib/api", () => ({
  approvalApi: { get: api.get, approve: api.approve, reject: api.reject },
  policyApi: { evaluate: api.evaluate },
}));

vi.mock("@/hooks/use-auth", () => ({
  useAuth: () => ({ user: api.user, status: "authenticated", hasRole: () => true }),
}));

function request(overrides: Record<string, unknown> = {}) {
  return {
    id: "req-1",
    status: "pending",
    routing_reason: "above_threshold",
    requested_at: "2026-11-20T10:00:00Z",
    due_at: "2026-11-22T10:00:00Z",
    resolved_at: null,
    assigned_to: { id: "u-manager", full_name: "Mo Manager" },
    actions: [],
    agent_run: null,
    expense: {
      id: "exp-1",
      expense_number: "EXP-2026-0001",
      title: "Client dinner",
      description: "Dinner with the client account team",
      business_purpose: "Close Q4 renewal",
      merchant: "The Brasserie",
      payment_method: "corporate_card",
      amount: "120.50",
      currency: "USD",
      incurred_on: "2026-11-20",
      status: "pending_approval",
      version: 3,
      submitted_at: "2026-11-20T10:00:00Z",
      risk: {
        score: 7,
        factors: ["Late-night purchase"],
        summary: "Elevated risk.",
        security_alert: false,
        redacted_categories: [],
      },
      receipts: [],
      submitter: { id: "u-employee", full_name: "Eve Employee" },
      department: { id: "d-1", name: "Engineering" },
      category: { id: "c-1", name: "Travel" },
    },
    ...overrides,
  };
}

function renderPage() {
  api.evaluate.mockResolvedValue({
    decision: "review",
    matched_rules: [],
    required_approver_role: "manager",
  });
  return renderWithProviders(<ApprovalDetailPage />, {
    route: "/approvals/req-1",
    path: "/approvals/:requestId",
  });
}

beforeEach(() => {
  api.user = { id: "u-manager", roles: ["manager"] };
});

describe("approval review", () => {
  it("shows the expense, its risk review and the policy evaluation", async () => {
    api.get.mockResolvedValue(request());
    renderPage();

    expect(await screen.findByText("Client dinner")).toBeInTheDocument();
    expect(screen.getByText("USD 120.50")).toBeInTheDocument();
    expect(screen.getByText("Elevated risk.")).toBeInTheDocument();
    // The advisory nature of the AI assessment is stated, not implied.
    expect(
      screen.getByText("Advisory only. The agent cannot approve or reject an expense."),
    ).toBeInTheDocument();
  });

  it("confirms before approving and sends the loaded version", async () => {
    api.get.mockResolvedValue(request());
    api.approve.mockResolvedValue(request({ status: "approved" }));
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("Client dinner");

    await user.click(screen.getByRole("button", { name: "Approve expense" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(within(dialog).getByRole("heading", { name: "Approve this expense" })).toBeVisible();

    await user.click(within(dialog).getByRole("button", { name: "Approve expense" }));

    await waitFor(() =>
      expect(api.approve).toHaveBeenCalledWith("req-1", {
        comment: undefined,
        expected_version: 3,
      }),
    );
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Decision recorded: expense approved.",
    );
  });

  it("requires a reason before a rejection can be confirmed", async () => {
    api.get.mockResolvedValue(request());
    api.reject.mockResolvedValue(request({ status: "rejected" }));
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("Client dinner");

    await user.click(screen.getByRole("button", { name: "Reject expense" }));
    const dialog = await screen.findByRole("dialog");
    const confirm = within(dialog).getByRole("button", { name: "Reject expense" });
    expect(confirm).toBeDisabled();
    expect(within(dialog).getByText("A rejection reason is required.")).toBeInTheDocument();

    await user.type(
      within(dialog).getByLabelText("Rejection reason (required)"),
      "Receipt does not match the amount.",
    );
    expect(confirm).toBeEnabled();
    await user.click(confirm);

    await waitFor(() =>
      expect(api.reject).toHaveBeenCalledWith("req-1", {
        comment: "Receipt does not match the amount.",
        expected_version: 3,
      }),
    );
  });

  it("prevents a duplicate decision while one is in flight", async () => {
    api.get.mockResolvedValue(request());
    let resolveApprove: (value: unknown) => void = () => {};
    api.approve.mockImplementation(
      () => new Promise((resolve) => {
        resolveApprove = resolve;
      }),
    );
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("Client dinner");

    await user.click(screen.getByRole("button", { name: "Approve expense" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Approve expense" }));

    const busy = await within(dialog).findByRole("button", { name: "Working…" });
    expect(busy).toBeDisabled();
    await user.click(busy);
    expect(api.approve).toHaveBeenCalledTimes(1);

    resolveApprove(request({ status: "approved" }));
    await screen.findByRole("status");
  });

  it("explains a stale version instead of recording the decision", async () => {
    api.get.mockResolvedValue(request());
    api.approve.mockRejectedValue(
      new ApiError(409, "STALE_VERSION", "Expense was modified since you last read it."),
    );
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("Client dinner");

    await user.click(screen.getByRole("button", { name: "Approve expense" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Approve expense" }));

    expect(
      await screen.findByText(
        "This expense changed since you opened it. Reload the review before deciding.",
      ),
    ).toBeInTheDocument();
  });

  it("closes the dialog on Escape without deciding", async () => {
    api.get.mockResolvedValue(request());
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("Client dinner");

    await user.click(screen.getByRole("button", { name: "Approve expense" }));
    await screen.findByRole("dialog");
    await user.keyboard("{Escape}");

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(api.approve).not.toHaveBeenCalled();
  });

  it("does not offer a decision to the submitter", async () => {
    api.user = { id: "u-employee", roles: ["manager"] };
    api.get.mockResolvedValue(request());
    renderPage();

    await screen.findByText("Client dinner");
    expect(
      screen.getByText(
        "You submitted this expense, so you cannot decide it. Another manager or a finance admin must review it.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve expense" })).not.toBeInTheDocument();
  });

  it("reports an unavailable or unauthorized request without leaking details", async () => {
    api.get.mockRejectedValue(new ApiError(404, "NOT_FOUND", "Approval request not found."));
    renderPage();

    expect(await screen.findByText("Approval request unavailable")).toBeInTheDocument();
    expect(screen.getByText("Approval request not found.")).toBeInTheDocument();
  });
});
