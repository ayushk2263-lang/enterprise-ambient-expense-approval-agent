import { expect, test } from "@playwright/test";

import { USERS, login } from "./helpers";

test("finance admin can open the policy simulator", async ({ page }) => {
  await login(page, USERS.admin.email, USERS.admin.password);
  await page.goto("/policies/simulator");
  await expect(page).toHaveURL(/policies\/simulator/);
  await expect(page.getByText("Simulation only")).toBeVisible();
});

test("employee cannot open the policy simulator", async ({ page }) => {
  await login(page, USERS.employee.email, USERS.employee.password);
  await page.goto("/policies/simulator");
  await expect(page.getByText("Access restricted")).toBeVisible();
});
