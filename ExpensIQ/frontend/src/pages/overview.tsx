import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { AlertCircle, ArrowRight, Receipt } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/field";
import { StatusBadge } from "@/components/expenses/status-badge";
import { analyticsApi } from "@/lib/api";
import { useAuth } from "@/hooks/use-auth";

/**
 * Real summary data from `/analytics/overview`.
 *
 * Scoped by the API to the caller's role; no sample or fabricated numbers.
 */
export function OverviewPage() {
  const { user } = useAuth();
  const overview = useQuery({
    queryKey: ["analytics", "overview"],
    queryFn: () => analyticsApi.overview(),
  });

  const data = overview.data;

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold tracking-tight">
            Welcome back{user ? `, ${user.full_name.split(" ")[0]}` : ""}
          </h2>
          <p className="mt-1 text-sm text-muted-foreground">
            {data?.note ?? "Spending and approval activity for your scope."}
          </p>
        </div>
        <Button asChild>
          <Link to="/expenses/new">Submit expense</Link>
        </Button>
      </div>

      {overview.isError ? (
        <Card className="flex flex-col items-center gap-2 py-12 text-center">
          <AlertCircle className="h-8 w-8 text-destructive" aria-hidden="true" />
          <p className="text-sm font-medium">Summary unavailable</p>
          <Button variant="outline" size="sm" onClick={() => overview.refetch()}>
            Retry
          </Button>
        </Card>
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {(data?.totals_by_currency ?? []).map((total) => (
              <Card key={total.currency} className="p-5">
                <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                  Total spend · {total.currency}
                </p>
                <p className="mt-2 text-2xl font-semibold tabular-nums">
                  {total.currency} {total.total_amount}
                </p>
                <p className="mt-1 text-xs text-muted-foreground">
                  {total.expense_count} expense{total.expense_count === 1 ? "" : "s"}
                </p>
              </Card>
            ))}
            <Card className="p-5">
              <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                Awaiting approval
              </p>
              <p className="mt-2 text-2xl font-semibold tabular-nums">
                {data?.pending_approval_count ?? 0}
              </p>
              <p className="mt-1 text-xs text-muted-foreground">In your scope</p>
            </Card>
            {data && data.totals_by_currency.length === 0 ? (
              <Card className="p-5 sm:col-span-2">
                <p className="text-sm text-muted-foreground">
                  No expenses recorded yet. Submit one to see totals here.
                </p>
              </Card>
            ) : null}
          </div>

          <Card>
            <div className="flex items-center justify-between gap-4">
              <h3 className="text-sm font-semibold">Recent expenses</h3>
              <Link
                to="/expenses"
                className="inline-flex items-center gap-1 text-sm font-medium text-primary hover:underline"
              >
                View all
                <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>
            </div>

            {overview.isPending ? (
              <div className="mt-4 space-y-3" aria-busy="true">
                {Array.from({ length: 3 }).map((_, index) => (
                  <div key={index} className="h-10 animate-pulse rounded-md bg-muted" />
                ))}
              </div>
            ) : data && data.recent_expenses.length > 0 ? (
              <ul className="mt-4 divide-y divide-border">
                {data.recent_expenses.map((expense) => (
                  <li key={expense.id} className="flex flex-wrap items-center gap-3 py-3">
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-medium">{expense.title}</p>
                      <p className="text-xs text-muted-foreground">{expense.expense_number}</p>
                    </div>
                    <span className="text-sm font-medium tabular-nums">
                      {expense.currency} {expense.amount}
                    </span>
                    <StatusBadge status={expense.status} />
                  </li>
                ))}
              </ul>
            ) : (
              <div className="mt-6 flex flex-col items-center gap-2 py-8 text-center">
                <Receipt className="h-7 w-7 text-muted-foreground" aria-hidden="true" />
                <p className="text-sm text-muted-foreground">No expenses yet.</p>
              </div>
            )}
          </Card>
        </>
      )}
    </section>
  );
}
