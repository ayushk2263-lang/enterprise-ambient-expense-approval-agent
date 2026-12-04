import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ShieldAlert } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, Input, Label, Select } from "@/components/ui/field";
import { ErrorState, InlineError, LoadingRows, PageHeader } from "@/components/ui/states";
import { settingsApi } from "@/lib/api";
import { formatDateTime, humanise } from "@/lib/format";
import { ApiError } from "@/lib/api-client";
import type { OrgSettings } from "@/lib/types";

const CURRENCIES = ["USD", "EUR", "GBP", "CAD", "AUD", "SGD", "INR", "JPY"];

interface FormState {
  org_name: string;
  base_currency: string;
  auto_approve_threshold: string;
  require_receipt_above: string;
  approval_due_hours: string;
  timezone: string;
  ai_enabled: boolean;
  automated_approval_enabled: boolean;
}

function toForm(settings: OrgSettings): FormState {
  return {
    org_name: settings.org_name,
    base_currency: settings.base_currency,
    auto_approve_threshold: settings.auto_approve_threshold,
    require_receipt_above: settings.require_receipt_above ?? "",
    approval_due_hours: String(settings.approval_due_hours),
    timezone: settings.timezone,
    ai_enabled: settings.ai_enabled,
    automated_approval_enabled: settings.automated_approval_enabled,
  };
}

export function SettingsPage() {
  const queryClient = useQueryClient();
  const [form, setForm] = useState<FormState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const settings = useQuery({ queryKey: ["settings"], queryFn: settingsApi.get });
  const status = useQuery({ queryKey: ["settings", "status"], queryFn: settingsApi.status });

  useEffect(() => {
    if (settings.data && form === null) setForm(toForm(settings.data));
  }, [settings.data, form]);

  const save = useMutation({
    mutationFn: async (values: FormState) => {
      const payload: Record<string, unknown> = {
        org_name: values.org_name,
        base_currency: values.base_currency,
        auto_approve_threshold: values.auto_approve_threshold,
        require_receipt_above: values.require_receipt_above || null,
        approval_due_hours: Number(values.approval_due_hours),
        timezone: values.timezone,
        ai_enabled: values.ai_enabled,
        automated_approval_enabled: values.automated_approval_enabled,
      };
      return settingsApi.update(payload);
    },
    onSuccess: async (updated) => {
      setSuccess("Organization settings saved.");
      setError(null);
      setForm(toForm(updated));
      await queryClient.invalidateQueries({ queryKey: ["settings"] });
    },
    onError: (err) => {
      setSuccess(null);
      setError(
        err instanceof ApiError
          ? err.code === "NO_POLICY_GRANTS_AUTOMATION"
            ? "Automated approval needs an active policy that explicitly grants it. Create one on the Policies page first."
            : err.message
          : "Settings could not be saved.",
      );
    },
  });

  if (settings.isPending || form === null) {
    return (
      <Card>
        <LoadingRows />
      </Card>
    );
  }

  if (settings.isError) {
    return (
      <Card>
        <ErrorState
          title="Settings could not be loaded"
          error={settings.error}
          onRetry={() => settings.refetch()}
        />
      </Card>
    );
  }

  const update = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setForm((current) => (current ? { ...current, [key]: value } : current));

  return (
    <section className="space-y-6">
      <PageHeader
        title="Settings"
        description="Organization policy defaults and integration health. Secrets are never displayed."
      />

      {success ? (
        <div
          role="status"
          className="rounded-lg border border-success/30 bg-success/10 px-4 py-3 text-sm text-success"
        >
          {success}
        </div>
      ) : null}

      <form
        className="grid gap-6 lg:grid-cols-3"
        onSubmit={(event) => {
          event.preventDefault();
          save.mutate(form);
        }}
      >
        <div className="space-y-6 lg:col-span-2">
          <Card>
            <h3 className="text-sm font-semibold">Organization</h3>
            <div className="mt-4 grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="org-name">Organization name</Label>
                <Input
                  id="org-name"
                  value={form.org_name}
                  onChange={(event) => update("org_name", event.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="base-currency">Base currency</Label>
                <Select
                  id="base-currency"
                  value={form.base_currency}
                  onChange={(event) => update("base_currency", event.target.value)}
                >
                  {CURRENCIES.map((code) => (
                    <option key={code} value={code}>
                      {code}
                    </option>
                  ))}
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="timezone">Timezone</Label>
                <Input
                  id="timezone"
                  value={form.timezone}
                  onChange={(event) => update("timezone", event.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="due-hours">Approval due (hours)</Label>
                <Input
                  id="due-hours"
                  type="number"
                  min={1}
                  max={720}
                  value={form.approval_due_hours}
                  onChange={(event) => update("approval_due_hours", event.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="threshold">Auto-approve threshold</Label>
                <Input
                  id="threshold"
                  inputMode="decimal"
                  value={form.auto_approve_threshold}
                  onChange={(event) => update("auto_approve_threshold", event.target.value)}
                />
                <p className="text-xs text-muted-foreground">
                  Only consulted when a policy explicitly grants automation.
                </p>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="receipt-above">Receipt required above</Label>
                <Input
                  id="receipt-above"
                  inputMode="decimal"
                  placeholder="Leave blank to disable"
                  value={form.require_receipt_above}
                  onChange={(event) => update("require_receipt_above", event.target.value)}
                />
              </div>
            </div>
          </Card>

          <Card>
            <h3 className="text-sm font-semibold">Automation guardrails</h3>
            <div className="mt-4 space-y-4">
              <label className="flex items-start gap-3 text-sm">
                <input
                  type="checkbox"
                  className="mt-1 h-4 w-4"
                  checked={form.ai_enabled}
                  onChange={(event) => update("ai_enabled", event.target.checked)}
                />
                <span>
                  <span className="font-medium">Run AI risk assessment</span>
                  <span className="block text-muted-foreground">
                    Sends a PII-minimised description to the agent. Turning this off routes every
                    expense straight to a human.
                  </span>
                </span>
              </label>

              <label className="flex items-start gap-3 text-sm">
                <input
                  type="checkbox"
                  className="mt-1 h-4 w-4"
                  checked={form.automated_approval_enabled}
                  onChange={(event) => update("automated_approval_enabled", event.target.checked)}
                />
                <span>
                  <span className="font-medium">Allow automated policy approval</span>
                  <span className="block text-muted-foreground">
                    Requires at least one active policy that explicitly grants automation with a
                    maximum amount. Default is off.
                  </span>
                </span>
              </label>

              {form.automated_approval_enabled ? (
                <p className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-xs text-warning">
                  <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                  Automated approval is a financial control. Enable it only with a policy limit you
                  are prepared to defend in an audit.
                </p>
              ) : null}
            </div>
          </Card>

          {error ? <InlineError>{error}</InlineError> : null}

          <div className="flex justify-end gap-2">
            <Button
              type="button"
              variant="ghost"
              disabled={save.isPending}
              onClick={() => settings.data && setForm(toForm(settings.data))}
            >
              Reset
            </Button>
            <Button type="submit" disabled={save.isPending}>
              {save.isPending ? "Saving…" : "Save settings"}
            </Button>
          </div>
        </div>

        <div className="space-y-6">
          <Card>
            <h3 className="text-sm font-semibold">System</h3>
            {status.isPending ? (
              <p className="mt-2 text-sm text-muted-foreground">Checking…</p>
            ) : status.isError ? (
              <p className="mt-2 text-sm text-muted-foreground">Status unavailable.</p>
            ) : status.data ? (
              <dl className="mt-3 space-y-3 text-sm">
                <div className="flex justify-between gap-3">
                  <dt className="text-muted-foreground">Environment</dt>
                  <dd className="capitalize">{status.data.environment}</dd>
                </div>
                <div className="flex justify-between gap-3">
                  <dt className="text-muted-foreground">Version</dt>
                  <dd>{status.data.version}</dd>
                </div>
                <div className="flex justify-between gap-3">
                  <dt className="text-muted-foreground">Rate limiting</dt>
                  <dd>
                    {status.data.rate_limit_enabled
                      ? humanise(status.data.rate_limit_backend)
                      : "Disabled"}
                  </dd>
                </div>
                <div className="flex justify-between gap-3">
                  <dt className="text-muted-foreground">Receipt scanning</dt>
                  <dd>{humanise(status.data.receipt_scanning)}</dd>
                </div>
                <div className="flex justify-between gap-3">
                  <dt className="text-muted-foreground">Storage</dt>
                  <dd>{humanise(status.data.storage_backend)}</dd>
                </div>
                <p className="text-xs text-muted-foreground">
                  Checked {formatDateTime(status.data.checked_at)}
                </p>
              </dl>
            ) : null}
          </Card>

          <Card>
            <h3 className="text-sm font-semibold">Integrations</h3>
            {status.data ? (
              <ul className="mt-3 space-y-3">
                {status.data.integrations.map((integration) => (
                  <li key={integration.name} className="space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm font-medium">{humanise(integration.name)}</span>
                      <Badge tone={integration.configured ? "success" : "warning"}>
                        {integration.configured ? "Configured" : "Not configured"}
                      </Badge>
                    </div>
                    <p className="text-xs text-muted-foreground">
                      {humanise(integration.status)}
                      {integration.detail ? ` — ${integration.detail}` : ""}
                    </p>
                  </li>
                ))}
              </ul>
            ) : null}
            <p className="mt-4 text-xs text-muted-foreground">
              The local receipt scanner is heuristic only. Production deployments must front
              receipt storage with a real anti-virus service.
            </p>
          </Card>
        </div>
      </form>
    </section>
  );
}
