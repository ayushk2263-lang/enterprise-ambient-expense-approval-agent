import { expect, test } from "@playwright/test";

import { USERS, login } from "./helpers";

test("invalid credentials are rejected", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Work email").fill(USERS.employee.email);
  await page.getByLabel("Password").fill("definitely-wrong-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toContainText(/invalid|incorrect|unauthorized/i);
  await expect(page).toHaveURL(/\/login/);
});

test("unauthenticated users are redirected away from protected routes", async ({ page }) => {
  await page.goto("/expenses");
  await expect(page).toHaveURL(/\/login/);
});

test("employees cannot open manager routes", async ({ page }) => {
  await login(page, USERS.employee.email, USERS.employee.password);
  await page.goto("/approvals");
  // Frontend gating sends them to the forbidden page or keeps them out of the queue.
  await expect(page.getByText(/Access restricted/i)).toBeVisible();
});
