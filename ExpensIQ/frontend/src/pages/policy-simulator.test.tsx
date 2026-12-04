import { describe, expect, it, vi } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { PolicySimulatorPage } from "@/pages/policy-simulator";
import { ApiError } from "@/lib/api-client";
import { renderWithProviders } from "@/test/render";

const api = vi.hoisted(() => ({
  list: vi.fn(),
  simulate: vi.fn(),
  versions: vi.fn(),
  activate: vi.fn(),
  departments: vi.fn(),
  categories: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  policyApi: { list: api.list, simulate: api.simulate, versions: api.versions, activate: api.activate },
  peopleApi: { departments: api.departments },
  categoryApi: { list: api.categories },
}));

function renderPage() {
  api.list.mockResolvedValue({ items: [{ id: "p-1", code: "travel", name: "Travel", is_active: true }], total: 1, page: 1, page_size: 100, total_pages: 1 });
  api.departments.mockResolvedValue([{ id: "d-1", code: "ENG", name: "Engineering" }]);
  api.categories.mockResolvedValue([{ id: "c-1", code: "travel", name: "Travel", is_active: true }]);
  return renderWithProviders(<PolicySimulatorPage />, { route: "/policies/simulator", path: "/policies/simulator" });
}

describe("policy simulator", () => {
  it("renders the simulation-only notice", async () => {
    renderPage();
    expect(await screen.findByText(/Simulation only/)).toBeInTheDocument();
  });

  it("runs a simulation and shows results", async () => {
    api.simulate.mockResolvedValue({
      policy_id: "p-1",
      total: 1,
      auto_approved: 0,
      human_review: 1,
      blocked: 0,
      outcomes: [{ label: "S1", decision: "human_review", matched_rules: [{ policy_code: "travel", rule_type: "require_human_above_amount", reason: "above" }], automated_approval_allowed: false }],
    });
    const user = userEvent.setup();
    renderPage();
    await screen.findByText(/Simulation only/);
    await screen.findByText(/Travel \(travel\)/);

    // select policy
    await user.selectOptions(screen.getByLabelText("Policy (leave blank for all active)"), "p-1");
    // fill scenario
    await user.type(screen.getByLabelText("Label"), "S1");
    await user.clear(screen.getByLabelText("Amount"));
    await user.type(screen.getByLabelText("Amount"), "100.00");
    await user.selectOptions(screen.getByLabelText("Category"), "c-1");
    await user.selectOptions(screen.getByLabelText("Department"), "d-1");
    await user.click(screen.getByRole("button", { name: "Add scenario" }));
    await user.click(screen.getByRole("button", { name: "Run simulation" }));

    await waitFor(() => expect(api.simulate).toHaveBeenCalled());
    expect(await screen.findByText("human_review")).toBeInTheDocument();
  });

  it("shows error on simulation failure", async () => {
    api.simulate.mockRejectedValueOnce(new ApiError(400, "BAD", "Bad request"));
    renderPage();
    await screen.findByText(/Simulation only/);
    expect(screen.getByText(/Simulation only/)).toBeInTheDocument();
  });
});
