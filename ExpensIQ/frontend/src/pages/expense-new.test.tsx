import { describe, expect, it, vi } from "vitest";
import { screen, waitFor, fireEvent } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ExpenseNewPage } from "@/pages/expense-new";
import { ApiError } from "@/lib/api-client";
import { renderWithProviders } from "@/test/render";

const api = vi.hoisted(() => ({
  create: vi.fn(),
  uploadReceipt: vi.fn(),
  categories: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  expenseApi: { create: api.create, uploadReceipt: api.uploadReceipt },
  categoryApi: { list: api.categories },
}));

const CATEGORY = { id: "cat-1", code: "travel", name: "Travel", is_active: true };

function renderPage() {
  api.categories.mockResolvedValue([CATEGORY]);
  return renderWithProviders(<ExpenseNewPage />, {
    route: "/expenses/new",
    path: "/expenses/new",
    routes: { "/expenses": <p>expenses list</p> },
  });
}

async function fillRequiredFields(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText("Title"), "Client dinner");
  await user.type(screen.getByLabelText("Description"), "Dinner with the client");
  await screen.findByRole("option", { name: "Travel" });
  await user.selectOptions(screen.getByLabelText("Category"), "cat-1");
}

describe("expense submission", () => {
  it("requires an amount greater than zero", async () => {
    const user = userEvent.setup();
    renderPage();
    await fillRequiredFields(user);

    await user.type(screen.getByLabelText("Amount"), "0");
    await user.click(screen.getByRole("button", { name: "Submit expense" }));

    expect(await screen.findByText("Amount must be greater than zero")).toBeInTheDocument();
    expect(api.create).not.toHaveBeenCalled();
  });

  it("rejects more than two decimal places", async () => {
    const user = userEvent.setup();
    renderPage();
    await fillRequiredFields(user);

    await user.type(screen.getByLabelText("Amount"), "12.345");
    await user.click(screen.getByRole("button", { name: "Submit expense" }));

    expect(
      await screen.findByText("Use a number with at most 2 decimal places"),
    ).toBeInTheDocument();
    expect(api.create).not.toHaveBeenCalled();
  });

  it("rejects a receipt that is not an accepted type", async () => {
    renderPage();

    const file = new File(["notes"], "notes.txt", { type: "text/plain" });
    const input = screen.getByLabelText("Receipt (optional)") as HTMLInputElement;
    Object.defineProperty(input, "files", { value: [file], writable: false });
    fireEvent.change(input);

    expect(
      await screen.findByText("Receipts must be a JPEG, PNG or PDF file."),
    ).toBeInTheDocument();
  });

  it("submits the expense and navigates to the list", async () => {
    api.create.mockResolvedValue({
      expense: { id: "exp-1", expense_number: "EXP-2026-0001" },
      replayed: false,
    });
    const user = userEvent.setup();
    renderPage();
    await fillRequiredFields(user);

    await user.type(screen.getByLabelText("Amount"), "120.50");
    await user.click(screen.getByRole("button", { name: "Submit expense" }));

    expect(await screen.findByText("expenses list")).toBeInTheDocument();
    const [payload, idempotencyKey] = api.create.mock.calls[0];
    expect(payload.amount).toBe("120.50");
    expect(payload.category_id).toBe("cat-1");
    // A stable key is sent so a retry cannot create a duplicate expense.
    expect(typeof idempotencyKey).toBe("string");
    expect(idempotencyKey.length).toBeGreaterThan(0);
  });

  it("reports a failed receipt upload without hiding the saved expense", async () => {
    api.create.mockResolvedValue({
      expense: { id: "exp-1", expense_number: "EXP-2026-0001" },
      replayed: false,
    });
    api.uploadReceipt.mockRejectedValue(
      new ApiError(422, "RECEIPT_INFECTED", "This file failed a malware scan and was rejected."),
    );
    const user = userEvent.setup();
    renderPage();
    await fillRequiredFields(user);
    await user.type(screen.getByLabelText("Amount"), "120.50");

    const file = new File(["png"], "receipt.png", { type: "image/png" });
    await user.upload(screen.getByLabelText("Receipt (optional)"), file);
    await user.click(screen.getByRole("button", { name: "Submit expense" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "Expense saved, but the receipt upload failed: This file failed a malware scan and was rejected.",
    );
    expect(api.uploadReceipt).toHaveBeenCalledWith("exp-1", file);
  });

  it("surfaces a server validation error on the form", async () => {
    api.create.mockRejectedValue(
      new ApiError(422, "VALIDATION_ERROR", "Category is not active.", [
        { field: "category_id", issue: "inactive" },
      ]),
    );
    const user = userEvent.setup();
    renderPage();
    await fillRequiredFields(user);
    await user.type(screen.getByLabelText("Amount"), "10.00");

    await user.click(screen.getByRole("button", { name: "Submit expense" }));

    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent(
        "Category is not active. (category_id)",
      ),
    );
  });
});
