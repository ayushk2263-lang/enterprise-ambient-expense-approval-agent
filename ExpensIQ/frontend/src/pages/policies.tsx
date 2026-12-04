import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, ShieldCheck } from "lucide-react";

import { ActiveBadge, Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, FieldError, Input, Label, Select, Textarea } from "@/components/ui/field";
import { ConfirmDialog } from "@/components/ui/dialog";
import {
  EmptyState,
  ErrorState,
  InlineError,
  LoadingRows,
  PageHeader,
  Pagination,
} from "@/components/ui/states";
import { categoryApi, peopleApi, policyApi } from "@/lib/api";
import { formatMoney } from "@/lib/format";
import { ApiError } from "@/lib/api-client";
import type { Policy, PolicyRuleType } from "@/lib/types";

const PAGE_SIZE = 10;

const RULE_TYPES: { value: PolicyRuleType; label: string; kind: "amount" | "risk" | "currency" }[] = [
  { value: "require_human_above_amount", label: "Require human above amount", kind: "amount" },
  { value: "require_receipt_above", label: "Require receipt above amount", kind: "amount" },
  { value: "auto_approve_max_amount", label: "Auto-approve up to amount", kind: "amount" },
  { value: "daily_submitter_limit", label: "Daily submitter limit", kind: "amount" },
  { value: "monthly_department_limit", label: "Monthly department limit", kind: "amount" },
  { value: "risk_score_threshold", label: "Risk score threshold (1-10)", kind: "risk" },
  { value: "currency_allowlist", label: "Currency allowlist", kind: "currency" },
  { value: "blocked_category", label: "Block this category", kind: "currency" },
];

interface RuleDraft {
  rule_type: PolicyRuleType;
  threshold_amount: string;
  params: { threshold?: string; currencies?: string };
}

interface PolicyDraft {
  code: string;
  name: string;
  description: string;
  scope: "global" | "department" | "category";
  department_id: string;
  category_id: string;
  priority: string;
  is_active: boolean;
  min_amount: string;
  max_amount: string;
  currency_restrictions: string;
  requires_receipt: boolean;
  allows_automated_approval: boolean;
  auto_approve_max_amount: string;
  rules: RuleDraft[];
}

const EMPTY_DRAFT: PolicyDraft = {
  code: "",
  name: "",
  description: "",
  scope: "global",
  department_id: "",
  category_id: "",
  priority: "100",
  is_active: true,
  min_amount: "",
  max_amount: "",
  currency_restrictions: "",
  requires_receipt: false,
  allows_automated_approval: false,
  auto_approve_max_amount: "",
  rules: [],
};

function fromPolicy(policy: Policy): PolicyDraft {
  return {
    code: policy.code,
    name: policy.name,
    description: policy.description ?? "",
    scope: policy.scope,
    department_id: policy.department?.id ?? "",
    category_id: policy.category?.id ?? "",
    priority: String(policy.priority),
    is_active: policy.is_active,
    min_amount: policy.min_amount ?? "",
    max_amount: policy.max_amount ?? "",
    currency_restrictions: policy.currency_restrictions.join(", "),
    requires_receipt: policy.requires_receipt,
    allows_automated_approval: policy.allows_automated_approval,
    auto_approve_max_amount: policy.auto_approve_max_amount ?? "",
    rules: policy.rules.map((rule) => ({
      rule_type: rule.rule_type,
      threshold_amount: rule.threshold_amount ?? "",
      params: {
        threshold: rule.params.threshold !== undefined ? String(rule.params.threshold) : "",
        currencies: Array.isArray(rule.params.currencies)
          ? (rule.params.currencies as string[]).join(", ")
          : "",
      },
    })),
  };
}

export function PoliciesPage() {
  const queryClient = useQueryClient();
  const [page, setPage] = useState(1);
  const [includeInactive, setIncludeInactive] = useState(true);
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<Policy | null>(null);
  const [draft, setDraft] = useState<PolicyDraft>(EMPTY_DRAFT);
  const [error, setError] = useState<string | null>(null);
  const [deactivating, setDeactivating] = useState<Policy | null>(null);

  const policies = useQuery({
    queryKey: ["policies", { page, includeInactive }],
    queryFn: () =>
      policyApi.list({
        page,
        page_size: PAGE_SIZE,
        is_active: includeInactive ? undefined : true,
      }),
    placeholderData: keepPreviousData,
  });

  const departments = useQuery({
    queryKey: ["departments"],
    queryFn: () => peopleApi.departments(),
    staleTime: 300_000,
  });
  const categories = useQuery({
    queryKey: ["categories"],
    queryFn: categoryApi.list,
    staleTime: 300_000,
  });

  const invalidate = () => queryClient.invalidateQueries({ queryKey: ["policies"] });

  const buildPayload = (values: PolicyDraft) => {
    const rules = values.rules.map((rule, index) => {
      const kind = RULE_TYPES.find((entry) => entry.value === rule.rule_type)?.kind;
      const params: Record<string, unknown> = {};
      if (kind === "risk") params.threshold = Number(rule.params.threshold);
      if (rule.rule_type === "currency_allowlist") {
        params.currencies = (rule.params.currencies ?? "")
          .split(",")
          .map((code) => code.trim().toUpperCase())
          .filter(Boolean);
      }
      return {
        rule_type: rule.rule_type,
        threshold_amount: rule.threshold_amount || null,
        threshold_currency: "USD",
        params,
        sequence: index,
        is_active: true,
      };
    });

    const base: Record<string, unknown> = {
      name: values.name,
      description: values.description || null,
      priority: Number(values.priority),
      is_active: values.is_active,
      min_amount: values.min_amount || null,
      max_amount: values.max_amount || null,
      currency_restrictions: values.currency_restrictions
        .split(",")
        .map((code) => code.trim().toUpperCase())
        .filter(Boolean),
      requires_receipt: values.requires_receipt,
      allows_automated_approval: values.allows_automated_approval,
      auto_approve_max_amount: values.auto_approve_max_amount || null,
      rules,
    };

    if (!editing) {
      base.code = values.code;
      base.scope = values.scope;
      base.department_id = values.scope === "department" ? values.department_id || null : null;
      base.category_id = values.scope === "category" ? values.category_id || null : null;
    }
    return base;
  };

  const save = useMutation({
    mutationFn: (values: PolicyDraft) =>
      editing ? policyApi.update(editing.id, buildPayload(values)) : policyApi.create(buildPayload(values)),
    onSuccess: async () => {
      setOpen(false);
      setEditing(null);
      setError(null);
      await invalidate();
    },
    onError: (err) => {
      setError(err instanceof ApiError ? err.message : "The policy could not be saved.");
    },
  });

  const deactivate = useMutation({
    mutationFn: (id: string) => policyApi.deactivate(id),
    onSuccess: async () => {
      setDeactivating(null);
      await invalidate();
    },
  });

  const activation = useMutation({
    mutationFn: (payload: { id: string; is_active: boolean }) =>
      policyApi.update(payload.id, { is_active: payload.is_active }),
    onSuccess: invalidate,
  });

  const data = policies.data;
  const ruleSummary = useMemo(
    () => (policy: Policy) =>
      policy.rules.length === 0 ? "No rules" : `${policy.rules.length} rule${policy.rules.length === 1 ? "" : "s"}`,
    [],
  );

  const update = <K extends keyof PolicyDraft>(key: K, value: PolicyDraft[K]) =>
    setDraft((current) => ({ ...current, [key]: value }));

  return (
    <section className="space-y-6">
      <PageHeader
        title="Policies"
        description="Deterministic routing rules. Automated approval is off unless a policy explicitly grants it."
        actions={
          <div className="flex gap-2">
            <Button asChild variant="outline">
              <Link to="/policies/simulator">Simulator</Link>
            </Button>
            <Button
              onClick={() => {
                setEditing(null);
                setDraft(EMPTY_DRAFT);
                setError(null);
                setOpen(true);
              }}
            >
              <Plus aria-hidden="true" />
              New policy
            </Button>
          </div>
        }
      />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            className="h-4 w-4"
            checked={!includeInactive}
            onChange={(event) => {
              setIncludeInactive(!event.target.checked);
              setPage(1);
            }}
          />
          Active policies only
        </label>
      </div>

      <Card className="p-0">
        {policies.isError ? (
          <ErrorState
            title="Policies could not be loaded"
            error={policies.error}
            onRetry={() => policies.refetch()}
          />
        ) : policies.isPending ? (
          <LoadingRows />
        ) : data && data.items.length === 0 ? (
          <EmptyState
            title="No policies yet"
            description="Create a policy to define approval thresholds, blocked categories and automation limits."
            action={
              <Button className="mt-2" size="sm" onClick={() => setOpen(true)}>
                Create the first policy
              </Button>
            }
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[960px] text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/40 text-left text-xs uppercase tracking-wide text-muted-foreground">
                  <th scope="col" className="px-4 py-3 font-medium">Policy</th>
                  <th scope="col" className="px-4 py-3 font-medium">Scope</th>
                  <th scope="col" className="px-4 py-3 font-medium">Priority</th>
                  <th scope="col" className="px-4 py-3 font-medium">Rules</th>
                  <th scope="col" className="px-4 py-3 font-medium">Automation</th>
                  <th scope="col" className="px-4 py-3 font-medium">Status</th>
                  <th scope="col" className="px-4 py-3" />
                </tr>
              </thead>
              <tbody>
                {data?.items.map((policy) => (
                  <tr key={policy.id} className="border-b border-border last:border-0">
                    <td className="px-4 py-3">
                      <p className="font-medium">{policy.name}</p>
                      <p className="font-mono text-xs text-muted-foreground">{policy.code}</p>
                    </td>
                    <td className="px-4 py-3 text-muted-foreground">
                      {policy.scope === "department"
                        ? policy.department?.name
                        : policy.scope === "category"
                          ? policy.category?.name
                          : "Global"}
                    </td>
                    <td className="px-4 py-3 tabular-nums">{policy.priority}</td>
                    <td className="px-4 py-3 text-muted-foreground">{ruleSummary(policy)}</td>
                    <td className="px-4 py-3">
                      {policy.allows_automated_approval ? (
                        <Badge tone="warning">
                          Up to {formatMoney(policy.auto_approve_max_amount, "USD")}
                        </Badge>
                      ) : (
                        <Badge>Disabled</Badge>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <ActiveBadge active={policy.is_active} />
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex justify-end gap-2">
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => {
                            setEditing(policy);
                            setDraft(fromPolicy(policy));
                            setError(null);
                            setOpen(true);
                          }}
                        >
                          Edit
                        </Button>
                        {policy.is_active ? (
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => setDeactivating(policy)}
                          >
                            Deactivate
                          </Button>
                        ) : (
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={activation.isPending}
                            onClick={() => activation.mutate({ id: policy.id, is_active: true })}
                          >
                            Activate
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {data ? (
        <Pagination
          page={data.page}
          totalPages={data.total_pages}
          total={data.total}
          isFetching={policies.isFetching}
          onChange={setPage}
          noun="policy"
        />
      ) : null}

      <Card>
        <div className="flex items-start gap-2">
          <ShieldCheck className="mt-0.5 h-4 w-4 text-muted-foreground" aria-hidden="true" />
          <p className="text-xs text-muted-foreground">
            A policy only permits automation when it has an explicit maximum amount. The organization
            switch in Settings must also be on. Both conditions are enforced by the server on every
            expense, not by this page.
          </p>
        </div>
      </Card>

      {open ? (
        <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto p-4">
          <button
            type="button"
            aria-label="Close policy editor"
            className="fixed inset-0 bg-foreground/40"
            onClick={() => !save.isPending && setOpen(false)}
          />
          <form
            className="relative z-10 my-8 w-full max-w-3xl space-y-5 rounded-xl border border-border bg-card p-6 shadow-card"
            onSubmit={(event) => {
              event.preventDefault();
              save.mutate(draft);
            }}
          >
            <div>
              <h2 className="text-lg font-semibold tracking-tight">
                {editing ? `Edit ${editing.name}` : "New policy"}
              </h2>
              <p className="mt-1 text-sm text-muted-foreground">
                Changes are validated and audited. Scope cannot be changed after creation.
              </p>
            </div>

            {error ? <InlineError>{error}</InlineError> : null}

            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="policy-name">Name</Label>
                <Input
                  id="policy-name"
                  required
                  value={draft.name}
                  onChange={(event) => update("name", event.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="policy-code">Code</Label>
                <Input
                  id="policy-code"
                  required
                  disabled={Boolean(editing)}
                  value={draft.code}
                  placeholder="travel-standard"
                  onChange={(event) => update("code", event.target.value)}
                />
              </div>
              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="policy-description">Description</Label>
                <Textarea
                  id="policy-description"
                  value={draft.description}
                  onChange={(event) => update("description", event.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="policy-scope">Scope</Label>
                <Select
                  id="policy-scope"
                  disabled={Boolean(editing)}
                  value={draft.scope}
                  onChange={(event) =>
                    update("scope", event.target.value as PolicyDraft["scope"])
                  }
                >
                  <option value="global">Global</option>
                  <option value="department">Department</option>
                  <option value="category">Category</option>
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="policy-priority">Priority (lower runs first)</Label>
                <Input
                  id="policy-priority"
                  type="number"
                  min={0}
                  value={draft.priority}
                  onChange={(event) => update("priority", event.target.value)}
                />
              </div>
              {draft.scope === "department" ? (
                <div className="space-y-1.5">
                  <Label htmlFor="policy-department">Department</Label>
                  <Select
                    id="policy-department"
                    disabled={Boolean(editing)}
                    required
                    value={draft.department_id}
                    onChange={(event) => update("department_id", event.target.value)}
                  >
                    <option value="">Choose a department</option>
                    {departments.data?.map((department) => (
                      <option key={department.id} value={department.id}>
                        {department.name}
                      </option>
                    ))}
                  </Select>
                </div>
              ) : null}
              {draft.scope === "category" ? (
                <div className="space-y-1.5">
                  <Label htmlFor="policy-category">Category</Label>
                  <Select
                    id="policy-category"
                    disabled={Boolean(editing)}
                    required
                    value={draft.category_id}
                    onChange={(event) => update("category_id", event.target.value)}
                  >
                    <option value="">Choose a category</option>
                    {categories.data?.map((category) => (
                      <option key={category.id} value={category.id}>
                        {category.name}
                      </option>
                    ))}
                  </Select>
                </div>
              ) : null}
              <div className="space-y-1.5">
                <Label htmlFor="policy-min">Minimum amount</Label>
                <Input
                  id="policy-min"
                  inputMode="decimal"
                  value={draft.min_amount}
                  onChange={(event) => update("min_amount", event.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="policy-max">Maximum amount</Label>
                <Input
                  id="policy-max"
                  inputMode="decimal"
                  value={draft.max_amount}
                  onChange={(event) => update("max_amount", event.target.value)}
                />
              </div>
              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="policy-currencies">Currency restrictions</Label>
                <Input
                  id="policy-currencies"
                  placeholder="USD, EUR (leave blank for all currencies)"
                  value={draft.currency_restrictions}
                  onChange={(event) => update("currency_restrictions", event.target.value)}
                />
              </div>
            </div>

            <div className="space-y-3 rounded-lg border border-border p-4">
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  className="h-4 w-4"
                  checked={draft.requires_receipt}
                  onChange={(event) => update("requires_receipt", event.target.checked)}
                />
                Require an itemised receipt
              </label>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  className="h-4 w-4"
                  checked={draft.is_active}
                  onChange={(event) => update("is_active", event.target.checked)}
                />
                Policy is active
              </label>
              <label className="flex items-start gap-2 text-sm">
                <input
                  type="checkbox"
                  className="mt-1 h-4 w-4"
                  checked={draft.allows_automated_approval}
                  onChange={(event) => update("allows_automated_approval", event.target.checked)}
                />
                <span>
                  <span className="font-medium">Permit automated approval under this policy</span>
                  <span className="block text-xs text-muted-foreground">
                    Requires an explicit maximum amount and the organization switch.
                  </span>
                </span>
              </label>
              {draft.allows_automated_approval ? (
                <div className="space-y-1.5">
                  <Label htmlFor="policy-auto-max">Auto-approve maximum</Label>
                  <Input
                    id="policy-auto-max"
                    required
                    inputMode="decimal"
                    value={draft.auto_approve_max_amount}
                    onChange={(event) => update("auto_approve_max_amount", event.target.value)}
                  />
                </div>
              ) : null}
            </div>

            <div className="space-y-3 rounded-lg border border-border p-4">
              <div className="flex items-center justify-between gap-3">
                <h3 className="text-sm font-semibold">Rules</h3>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() =>
                    setDraft((current) => ({
                      ...current,
                      rules: [
                        ...current.rules,
                        { rule_type: "require_human_above_amount", threshold_amount: "", params: {} },
                      ],
                    }))
                  }
                >
                  Add rule
                </Button>
              </div>

              {draft.rules.length === 0 ? (
                <p className="text-xs text-muted-foreground">
                  No rules. The policy then only routes expenses to a human.
                </p>
              ) : (
                <div className="space-y-3">
                  {draft.rules.map((rule, index) => {
                    const kind = RULE_TYPES.find((entry) => entry.value === rule.rule_type)?.kind;
                    return (
                      <div key={index} className="grid gap-2 sm:grid-cols-3">
                        <Select
                          aria-label={`Rule ${index + 1} type`}
                          value={rule.rule_type}
                          onChange={(event) =>
                            setDraft((current) => ({
                              ...current,
                              rules: current.rules.map((item, position) =>
                                position === index
                                  ? {
                                      ...item,
                                      rule_type: event.target.value as PolicyRuleType,
                                      params: {},
                                    }
                                  : item,
                              ),
                            }))
                          }
                        >
                          {RULE_TYPES.map((option) => (
                            <option key={option.value} value={option.value}>
                              {option.label}
                            </option>
                          ))}
                        </Select>

                        {kind === "amount" ? (
                          <Input
                            aria-label={`Rule ${index + 1} threshold`}
                            inputMode="decimal"
                            placeholder="Threshold amount"
                            value={rule.threshold_amount}
                            onChange={(event) =>
                              setDraft((current) => ({
                                ...current,
                                rules: current.rules.map((item, position) =>
                                  position === index
                                    ? { ...item, threshold_amount: event.target.value }
                                    : item,
                                ),
                              }))
                            }
                          />
                        ) : kind === "risk" ? (
                          <Input
                            aria-label={`Rule ${index + 1} risk threshold`}
                            type="number"
                            min={1}
                            max={10}
                            placeholder="1-10"
                            value={rule.params.threshold ?? ""}
                            onChange={(event) =>
                              setDraft((current) => ({
                                ...current,
                                rules: current.rules.map((item, position) =>
                                  position === index
                                    ? { ...item, params: { ...item.params, threshold: event.target.value } }
                                    : item,
                                ),
                              }))
                            }
                          />
                        ) : rule.rule_type === "currency_allowlist" ? (
                          <Input
                            aria-label={`Rule ${index + 1} currencies`}
                            placeholder="USD, EUR"
                            value={rule.params.currencies ?? ""}
                            onChange={(event) =>
                              setDraft((current) => ({
                                ...current,
                                rules: current.rules.map((item, position) =>
                                  position === index
                                    ? { ...item, params: { ...item.params, currencies: event.target.value } }
                                    : item,
                                ),
                              }))
                            }
                          />
                        ) : (
                          <span className="text-xs text-muted-foreground">
                            Blocks the policy&apos;s category
                          </span>
                        )}

                        <Button
                          type="button"
                          variant="ghost"
                          onClick={() =>
                            setDraft((current) => ({
                              ...current,
                              rules: current.rules.filter((_, position) => position !== index),
                            }))
                          }
                        >
                          Remove
                        </Button>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            <div className="flex justify-end gap-2 border-t border-border pt-4">
              <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={save.isPending}>
                {save.isPending ? "Saving…" : editing ? "Save changes" : "Create policy"}
              </Button>
            </div>
            {save.isError ? <FieldError>Saving failed. Review the fields above.</FieldError> : null}
          </form>
        </div>
      ) : null}

      <ConfirmDialog
        open={deactivating !== null}
        title={`Deactivate ${deactivating?.name ?? ""}`}
        description="A deactivated policy stops routing expenses. It is not deleted and can be reactivated."
        confirmLabel="Deactivate policy"
        confirmVariant="destructive"
        busy={deactivate.isPending}
        onConfirm={() => deactivating && deactivate.mutate(deactivating.id)}
        onClose={() => setDeactivating(null)}
      />
    </section>
  );
}
