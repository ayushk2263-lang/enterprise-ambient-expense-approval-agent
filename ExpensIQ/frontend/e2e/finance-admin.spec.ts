import { expect, test } from "@playwright/test";

import { USERS, login } from "./helpers";

test("finance admin can review settings and system status", async ({ page }) => {
  await login(page, USERS.admin.email, USERS.admin.password);
  await page.goto("/settings");
  await expect(page.getByText("System")).toBeVisible();
  await expect(page.locator("dt").filter({ hasText: "Receipt scanning" })).toBeVisible();
  await expect(page.getByText("Secrets are never displayed.")).toBeVisible();
  await page.getByLabel("Organization name").fill("ExpensIQ E2E");
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByRole("status")).toContainText(/saved/i);
});

test("finance admin pages are reachable and employee pages are gated", async ({ page }) => {
  await login(page, USERS.admin.email, USERS.admin.password);
  for (const path of ["/analytics", "/employees", "/policies", "/audit"]) {
    await page.goto(path);
    await expect(page).toHaveURL(new RegExp(path));
  }
  await page.context().clearCookies();
  await login(page, USERS.employee.email, USERS.employee.password);
  await page.goto("/settings");
  await expect(page.getByText("Access restricted")).toBeVisible();
});
