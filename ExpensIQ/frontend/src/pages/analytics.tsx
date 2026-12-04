import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, Input, Label, Select } from "@/components/ui/field";
import { ErrorState, LoadingRows, PageHeader } from "@/components/ui/states";
import { useAuth } from "@/hooks/use-auth";
import { analyticsApi, peopleApi } from "@/lib/api";
import { humanise } from "@/lib/format";

function CurrencyTotals({
  totals,
}: {
  totals: { currency: string; total_amount: string; expense_count: number }[];
}) {
  if (totals.length === 0) return <span className="text-muted-foreground">—</span>;
  return (
    <div className="space-y-1">
      {totals.map((total) => (
        <div key={total.currency} className="tabular-nums">
          {total.currency} {total.total_amount}
          <span className="ml-2 text-xs text-muted-foreground">({total.expense_count})</span>
        </div>
      ))}
    </div>
  );
}

export function AnalyticsPage() {
  const { hasRole } = useAuth();
  const isAdmin = hasRole("finance_admin");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [departmentId, setDepartmentId] = useState("");

  const filters = {
    date_from: dateFrom || undefined,
    date_to: dateTo || undefined,
    department_id: departmentId || undefined,
  };

  const breakdown = useQuery({
    queryKey: ["analytics", "breakdown", filters],
    queryFn: () => analyticsApi.breakdown(filters),
  });

  const departments = useQuery({
    queryKey: ["departments"],
    queryFn: () => peopleApi.departments(),
    enabled: isAdmin,
    staleTime: 300_000,
  });

  const data = breakdown.data;

  return (
    <section className="space-y-6">
      <PageHeader
        title="Analytics"
        description="Real expense and approval data for your scope. Currencies are never combined."
        actions={
          data ? (
            <Button asChild variant="outline">
              <a href={analyticsApi.exportUrl(filters)} download>
                <Download aria-hidden="true" />
                Export CSV
              </a>
            </Button>
          ) : null
        }
      />

      <Card>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="space-y-1.5">
            <Label htmlFor="analytics-from">From</Label>
            <Input
              id="analytics-from"
              type="date"
              value={dateFrom}
              onChange={(event) => setDateFrom(event.target.value)}
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="analytics-to">To</Label>
            <Input
              id="analytics-to"
              type="date"
              value={dateTo}
              onChange={(event) => setDateTo(event.target.value)}
            />
          </div>
          {isAdmin ? (
            <div className="space-y-1.5">
              <Label htmlFor="analytics-dept">Department</Label>
              <Select
                id="analytics-dept"
                value={departmentId}
                onChange={(event) => setDepartmentId(event.target.value)}
              >
                <option value="">All departments</option>
                {departments.data?.map((department) => (
                  <option key={department.id} value={department.id}>
                    {department.name}
                  </option>
                ))}
              </Select>
            </div>
          ) : null}
          <div className="flex items-end">
            <Button
              variant="ghost"
              onClick={() => {
                setDateFrom("");
                setDateTo("");
                setDepartmentId("");
              }}
            >
              Clear filters
            </Button>
          </div>
        </div>
        {data?.note ? <p className="mt-3 text-xs text-muted-foreground">{data.note}</p> : null}
      </Card>

      {breakdown.isError ? (
        <Card>
          <ErrorState
            title="Analytics could not be loaded"
            error={breakdown.error}
            onRetry={() => breakdown.refetch()}
          />
        </Card>
      ) : breakdown.isPending ? (
        <Card>
          <LoadingRows />
        </Card>
      ) : data ? (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Card className="p-5">
              <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                Pending approval
              </p>
              <p className="mt-2 text-2xl font-semibold tabular-nums">
                {data.status_counts.pending_approval}
              </p>
            </Card>
            <Card className="p-5">
              <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                Approved / rejected
              </p>
              <p className="mt-2 text-2xl font-semibold tabular-nums">
                {data.status_counts.approved} / {data.status_counts.rejected}
              </p>
            </Card>
            <Card className="p-5">
              <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                Avg approval time
              </p>
              <p className="mt-2 text-2xl font-semibold tabular-nums">
                {data.turnaround.average_hours !== null
                  ? `${data.turnaround.average_hours.toFixed(1)} h`
                  : "—"}
              </p>
              <p className="mt-1 text-xs text-muted-foreground">
                {data.turnaround.decided_count} decisions · {data.turnaround.pending_past_due} overdue
              </p>
            </Card>
            <Card className="p-5">
              <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                Policy violations
              </p>
              <p className="mt-2 text-2xl font-semibold tabular-nums">{data.policy_violations}</p>
              <p className="mt-1 text-xs text-muted-foreground">
                {data.processing_failures} processing failures · {data.agent_failures} agent failures
              </p>
            </Card>
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            <Card>
              <h3 className="text-sm font-semibold">By department</h3>
              {data.by_department.length === 0 ? (
                <p className="mt-2 text-sm text-muted-foreground">No expenses in this window.</p>
              ) : (
                <div className="mt-3 overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="text-left text-xs uppercase tracking-wide text-muted-foreground">
                        <th scope="col" className="py-2 font-medium">Department</th>
                        <th scope="col" className="py-2 text-right font-medium">Count</th>
                        <th scope="col" className="py-2 text-right font-medium">Totals</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.by_department.map((row) => (
                        <tr key={row.key} className="border-t border-border">
                          <td className="py-2">{row.label}</td>
                          <td className="py-2 text-right tabular-nums">{row.expense_count}</td>
                          <td className="py-2 text-right">
                            <CurrencyTotals totals={row.totals_by_currency} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>

            <Card>
              <h3 className="text-sm font-semibold">By category</h3>
              {data.by_category.length === 0 ? (
                <p className="mt-2 text-sm text-muted-foreground">No expenses in this window.</p>
              ) : (
                <div className="mt-3 overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="text-left text-xs uppercase tracking-wide text-muted-foreground">
                        <th scope="col" className="py-2 font-medium">Category</th>
                        <th scope="col" className="py-2 text-right font-medium">Count</th>
                        <th scope="col" className="py-2 text-right font-medium">Totals</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.by_category.map((row) => (
                        <tr key={row.key} className="border-t border-border">
                          <td className="py-2">{row.label}</td>
                          <td className="py-2 text-right tabular-nums">{row.expense_count}</td>
                          <td className="py-2 text-right">
                            <CurrencyTotals totals={row.totals_by_currency} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          </div>

          <Card>
            <h3 className="text-sm font-semibold">AI risk distribution</h3>
            <div className="mt-3 flex flex-wrap gap-2">
              {data.risk_distribution.map((bucket) => (
                <Badge
                  key={bucket.level}
                  tone={
                    bucket.level === "high"
                      ? "danger"
                      : bucket.level === "medium"
                        ? "warning"
                        : bucket.level === "low"
                          ? "success"
                          : "neutral"
                  }
                >
                  {humanise(bucket.level)} · {bucket.count}
                </Badge>
              ))}
            </div>
          </Card>

          <Card>
            <h3 className="text-sm font-semibold">Status breakdown</h3>
            <div className="mt-3 flex flex-wrap gap-2">
              {Object.entries(data.status_counts).map(([status, count]) => (
                <Badge key={status}>
                  {humanise(status)} · {count}
                </Badge>
              ))}
            </div>
          </Card>
        </>
      ) : null}
    </section>
  );
}
