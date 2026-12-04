import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Button } from "@/components/ui/button";
import { Card, Input, Label, Select } from "@/components/ui/field";
import {
  EmptyState,
  ErrorState,
  InlineError,
  LoadingRows,
  PageHeader,
} from "@/components/ui/states";
import { categoryApi, peopleApi, policyApi } from "@/lib/api";
import { formatMoney } from "@/lib/format";
import { ApiError } from "@/lib/api-client";
import type { Policy, PolicySimulationResponse, SimulationOutcome } from "@/lib/types";

export function PolicySimulatorPage() {
  const queryClient = useQueryClient();
  const policies = useQuery({
    queryKey: ["policies", "all-active"],
    queryFn: () => policyApi.list({ page: 1, page_size: 100, is_active: true }),
  });

  const [policyId, setPolicyId] = useState<string>("");
  const [scenario, setScenario] = useState({
    label: "Scenario 1",
    amount: "100.00",
    currency: "USD",
    category_id: "",
    department_id: "",
    has_receipt: "true",
    risk_score: "",
  });
  const [scenarios, setScenarios] = useState<typeof scenario[]>([]);
  const [result, setResult] = useState<PolicySimulationResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [versionsPolicy, setVersionsPolicy] = useState<string>("");


  // We need category & department lists. Fetch departments.
  const departmentsQuery = useQuery({ queryKey: ["departments"], queryFn: () => peopleApi.departments() });
  const categoriesQuery = useQuery({ queryKey: ["categories"], queryFn: categoryApi.list });

  const addScenario = () => {
    if (!scenario.category_id || !scenario.department_id) {
      setError("Category and department are required.");
      return;
    }
    setScenarios((prev) => [...prev, { ...scenario }]);
    setScenario((s) => ({ ...s, label: `Scenario ${scenarios.length + 2}` }));
    setError(null);
  };

  const removeScenario = (index: number) => {
    setScenarios((prev) => prev.filter((_, i) => i !== index));
  };

  const run = useMutation({
    mutationFn: () =>
      policyApi.simulate({
        policy_id: policyId || null,
        scenarios: scenarios.map((s) => ({
          amount: s.amount,
          currency: s.currency,
          category_id: s.category_id,
          department_id: s.department_id,
          has_receipt: s.has_receipt === "true",
          risk_score: s.risk_score ? Number(s.risk_score) : null,
          label: s.label || null,
        })),
      }),
    onSuccess: (data) => {
      setResult(data);
      setError(null);
    },
    onError: (err) => {
      setError(err instanceof ApiError ? err.message : "Simulation failed.");
    },
  });

  const activate = useMutation({
    mutationFn: (id: string) => policyApi.activate(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["policies"] });
    },
  });

  const versions = useQuery({
    queryKey: ["policy-versions", versionsPolicy],
    queryFn: () => policyApi.versions(versionsPolicy),
    enabled: Boolean(versionsPolicy),
  });

  return (
    <section className="space-y-6">
      <PageHeader
        title="Policy simulator"
        description="Dry-run policies against synthetic expense scenarios. No active policies or expense records are changed."
      />
      <Card className="border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
        Simulation only. No active policies or expense records have been changed.
      </Card>

      {policies.isError ? (
        <ErrorState title="Policies could not be loaded" error={policies.error} onRetry={() => policies.refetch()} />
      ) : policies.isPending ? (
        <LoadingRows />
      ) : (
        <>
          <Card>
            <h3 className="text-sm font-semibold">1. Select policy</h3>
            <div className="mt-3 space-y-1.5">
              <Label htmlFor="sim-policy">Policy (leave blank for all active)</Label>
              <Select id="sim-policy" value={policyId} onChange={(e) => setPolicyId(e.target.value)}>
                <option value="">All active policies</option>
                {policies.data?.items.map((p: Policy) => (
                  <option key={p.id} value={p.id}>
                    {p.name} ({p.code})
                  </option>
                ))}
              </Select>
            </div>
            <div className="mt-3 flex gap-2">
              <Button
                size="sm"
                variant="outline"
                disabled={!policyId}
                onClick={() => setVersionsPolicy(policyId)}
              >
                View version history
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={!policyId}
                onClick={() => {
                  if (policyId && confirm("Activate this policy? Future expense evaluations may be affected.")) {
                    activate.mutate(policyId);
                  }
                }}
              >
                Activate selected
              </Button>
            </div>
          </Card>

          <Card>
            <h3 className="text-sm font-semibold">2. Add scenario</h3>
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="scn-label">Label</Label>
                <Input id="scn-label" value={scenario.label} onChange={(e) => setScenario({ ...scenario, label: e.target.value })} />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="scn-amount">Amount</Label>
                <Input id="scn-amount" inputMode="decimal" value={scenario.amount} onChange={(e) => setScenario({ ...scenario, amount: e.target.value })} />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="scn-currency">Currency</Label>
                <Input id="scn-currency" value={scenario.currency} onChange={(e) => setScenario({ ...scenario, currency: e.target.value.toUpperCase() })} />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="scn-receipt">Receipt</Label>
                <Select id="scn-receipt" value={scenario.has_receipt} onChange={(e) => setScenario({ ...scenario, has_receipt: e.target.value })}>
                  <option value="true">Has receipt</option>
                  <option value="false">No receipt</option>
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="scn-category">Category</Label>
                <Select id="scn-category" value={scenario.category_id} onChange={(e) => setScenario({ ...scenario, category_id: e.target.value })}>
                  <option value="">Choose a category</option>
                  {(categoriesQuery.data ?? []).map((c: { id: string; name: string }) => (
                    <option key={c.id} value={c.id}>{c.name}</option>
                  ))}
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="scn-department">Department</Label>
                <Select id="scn-department" value={scenario.department_id} onChange={(e) => setScenario({ ...scenario, department_id: e.target.value })}>
                  <option value="">Choose a department</option>
                  {(departmentsQuery.data ?? []).map((d: { id: string; name: string }) => (
                    <option key={d.id} value={d.id}>{d.name}</option>
                  ))}
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="scn-risk">Risk score (1-10)</Label>
                <Input id="scn-risk" type="number" min={1} max={10} value={scenario.risk_score} onChange={(e) => setScenario({ ...scenario, risk_score: e.target.value })} />
              </div>
            </div>
            {error ? <InlineError>{error}</InlineError> : null}
            <div className="mt-3">
              <Button type="button" size="sm" onClick={addScenario}>
                Add scenario
              </Button>
            </div>
          </Card>

          <Card>
            <h3 className="text-sm font-semibold">Scenarios ({scenarios.length})</h3>
            {scenarios.length === 0 ? (
              <EmptyState title="No scenarios yet" description="Add at least one scenario to run a simulation." />
            ) : (
              <ul className="mt-3 space-y-2">
                {scenarios.map((s, i) => (
                  <li key={i} className="flex items-center justify-between rounded-md border border-border p-2 text-sm">
                    <span>
                      {s.label}: {formatMoney(s.amount, s.currency)} · {s.has_receipt === "true" ? "receipt" : "no receipt"}
                    </span>
                    <Button size="sm" variant="ghost" onClick={() => removeScenario(i)}>
                      Remove
                    </Button>
                  </li>
                ))}
              </ul>
            )}
            <div className="mt-3">
              <Button onClick={() => run.mutate()} disabled={scenarios.length === 0 || run.isPending}>
                {run.isPending ? "Running…" : "Run simulation"}
              </Button>
            </div>
          </Card>

          {result ? (
            <Card>
              <h3 className="text-sm font-semibold">Results</h3>
              <p className="mt-1 text-xs text-muted-foreground">
                Total {result.total} · Auto-approved {result.auto_approved} · Human review {result.human_review} · Blocked {result.blocked}
              </p>
              <ul className="mt-3 space-y-3">
                {result.outcomes.map((o: SimulationOutcome, i: number) => (
                  <li key={i} className="rounded-md border border-border p-3 text-sm">
                    <div className="flex items-center justify-between">
                      <p className="font-medium">{o.label ?? `Scenario ${i + 1}`}</p>
                      <span className="rounded bg-muted px-2 py-0.5 text-xs">{o.decision}</span>
                    </div>
                    <p className="text-xs text-muted-foreground">
                      Automated approval: {o.automated_approval_allowed ? "allowed" : "not allowed"}
                    </p>
                    {o.matched_rules.length > 0 ? (
                      <ul className="mt-2 list-disc pl-5 text-xs text-muted-foreground">
                        {o.matched_rules.map((r, j) => (
                          <li key={j}>
                            {r.policy_code} · {r.rule_type} — {r.reason}
                          </li>
                        ))}
                      </ul>
                    ) : null}
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}

          {versionsPolicy ? (
            <Card>
              <h3 className="text-sm font-semibold">Version history</h3>
              {versions.isPending ? (
                <LoadingRows />
              ) : versions.isError ? (
                <ErrorState title="Versions could not be loaded" error={versions.error} />
              ) : (
                <ul className="mt-3 space-y-2 text-sm">
                  {(versions.data ?? []).map((v) => (
                    <li key={v.id} className="rounded-md border border-border p-2">
                      <p className="font-medium">Version {v.version_number}</p>
                      <p className="text-xs text-muted-foreground">
                        {v.change_summary ?? "—"} · activated {new Date(v.activated_at).toLocaleString()}
                      </p>
                      <pre className="mt-1 overflow-x-auto text-xs text-muted-foreground">
                        {JSON.stringify(v.snapshot, null, 2)}
                      </pre>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          ) : null}
        </>
      )}
    </section>
  );
}
