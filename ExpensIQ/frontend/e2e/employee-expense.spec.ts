import { Buffer } from "node:buffer";
import { expect, test } from "@playwright/test";

import { USERS, login } from "./helpers";

const PNG_BASE64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII=";

test("employee submits an expense with a clean receipt", async ({ page }) => {
  await login(page, USERS.employee.email, USERS.employee.password);
  await page.goto("/expenses/new");

  await page.getByLabel("Title").fill("Client dinner");
  await page.getByLabel("Description").fill("Dinner with a client");
  await page.getByLabel("Category").selectOption({ label: "Meals & Entertainment" });
  await page.getByLabel("Amount").fill("42.50");
  await page.locator("#receipt").setInputFiles({
    name: "receipt.png",
    mimeType: "image/png",
    buffer: Buffer.from(PNG_BASE64, "base64"),
  });

  await page.getByRole("button", { name: "Submit expense" }).click();
  await expect(page).toHaveURL(/\/expenses$/);
  await expect(page.getByText("Client dinner")).toBeVisible();
});

test("another employee cannot open the submitted expense", async ({ page }) => {
  await login(page, USERS.employee.email, USERS.employee.password);
  const listResponse = await page.request.get("/api/v1/expenses");
  const body = await listResponse.json();
  const expenseId = body.items[0].id as string;

  await page.context().clearCookies();
  await login(page, USERS.peer.email, USERS.peer.password);
  await page.goto(`/expenses/${expenseId}`);
  await expect(page.getByText(/not found|access restricted|forbidden/i)).toBeVisible();
});
