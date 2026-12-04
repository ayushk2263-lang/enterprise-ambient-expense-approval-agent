import { z } from "zod";

/**
 * Validated client configuration.
 *
 * Values come from VITE_* variables in ExpensIQ/.env (see .env.example). The
 * API base URL defaults to the same-origin path used by the dev proxy and by
 * production routing, so no configuration is required to run locally.
 *
 * Only non-secret values may be exposed here: anything in a VITE_* variable is
 * shipped to the browser.
 */
const envSchema = z.object({
  VITE_API_BASE_URL: z.string().min(1).default("/api/v1"),
  VITE_APP_NAME: z.string().min(1).default("ExpensIQ"),
});

const parsed = envSchema.safeParse(import.meta.env);

if (!parsed.success) {
  const issues = parsed.error.issues
    .map((issue) => `${issue.path.join(".")}: ${issue.message}`)
    .join("; ");
  throw new Error(`Invalid frontend environment configuration — ${issues}`);
}

export const env = {
  apiBaseUrl: parsed.data.VITE_API_BASE_URL.replace(/\/$/, ""),
  appName: parsed.data.VITE_APP_NAME,
} as const;
