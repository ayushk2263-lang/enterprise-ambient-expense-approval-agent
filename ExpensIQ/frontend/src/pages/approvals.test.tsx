import { describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ApprovalsPage } from "@/pages/approvals";
import { ApiError } from "@/lib/api-client";
import { renderWithProviders } from "@/test/render";

const api = vi.hoisted(() => ({
  list: vi.fn(),
  breakdown: vi.fn(),
  categories: vi.fn(),
  departments: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  approvalApi: { list: api.list },
  analyticsApi: { breakdown: api.breakdown },
  categoryApi: { list: api.categories },
  peopleApi: { departments: api.departments },
}));

const BREAKDOWN = {
  status_counts: { pending_approval: 1, approved: 4, rejected: 1 },
  turnaround: { average_hours: 6.5, pending_past_due: 1 },
  risk_distribution: [{ level: "high", count: 2 }],
  by_department: [{ department_name: "Engineering" }],
};

function request(overrides: Record<string, unknown> = {}) {
  return {
    id: "req-1",
    status: "pending",
    routing_reason: "above_threshold",
    requested_at: "2026-11-20T10:00:00Z",
    due_at: "2026-11-22T10:00:00Z",
    resolved_at: null,
    assigned_to: null,
    actions: [],
    agent_run: null,
    expense: {
      id: "exp-1",
      expense_number: "EXP-2026-0001",
      title: "Client dinner",
      amount: "120.50",
      currency: "USD",
      status: "pending_approval",
      version: 3,
      risk: { score: 7 },
      submitter: { id: "u-employee", full_name: "Eve Employee" },
      department: { id: "d-1", name: "Engineering" },
      category: { id: "c-1", name: "Travel" },
    },
    ...overrides,
  };
}

function page(items: unknown[], total = items.length, totalPages = 1) {
  return { items, total, page: 1, page_size: 10, total_pages: totalPages };
}

function renderPage() {
  api.breakdown.mockResolvedValue(BREAKDOWN);
  api.categories.mockResolvedValue([
    { id: "c-1", code: "travel", name: "Travel", is_active: true },
  ]);
  api.departments.mockResolvedValue([{ id: "d-1", code: "ENG", name: "Engineering" }]);
  return renderWithProviders(<ApprovalsPage />, { route: "/approvals", path: "/approvals" });
}

describe("approval queue", () => {
  it("lists the requests routed to the manager", async () => {
    api.list.mockResolvedValue(page([request()]));
    renderPage();

    expect(await screen.findByText("Client dinner")).toBeInTheDocument();
    expect(screen.getByText(/EXP-2026-0001/)).toBeInTheDocument();
    expect(screen.getByText("Eve Employee")).toBeInTheDocument();
    expect(screen.getByText("USD 120.50")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Review" })).toHaveAttribute(
      "href",
      "/approvals/req-1",
    );
  });

  it("shows an empty state when nothing is waiting", async () => {
    api.list.mockResolvedValue(page([]));
    renderPage();

    expect(await screen.findByText("No approvals waiting")).toBeInTheDocument();
  });

  it("shows an error state with retry when the queue fails to load", async () => {
    api.list.mockRejectedValueOnce(new ApiError(500, "INTERNAL", "Server exploded."));
    renderPage();

    expect(await screen.findByText("Approvals could not be loaded")).toBeInTheDocument();
    expect(screen.getByText("Server exploded.")).toBeInTheDocument();

    api.list.mockResolvedValue(page([request()]));
    await userEvent.setup().click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Client dinner")).toBeInTheDocument();
  });

  it("re-queries when the status filter changes", async () => {
    api.list.mockResolvedValue(page([request()]));
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("Client dinner");

    await user.selectOptions(screen.getByLabelText("Status"), "approved");

    await waitFor(() => {
      const lastCall = api.list.mock.calls.at(-1)?.[0];
      expect(lastCall.status).toBe("approved");
      expect(lastCall.page).toBe(1);
    });
  });

  it("requests the next page through pagination", async () => {
    api.list.mockResolvedValue(page([request()], 15, 2));
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("Client dinner");

    const pagination = screen.getByText(/page 1 of 2/).parentElement as HTMLElement;
    await user.click(within(pagination).getByRole("button", { name: "Next" }));

    await waitFor(() => {
      expect(api.list.mock.calls.at(-1)?.[0].page).toBe(2);
    });
  });

  it("applies the search term only on submit", async () => {
    api.list.mockResolvedValue(page([request()]));
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("Client dinner");

    await user.type(screen.getByLabelText("Search"), "brasserie");
    // Typing alone must not fire a request.
    expect(api.list.mock.calls.at(-1)?.[0].q).toBeUndefined();

    await user.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() => {
      expect(api.list.mock.calls.at(-1)?.[0].q).toBe("brasserie");
    });
  });

  it("resets every filter", async () => {
    api.list.mockResolvedValue(page([request()]));
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("Client dinner");

    await user.selectOptions(screen.getByLabelText("Status"), "rejected");
    await user.click(screen.getByRole("button", { name: "Reset" }));

    await waitFor(() => {
      const lastCall = api.list.mock.calls.at(-1)?.[0];
      expect(lastCall.status).toBe("pending");
      expect(lastCall.q).toBeUndefined();
    });
  });
});
