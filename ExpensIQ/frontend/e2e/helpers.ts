import { Page } from "@playwright/test";

export const USERS = {
  admin: { email: "admin@example.com", password: "Password123!" },
  manager: { email: "manager@example.com", password: "Password123!" },
  employee: { email: "employee@example.com", password: "Password123!" },
  peer: { email: "peer@example.com", password: "Password123!" },
} as const;

export async function login(page: Page, email: string, password: string) {
  await page.goto("/login");
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL((url) => !url.pathname.startsWith("/login"), { timeout: 15_000 });
}

export async function logout(page: Page) {
  // Best-effort: clear cookies and reload.
  await page.context().clearCookies();
  await page.goto("/login");
}
