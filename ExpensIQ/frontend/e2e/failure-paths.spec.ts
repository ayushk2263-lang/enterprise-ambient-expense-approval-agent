import { Buffer } from "node:buffer";
import { expect, test } from "@playwright/test";

import { USERS, login } from "./helpers";

test("invalid expense amount is rejected by the form", async ({ page }) => {
  await login(page, USERS.employee.email, USERS.employee.password);
  await page.goto("/expenses/new");
  await page.getByLabel("Title").fill("Bad amount");
  await page.getByLabel("Description").fill("Bad amount");
  await page.getByLabel("Category").selectOption({ label: "Meals & Entertainment" });
  await page.getByLabel("Amount").fill("0");
  await page.getByRole("button", { name: "Submit expense" }).click();
  await expect(page.getByText(/greater than zero/i)).toBeVisible();
});

test("rejected file type is rejected before upload", async ({ page }) => {
  await login(page, USERS.employee.email, USERS.employee.password);
  await page.goto("/expenses/new");
  await page.locator("#receipt").setInputFiles({
    name: "receipt.exe",
    mimeType: "application/x-msdownload",
    buffer: Buffer.from("not-a-receipt"),
  });
  await expect(page.getByText(/Receipts must be a JPEG, PNG or PDF file/i)).toBeVisible();
});

test("oversized receipt is rejected before upload", async ({ page }) => {
  await login(page, USERS.employee.email, USERS.employee.password);
  await page.goto("/expenses/new");
  const big = Buffer.alloc(10 * 1024 * 1024 + 1, 1);
  await page.locator("#receipt").setInputFiles({
    name: "receipt.png",
    mimeType: "image/png",
    buffer: big,
  });
  await expect(page.getByText(/10 MB or smaller/i)).toBeVisible();
});
