import { Buffer } from "node:buffer";
import { expect, test } from "@playwright/test";

import { USERS, login } from "./helpers";

const PNG_BASE64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII=";

async function submitExpense(page: import("@playwright/test").Page, title: string) {
  await page.goto("/expenses/new");
  await page.getByLabel("Title").fill(title);
  await page.getByLabel("Description").fill("Automated E2E expense");
  await page.getByLabel("Category").selectOption({ label: "Meals & Entertainment" });
  await page.getByLabel("Amount").fill("15.00");
  await page.locator("#receipt").setInputFiles({
    name: "receipt.png",
    mimeType: "image/png",
    buffer: Buffer.from(PNG_BASE64, "base64"),
  });
  await page.getByRole("button", { name: "Submit expense" }).click();
  await page.waitForURL(/\/expenses$/);
}

test("manager approves and rejects expenses", async ({ page }) => {
  await login(page, USERS.employee.email, USERS.employee.password);
  await submitExpense(page, "Approve me");
  await submitExpense(page, "Reject me");

  await page.context().clearCookies();
  await login(page, USERS.manager.email, USERS.manager.password);
  await page.goto("/approvals");
  await expect(page.getByText("Approve me")).toBeVisible();
  await page.getByRole("row", { name: /Approve me/ }).getByRole("link", { name: "Review" }).click();
  await page.getByRole("button", { name: "Approve expense" }).click();
  await page.getByRole("button", { name: "Approve expense" }).last().click();
  await expect(page.getByRole("status")).toContainText(/approved/i);

  await page.goto("/approvals");
  await expect(page.getByText("Reject me")).toBeVisible();
  await page.getByRole("row", { name: /Reject me/ }).getByRole("link", { name: "Review" }).click();
  await page.getByRole("button", { name: "Reject expense" }).click();
  await page.getByLabel("Rejection reason (required)").fill("Missing business purpose");
  await page.getByRole("button", { name: "Reject expense" }).last().click();
  await expect(page.getByRole("status")).toContainText(/rejected/i);
});
